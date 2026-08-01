"""
Create Elasticsearch index mappings idempotently.

Creates (or updates) the index mappings used by the pipeline:
  - reddit_sentiment_index      (hot streaming docs)
  - sentiment_insights_daily    (batch analysis aggregates)

Idempotent: if an index already exists with the mapping, it is left untouched.
New fields are added via the update-mapping API when safe.

Usage:
    python scripts/create_es_mapping.py
    ES_URL=http://localhost:9200 python scripts/create_es_mapping.py
"""

import json
import os
import sys
import urllib.request
import urllib.error

ES_URL = os.getenv("ES_URL", "http://localhost:9200").rstrip("/")

# ---------------------------------------------------------------------------
# Index mapping definitions
# ---------------------------------------------------------------------------
REDDIT_INDEX = "reddit_sentiment_index"
REDDIT_MAPPING = {
    "mappings": {
        "properties": {
            "comment_id":       {"type": "keyword"},
            "author":           {"type": "keyword"},
            "body":             {"type": "text"},
            "cleaned_body":     {"type": "text"},
            "word_cloud_text":  {"type": "text"},
            "filtered_words":   {"type": "keyword"},
            "sentiment_score":  {"type": "float"},
            "sentiment_label":  {"type": "keyword"},
            "timestamp":        {"type": "date", "format": "epoch_millis"},
            "collected_at":     {"type": "date"},
            "subreddit":        {"type": "keyword"},
            "language":         {"type": "keyword"},
        }
    }
}

DAILY_INDEX = "sentiment_insights_daily"
DAILY_MAPPING = {
    "mappings": {
        "properties": {
            "date":             {"type": "date", "format": "yyyy-MM-dd"},
            "total_comments":   {"type": "long"},
            "avg_sentiment":    {"type": "float"},
            "positive_ratio":   {"type": "float"},
            "negative_ratio":   {"type": "float"},
            "neutral_ratio":    {"type": "float"},
        }
    }
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _http(method: str, url: str, body: dict | None = None) -> dict:
    """Issue an HTTP request to ES and return parsed JSON."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Read the error body so callers can inspect it
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"status": exc.code}
        payload["_http_status"] = exc.code
        return payload


def _index_exists(index: str) -> bool:
    """Return True if the index exists (HEAD request).

    ES returns HTTP 200 for an existing index, 404 for a missing one.
    ``urllib`` raises HTTPError on 404, which ``_http`` captures as
    ``{"_http_status": 404}``.
    """
    req = urllib.request.Request(f"{ES_URL}/{index}", method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except urllib.error.HTTPError as exc:
        return exc.code != 404
    except Exception:
        return False


def _ensure_index(index: str, mapping: dict) -> bool:
    """Create or update an index mapping. Returns True on success."""
    if _index_exists(index):
        # Add any missing fields via the update-mapping API (safe, additive).
        update = _http("PUT", f"{ES_URL}/{index}/_mapping", mapping["mappings"])
        if update.get("acknowledged"):
            print(f"  [update] {index}: mapping fields reconciled")
            return True
        print(f"  [skip]   {index}: already exists ({update})")
        return True

    resp = _http("PUT", f"{ES_URL}/{index}", mapping)
    if resp.get("acknowledged"):
        print(f"  [create] {index}: mapping created")
        return True
    print(f"  [error]  {index}: {resp}")
    return False


def main() -> int:
    print(f"ES: {ES_URL}")
    # Health check first — fail fast with a clear message
    health = _http("GET", f"{ES_URL}/_cluster/health")
    status = health.get("status", "unknown")
    if status in ("red", "unknown") and "cluster_name" not in health:
        print(f"  ERROR: ES not reachable at {ES_URL} (status={status})")
        return 1
    print(f"  Cluster: {health.get('cluster_name', '?')} (status={status})")

    ok = True
    ok &= _ensure_index(REDDIT_INDEX, REDDIT_MAPPING)
    ok &= _ensure_index(DAILY_INDEX, DAILY_MAPPING)

    print("Done.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
