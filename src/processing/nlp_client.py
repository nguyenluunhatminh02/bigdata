"""
Spark-side client for the NLP sentiment microservice.

Pattern: one pooled HTTP client per executor JVM (created inside mapPartitions),
batches of texts per request, LRU cache, circuit breaker, and a language-aware
fallback chain when the service is down:

    primary  → NLP /batch_predict (HTTP)
    fallback → VADER (EN) / underthesea (VN) — never VN→VADER silently

The fallbacks import lazily so a missing library can't crash the executor.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from typing import Optional

logger = logging.getLogger("nlp_client")

ENDPOINT   = os.getenv("NLP_ENDPOINT", "http://sentiment-service:8000")
BATCH_SIZE = int(os.getenv("NLP_BATCH_SIZE", "100"))
TIMEOUT_MS = int(os.getenv("NLP_TIMEOUT_MS", "2000"))
CACHE_SIZE = int(os.getenv("NLP_CACHE_SIZE", "4096"))
BREAK_AFTER = int(os.getenv("NLP_BREAK_AFTER", "3"))   # failures to open breaker
BREAK_OPEN_S = float(os.getenv("NLP_BREAK_OPEN_S", "30"))

POS, NEG, NEU = "POSITIVE", "NEGATIVE", "NEUTRAL"


class _CircuitBreaker:
    """Simple closed → open → half-open state machine."""

    def __init__(self, fail_threshold: int = BREAK_AFTER, open_seconds: float = BREAK_OPEN_S):
        self.fail_threshold = fail_threshold
        self.open_seconds = open_seconds
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

    @property
    def open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if time.time() - self._opened_at > self.open_seconds:
                # half-open: allow one probe, close on success
                self._opened_at = None
                self._failures = 0
                return False
            return True

    def record_failure(self):
        with self._lock:
            self._failures += 1
            if self._failures >= self.fail_threshold:
                self._opened_at = time.time()

    def record_success(self):
        with self._lock:
            self._failures = 0
            self._opened_at = None


class NlpBatchClient:
    """Per-executor NLP client with pooling + cache + breaker + fallback."""

    def __init__(self, endpoint: str = ENDPOINT, timeout_ms: int = TIMEOUT_MS):
        self.endpoint = endpoint.rstrip("/")
        self.timeout = timeout_ms / 1000.0
        self.breaker = _CircuitBreaker()
        self._cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._session = self._make_session()
        # Lazily imported fallback analyzers
        self._vader = None
        self._utsea = None
        self._fallback_imports_attempted = False

    # ── HTTP session (pooled) ──────────────────────────────────────────
    def _make_session(self):
        try:
            import requests
            s = requests.Session()
            s.headers["Content-Type"] = "application/json"
            return s
        except ImportError:
            return None

    def _post_batch(self, texts: list[str]) -> list[dict]:
        """POST a batch to /batch_predict, return [{score,label,language},...]."""
        if self.breaker.open:
            raise RuntimeError("circuit breaker open")
        if self._session is None:
            raise RuntimeError("requests not available")

        payload = [{"body": t} for t in texts]
        resp = self._session.post(
            f"{self.endpoint}/batch_predict",
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "score": float(item.get("sentiment_score", 0.0)),
                "label": item.get("sentiment_label", NEU),
                "language": item.get("language", "en"),
            }
            for item in data
        ]

    # ── Fallback analyzers (lazy) ──────────────────────────────────────
    def _ensure_fallbacks(self):
        if self._fallback_imports_attempted:
            return
        self._fallback_imports_attempted = True
        try:
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
            self._vader = SentimentIntensityAnalyzer()
        except ImportError:
            logger.warning("vaderSentiment not available in executor")
        try:
            from underthesea import sentiment as _ut
            self._utsea = _ut
        except ImportError:
            logger.warning("underthesea not available in executor")

    def _fallback_predict(self, texts: list[str]) -> list[dict]:
        """Local fallback scoring, never touching the network."""
        self._ensure_fallbacks()
        out = []
        for t in texts:
            lang = self._detect_lang(t)
            if lang == "vn" and self._utsea is not None:
                raw = str(self._utsea(t)).lower()
                if "positive" in raw:
                    out.append({"score": 0.5, "label": POS, "language": "vn"})
                elif "negative" in raw:
                    out.append({"score": -0.5, "label": NEG, "language": "vn"})
                else:
                    out.append({"score": 0.0, "label": NEU, "language": "vn"})
            elif self._vader is not None:
                c = self._vader.polarity_scores(t)["compound"]
                label = POS if c >= 0.05 else (NEG if c <= -0.05 else NEU)
                out.append({"score": round(c, 4), "label": label, "language": lang})
            else:
                out.append({"score": 0.0, "label": NEU, "language": lang})
        return out

    @staticmethod
    def _detect_lang(text: str) -> str:
        """Cheap language guess (diacritic heuristic). Mirrors nlp.language_router."""
        # Vietnamese special chars as a set — reuse from nlp if available
        try:
            from nlp.preprocess import detect_vietnamese
            return "vn" if detect_vietnamese(text) else "en"
        except ImportError:
            return "en"

    # ── Public API ─────────────────────────────────────────────────────
    def predict(self, texts: list[str]) -> list[dict]:
        """Score a batch; fall back locally on any failure. Cache-aware.

        Always returns exactly ``len(texts)`` dicts (``{score, label,
        language}``) in input order. Callers (Spark ``_score_partition``) zip
        rows with the result by position, so a short list silently drops rows
        and an empty list makes ``toDF()`` fail with "Some of types cannot be
        determined by the first 100 rows".
        """
        self._ensure_fallbacks()

        # Cache lookup — cache stores plain dicts (legacy tuple entries are
        # coerced so a warm executor never yields ``Row(sentiment_score=<tuple>)``,
        # which also broke schema inference in _score_partition).
        results: list[dict | None] = [None] * len(texts)
        uncached_idx: list[int] = []
        uncached: list[str] = []
        for i, t in enumerate(texts):
            key = t.strip()[:200]
            if key in self._cache:
                results[i] = self._coerce(self._cache[key])
            else:
                uncached_idx.append(i)
                uncached.append(t)

        if uncached:
            try:
                scored = self._post_batch(uncached)
                self.breaker.record_success()
                for idx, item in zip(uncached_idx, scored):
                    entry = {
                        "score": item["score"],
                        "label": item["label"],
                        "language": item["language"],
                    }
                    results[idx] = dict(entry)
                    self._cache[texts[idx].strip()[:200]] = entry
                    if len(self._cache) > CACHE_SIZE:
                        self._cache.popitem(last=False)
            except Exception as exc:
                logger.warning("NLP service call failed (%s) — local fallback", exc)
                self.breaker.record_failure()
                fallback = self._fallback_predict(uncached)
                for idx, item in zip(uncached_idx, fallback):
                    results[idx] = item

        # Safety net: any position still unfilled (short _post_batch response)
        # gets a local fallback so callers always see len(texts) rows.
        if any(r is None for r in results):
            missing = [i for i, r in enumerate(results) if r is None]
            logger.warning(
                "NLP predict short result (%d/%d) — local fallback for remainder",
                len(missing), len(texts),
            )
            fallback = self._fallback_predict([texts[i] for i in missing])
            for i, item in zip(missing, fallback):
                results[i] = item

        return results  # type: ignore[return-value] — always len(texts) dicts

    @staticmethod
    def _coerce(item: dict | tuple) -> dict:
        """Normalize a cache entry to ``{score, label, language}``.

        Accepts dicts (current format) and legacy ``(score, label, language)``
        tuples written by earlier versions — the tuple form broke schema
        inference downstream.
        """
        if isinstance(item, dict):
            return item
        score, label, language = item  # (score, label, language)
        return {"score": score, "label": label, "language": language}


# Module-level singleton so mapPartitions closures share state per executor.
_client = None


def get_client() -> NlpBatchClient:
    global _client
    if _client is None:
        _client = NlpBatchClient()
    return _client


def score_batch(texts: list[str]) -> list[tuple[float, str, str]]:
    """Convenience: batch texts → [(score, label, language)]. Used by UDF."""
    results = get_client().predict(list(texts))
    return [(r["score"], r["label"], r["language"]) for r in results]
