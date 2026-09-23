"""
NLP Sentiment Analysis Microservice — Vietnamese + English.

Primary model: ONNX-exported XLM-RoBERTa fine-tune (see ``nlp/model_loader.py``).
When the model is unavailable (dev, missing artifact) the service transparently
falls back to VADER (English) / underthesea (Vietnamese) so the endpoint never
errors out.

Endpoints:
  GET  /health
  GET  /metrics            (Prometheus)
  POST /predict            single text
  POST /batch_predict      list of texts (sequential, in request order)

Exposes Prometheus metrics for pipeline observability.
"""

import logging
import os
import re
import time
import asyncio
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import Body, FastAPI
from fastapi.responses import Response
from pydantic import BaseModel, Field
from prometheus_client import Counter, Histogram, Gauge, generate_latest, REGISTRY

# Canonical modules (DRY with Spark)
from nlp import preprocess
from nlp import language_router
from nlp import model_loader
from nlp import fallback

logger = logging.getLogger("nlp_service")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Warm the model at boot so the first request isn't slow."""
    model_loader.warmup()
    yield

# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------
SENTIMENT_REQUESTS = Counter(
    "sentiment_requests_total",
    "Total number of sentiment analysis requests",
    ["endpoint", "status"],
)
SENTIMENT_DURATION = Histogram(
    "sentiment_request_duration_seconds",
    "Request duration in seconds for sentiment endpoints",
    ["endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
SENTIMENT_SCORE = Gauge(
    "sentiment_score",
    "Most recently computed compound sentiment score, labeled by subreddit",
    ["subreddit"],
)
SENTIMENT_LABEL_COUNT = Counter(
    "sentiment_label_total",
    "Count of sentiment predictions by label",
    ["label"],
)
NLP_LANGUAGE_TOTAL = Counter(
    "nlp_language_total",
    "Sentiment requests by detected language",
    ["lang"],
)
NLP_FALLBACK_TOTAL = Counter(
    "nlp_fallback_total",
    "Requests served by the fallback chain",
    ["reason"],
)
NLP_BATCH_SIZE = Histogram(
    "nlp_batch_size",
    "Incoming batch sizes",
    buckets=(1, 2, 5, 10, 25, 50, 100, 200, 500),
)

app = FastAPI(
    title="Multi-Language Sentiment Analysis API",
    description="Vietnamese + English sentiment via XLM-R (ONNX) with VADER/underthesea fallback",
    version="2.0.0",
    lifespan=_lifespan,
)

class TextRequest(BaseModel):
    comment_id: Optional[str] = ""
    author: Optional[str] = "anonymous"
    subreddit: Optional[str] = "general"
    # Cap per-body size: an unbounded body runs the full tokenizer
    # (char-by-char emoji loop + model tokenizer) synchronously in the
    # threadpool — a few concurrent 50 MB bodies OOM the 512 MB container.
    body: str = Field(..., max_length=4096)
    created_utc: Optional[float] = 0.0


class SentimentResponse(BaseModel):
    comment_id: str
    author: str
    subreddit: str
    body: str
    cleaned_body: str
    filtered_words: List[str]
    word_cloud_text: str
    sentiment_score: float
    sentiment_label: str
    language: str = "en"


# ---------------------------------------------------------------------------
# Prediction pipeline
# ---------------------------------------------------------------------------
def _analyze(text: str) -> tuple[float, str]:
    """Return (score, label) using model first, fallback on any failure."""
    score, label, _ = _analyze_with_lang(text)
    return score, label


def _analyze_with_lang(text: str) -> tuple[float, str, str]:
    """Return (score, label, lang) — single detect_language per request.

    Internal variant so callers (predict, batch_predict) can thread the
    detected language into ``_preprocess_response`` instead of re-detecting.
    """
    if not text or not text.strip():
        return 0.0, "NEUTRAL", language_router.OTHER

    lang = language_router.detect_language(text)
    NLP_LANGUAGE_TOTAL.labels(lang=language_router.language_code(lang)).inc()

    # Non-Latin scripts (Chinese/Japanese/Korean/Russian/Arabic...) — neither
    # PhoBERT-VN nor VADER-EN can score them. Return honest NEUTRAL instead of
    # feeding CJK text to a VN/EN model that would guess wrong.
    if lang == language_router.OTHER:
        NLP_FALLBACK_TOTAL.labels(reason="other_language").inc()
        return 0.0, "NEUTRAL", lang

    # Vietnamese → specialized PhoBERT sentiment model (best-in-class VN).
    if lang == language_router.VN:
        try:
            result = model_loader.predict_vn(text)
            return result["score"], result["label"], lang
        except model_loader.VnModelUnavailableError:
            NLP_FALLBACK_TOTAL.labels(reason="vn_model_unavailable").inc()
            logger.warning("VN model unavailable — using VN fallback")
            fb = fallback.fallback_sentiment(text, lang)
            return fb["score"], fb["label"], lang
        except Exception as exc:
            NLP_FALLBACK_TOTAL.labels(reason="vn_model_error").inc()
            logger.warning("VN model error (%s) — using VN fallback", exc)
            fb = fallback.fallback_sentiment(text, lang)
            return fb["score"], fb["label"], lang

    # English / other → XLM-R ONNX, then VADER fallback.
    try:
        result = model_loader.predict_one(text)
        return result["score"], result["label"], lang
    except (model_loader.ModelUnavailableError, Exception) as exc:
        reason = "model_unavailable" if isinstance(exc, model_loader.ModelUnavailableError) else "model_error"
        NLP_FALLBACK_TOTAL.labels(reason=reason).inc()
        logger.warning("Model path failed (%s) — using %s fallback", reason, lang)
        fb = fallback.fallback_sentiment(text, lang)
        return fb["score"], fb["label"], lang


def _preprocess_response(
    req: TextRequest, score: float, label: str, lang: Optional[str] = None,
) -> SentimentResponse:
    """Build a SentimentResponse from a request + score/label.

    ``lang`` is the language already detected by the analyzer for this request
    (from ``_analyze_with_lang``) so detect_language runs ONCE per request.
    When omitted (e.g. direct callers) it is detected here as a fallback.
    """
    cleaned, tokens = preprocess.preprocess_full(req.body)
    if not lang:
        lang = language_router.detect_language(req.body)
    word_cloud_str = f"[{', '.join(tokens[:15])}]"
    return SentimentResponse(
        comment_id=req.comment_id or "unknown",
        author=req.author or "anonymous",
        subreddit=req.subreddit or "general",
        body=req.body,
        cleaned_body=cleaned,
        filtered_words=tokens,
        word_cloud_text=word_cloud_str,
        sentiment_score=round(score, 4),
        sentiment_label=label,
        language=language_router.language_code(lang),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/health")
def health_check():
    vn = model_loader.VnSentimentModel()
    return {
        "status": "healthy",
        "service": "Multi-Language Sentiment Analysis API",
        "version": "2.0.0",
        "engine": "PhoBERT (ONNX, VN) + XLM-R (ONNX, EN) + VADER/underthesea fallback",
        "model_available": model_loader.NlpModelLoader().is_available,
        "vn_model_available": vn.is_available,
    }


@app.get("/metrics")
def metrics():
    return Response(
        content=generate_latest(REGISTRY),
        media_type="text/plain; version=0.0.4",
    )


@app.post("/predict", response_model=SentimentResponse)
def predict_sentiment(req: TextRequest):
    start_time = time.time()
    try:
        score, label, lang = _analyze_with_lang(req.body)
        resp = _preprocess_response(req, score, label, lang)
        subreddit = req.subreddit or "general"
        SENTIMENT_SCORE.labels(subreddit=subreddit).set(score)
        SENTIMENT_LABEL_COUNT.labels(label=label).inc()
        SENTIMENT_REQUESTS.labels(endpoint="/predict", status="200").inc()
        return resp
    except Exception:
        SENTIMENT_REQUESTS.labels(endpoint="/predict", status="500").inc()
        raise
    finally:
        duration = time.time() - start_time
        SENTIMENT_DURATION.labels(endpoint="/predict").observe(duration)


# Cap element count: one request must not ship 100k bodies into the
# tokenizer (in-memory DoS via batch size).
@app.post("/batch_predict", response_model=List[SentimentResponse])
def batch_predict(requests: List[TextRequest] = Body(..., max_length=1000)):
    """Process texts sequentially through the same pipeline, in request order.

    NOTE: processing is a plain Python for-loop — one text at a time, no
    asyncio concurrency. Use the /predict endpoint per item (or fan out from
    the client) for parallelism.
    """
    start_time = time.time()
    NLP_BATCH_SIZE.observe(len(requests))
    try:
        results = []
        for item in requests:
            score, label, lang = _analyze_with_lang(item.body)
            results.append(_preprocess_response(item, score, label, lang))
            subreddit = item.subreddit or "general"
            SENTIMENT_SCORE.labels(subreddit=subreddit).set(score)
            SENTIMENT_LABEL_COUNT.labels(label=label).inc()
        SENTIMENT_REQUESTS.labels(endpoint="/batch_predict", status="200").inc()
        return results
    except Exception:
        SENTIMENT_REQUESTS.labels(endpoint="/batch_predict", status="500").inc()
        raise
    finally:
        duration = time.time() - start_time
        SENTIMENT_DURATION.labels(endpoint="/batch_predict").observe(duration)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
