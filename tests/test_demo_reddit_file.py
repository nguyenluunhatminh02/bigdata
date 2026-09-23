"""Tests for the demo fake-ES reddit-file ingest endpoint.

POST /api/analyze_reddit_file — takes a LOCAL reddit thread JSON (the shape
analyze_reddit.py::fetch_thread produces, or a bare {"comments": [...]}),
scores each comment offline with the NLP pipeline, ingests into DOCS, and
returns the same {video, analyzed, total, summary} shape as /api/analyze.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import demo_fake_es as fake_es  # noqa: E402

SAMPLE = ROOT / "scripts" / "sample_reddit_thread.json"


@pytest.fixture(autouse=True)
def _clean_docs():
    """Each test starts from an empty in-memory store."""
    fake_es.DOCS.clear()
    yield
    fake_es.DOCS.clear()


@pytest.fixture()
def client():
    return TestClient(fake_es.app)


def _load_sample():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


# ── Happy paths ─────────────────────────────────────────────────────────────

def test_ingest_full_thread_shape(client):
    """fetch_thread() output (meta + comments) scores + ingests."""
    body = _load_sample()
    resp = client.post("/api/analyze_reddit_file", json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["analyzed"] == 8
    assert data["total"] == 8
    assert set(data["summary"]) == {"positive", "negative", "neutral"}
    assert data["summary"]["positive"] + data["summary"]["negative"] + data["summary"]["neutral"] == 8
    assert data["video"]["subreddit"] == "AskReddit"
    assert data["video"]["title"] == body["meta"]["title"]


def test_ingest_metrics_match_docs(client):
    """Every ingested doc has the dashboard-required shape."""
    resp = client.post("/api/analyze_reddit_file", json=_load_sample())
    assert resp.status_code == 200
    summary = resp.json()["summary"]
    docs = fake_es.DOCS
    assert len(docs) == 8
    from collections import Counter
    dist = Counter(d["sentiment_label"] for d in docs)
    assert dist["POSITIVE"] == summary["positive"]
    assert dist["NEGATIVE"] == summary["negative"]
    assert dist["NEUTRAL"] == summary["neutral"]
    required = {"author", "body", "sentiment_label", "sentiment_score",
                "timestamp", "subreddit", "depth", "score"}
    for d in docs:
        assert required <= set(d)
        assert d["subreddit"] == "reddit"


def test_ingest_bare_comments_list(client):
    """{"comments": [...]} alone works (meta absent -> sensible defaults)."""
    body = _load_sample()
    bare = {"comments": body["comments"]}
    resp = client.post("/api/analyze_reddit_file", json=bare)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["analyzed"] == 8
    assert data["video"]["subreddit"] == "reddit"
    assert data["video"]["title"] == "Local reddit file"


def test_ingest_skips_malformed_rows(client):
    """Rows without body are skipped, not fatal; empty result -> 400."""
    body = _load_sample()
    body["comments"] = [{"author": "x"}, {}, {"body": "   "}, body["comments"][0]]
    resp = client.post("/api/analyze_reddit_file", json=body)
    assert resp.status_code == 200, resp.text
    assert resp.json()["analyzed"] == 1


def test_ingest_all_malformed_returns_400(client):
    resp = client.post("/api/analyze_reddit_file",
                       json={"comments": [{}, {"author": "no-body"}]})
    assert resp.status_code == 400
    assert "No valid comment rows" in resp.json()["error"]


# ── Error paths ─────────────────────────────────────────────────────────────

def test_missing_comments_400(client):
    resp = client.post("/api/analyze_reddit_file", json={"meta": {"x": 1}})
    assert resp.status_code == 400


def test_invalid_json_400(client):
    resp = client.post("/api/analyze_reddit_file", content=b"{not json",
                       headers={"Content-Type": "application/json"})
    assert resp.status_code == 400


def test_vn_comment_scored_vietnamese(client):
    """The Vietnamese comment in the fixture must be labelled POSITIVE."""
    resp = client.post("/api/analyze_reddit_file",
                       json={"comments": [
                           {"author": "pho_da_lo", "body": "Cuối tuần mình đi ăn "
                                                            "phở với gia đình, "
                                                            "vui quá trời luôn!"}
                       ]})
    assert resp.status_code == 200
    doc = fake_es.DOCS[0]
    assert doc["sentiment_label"] == "POSITIVE"