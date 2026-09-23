"""
Concurrency tests for the NLP modules — Phase 3 hardening.

Verifies the singleton guards added in model_loader.py (VnSentimentModel
double-checked locking) and that detect_language is called exactly ONCE per
request through the /predict pipeline (sentiment_service threading 'lang'
into _preprocess_response instead of re-detecting).

All tests use mocks — no model weights or network required.
"""

from __future__ import annotations

import os
import sys

import pytest

_root = os.path.join(os.path.dirname(__file__), "..")
if _root not in sys.path:
    sys.path.insert(0, _root)

from concurrent.futures import ThreadPoolExecutor

from nlp import model_loader
from nlp import sentiment_service


# =============================================================================
# Thread-safe singleton
# =============================================================================

class TestSingletonThreadSafety:
    def test_singleton_has_lock(self):
        """VnSentimentModel must carry a lock-like guard for __new__ (Phase 3)."""
        lock = getattr(model_loader.VnSentimentModel, "_lock", None)
        assert lock is not None, "VnSentimentModel lacks _lock"
        # threading.Lock is a factory function, not a type — duck-type it.
        assert callable(getattr(lock, "acquire", None)), "_lock must be lock-like"
        assert callable(getattr(lock, "release", None)), "_lock must be lock-like"

    def test_single_instance_under_concurrency(self):
        """8 threads asking for the instance must all get the same object."""
        # Force a fresh instance so the test observes creation, not _initialized.
        old_instance = model_loader.VnSentimentModel._instance
        try:
            model_loader.VnSentimentModel._instance = None
            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(model_loader.VnSentimentModel) for _ in range(16)]
                instances = {id(f.result()) for f in futs}
            assert len(instances) == 1, f"expected 1 instance, got {len(instances)}"
        finally:
            model_loader.VnSentimentModel._instance = old_instance

    def test_nlp_loader_singleton_under_concurrency(self):
        """NlpModelLoader must also yield a single instance under contention."""
        old_instance = model_loader.NlpModelLoader._instance
        try:
            model_loader.NlpModelLoader._instance = None
            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(model_loader.NlpModelLoader) for _ in range(16)]
                instances = {id(f.result()) for f in futs}
            assert len(instances) == 1
        finally:
            model_loader.NlpModelLoader._instance = old_instance


# =============================================================================
# detect_language called exactly once per request
# =============================================================================

class TestDetectLanguageOnce:
    def test_predict_detects_language_once(self, monkeypatch):
        """_analyze_with_lang must run detect_language once and thread it in."""
        calls = {"n": 0}

        def fake_detect(text: str) -> str:
            calls["n"] += 1
            return sentiment_service.language_router.EN

        monkeypatch.setattr(
            sentiment_service.language_router, "detect_language", fake_detect
        )

        # Sway the model path to the fallback so we don't need weights.
        monkeypatch.setattr(
            model_loader.NlpModelLoader, "is_available", property(lambda self: False)
        )
        monkeypatch.setattr(
            model_loader, "predict_one",
            lambda raw: (_ for _ in ()).throw(
                model_loader.ModelUnavailableError("no model in test")
            ),
        )

        req = sentiment_service.TextRequest(
            body="This is a perfectly ordinary English sentence.",
            subreddit="test",
        )
        score, label, lang = sentiment_service._analyze_with_lang(req.body)
        resp = sentiment_service._preprocess_response(req, score, label, lang)

        assert calls["n"] == 1, f"detect_language called {calls['n']}x"
        assert resp.language == "en"
        assert lang == "ENGLISH"

    def test_batch_predict_detects_language_once_per_item(self, monkeypatch):
        """batch_predict must not re-detect per item beyond the single call."""
        calls = {"n": 0}

        def fake_detect(text: str) -> str:
            calls["n"] += 1
            return sentiment_service.language_router.EN

        monkeypatch.setattr(
            sentiment_service.language_router, "detect_language", fake_detect
        )
        monkeypatch.setattr(
            model_loader, "predict_one",
            lambda raw: {"score": 0.5, "label": "POSITIVE", "probabilities": []},
        )

        reqs = [
            sentiment_service.TextRequest(
                body="Great product, would recommend it to anyone.",
                subreddit="test",
            )
            for _ in range(4)
        ]
        resps = sentiment_service.batch_predict(reqs)

        assert calls["n"] == 4, f"expected 1 detect per item (4 items), got {calls['n']}"
        assert len(resps) == 4

    def test_concurrent_predict_no_errors(self, monkeypatch):
        """8 threads through the full pipeline must not raise."""
        monkeypatch.setattr(
            sentiment_service.language_router, "detect_language",
            lambda text: sentiment_service.language_router.EN,
        )
        monkeypatch.setattr(
            model_loader, "predict_one",
            lambda raw: {"score": 0.1, "label": "NEUTRAL", "probabilities": []},
        )

        def run_one(i: int) -> str:
            req = sentiment_service.TextRequest(
                body=f"Just another ordinary English sentence number {i}.",
                subreddit="conc",
            )
            score, label, lang = sentiment_service._analyze_with_lang(req.body)
            resp = sentiment_service._preprocess_response(req, score, label, lang)
            return resp.language

        with ThreadPoolExecutor(max_workers=8) as pool:
            langs = list(pool.map(run_one, range(32)))

        assert langs == ["en"] * 32