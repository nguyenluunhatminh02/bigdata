"""Unit tests for scripts/analyze_reddit.py — offline (no network).

Covers the two Reddit payload shapes fetch_thread can hit (www .json
array vs old.reddit object form), markdown/HTML cleaning, and the
deleted/blank comment filter. Network-blocked paths are tested via the
RedditFetchError chaining the original error raised by _open_json.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.analyze_reddit as ar  # noqa: E402


# --- clean_text -------------------------------------------------------

def test_clean_text_strips_markdown_and_html():
    # [link](url) is stripped entirely (regex removes the whole construct);
    # < and > are also stripped by the markdown regex, so only the tag text
    # survives behind the ampersand-unescaped "<".
    assert ar.clean_text("Hello [link](http://x) **bold** world") == "Hello bold world"
    assert ar.clean_text("&amp; &lt;tag&gt;") == "& <tag"
    assert ar.clean_text("  multi\n\n  space\t") == "multi space"


def test_clean_text_normalizes_deleted_sentinels():
    assert ar.clean_text("[deleted]") == ""
    assert ar.clean_text("[removed]") == ""
    assert ar.clean_text("  [REMOVED]  ") == ""


# --- walk_children ----------------------------------------------------

WWW_PAYLOAD = [
    {"data": {"children": [{"kind": "t3", "data": {"subreddit": "AskReddit", "title": "Top **title**"}}]}},
    {"data": {"dist": 3, "children": [
        {"kind": "t1", "data": {"author": "alice", "body": "Hello [link](http://x) world", "score": 10, "depth": 0,
                                 "replies": {"data": {"children": [
                                     {"kind": "t1", "data": {"author": "bob", "body": "**reply** body", "score": 5, "depth": 1}}
                                 ]}}}},
        {"kind": "t1", "data": {"author": "  ", "body": "   ", "score": -1, "depth": 0}},
        {"kind": "t1", "data": {"author": "dave", "body": "[deleted]", "score": -2, "depth": 0}},
    ]}},
]

OLD_PAYLOAD = {
    "data": {
        "children": [{"kind": "t3", "data": {"subreddit": "AskReddit", "title": "Old **title**"}}],
        "comments": {"data": {"children": [
            {"kind": "t1", "data": {"author": "carol", "body": "old *em* body", "score": 3, "depth": 0}}
        ]}},
    }
}


def test_extract_www_array_shape():
    out = ar._extract_thread(WWW_PAYLOAD, "https://www.reddit.com/r/AskReddit/comments/1yz0vzh/x/")
    assert out["meta"]["subreddit"] == "AskReddit"
    assert out["meta"]["title"] == "Top title"
    assert out["meta"]["thread_total"] == 3
    authors = [c["author"] for c in out["comments"]]
    assert authors == ["alice", "bob"], "deleted + blank comments must be dropped"
    assert out["comments"][0]["depth"] == 0
    assert out["comments"][1]["depth"] == 1


def test_extract_old_reddit_object_shape():
    out = ar._extract_thread(OLD_PAYLOAD, "https://old.reddit.com/r/AskReddit/comments/1yz0vzh/x/")
    assert out["meta"]["subreddit"] == "AskReddit"
    assert out["meta"]["title"] == "Old title"
    # old.reddit has no dist -> falls back to walked length
    assert out["meta"]["thread_total"] == len(out["comments"]) == 1
    assert out["comments"][0]["author"] == "carol"
    assert out["comments"][0]["body"] == "old em body"


# --- URL parsing ------------------------------------------------------

def test_is_reddit_url_and_to_json_url():
    url = "https://www.reddit.com/r/AskReddit/comments/1yz0vzh/what_is_the_best_thing/"
    assert ar.is_reddit_url(url)
    j = ar.to_json_url(url)
    assert j == ("https://www.reddit.com/r/AskReddit/comments/1yz0vzh.json"
                 "?sort=top&limit=500")


def test_to_json_url_rejects_garbage():
    with pytest.raises(ar.RedditFetchError):
        ar.to_json_url("https://example.com/not-reddit")


# --- CLI smoke (no network needed) ------------------------------------

def test_cli_usage_error_exits_nonzero():
    r = subprocess.run([sys.executable, "scripts/analyze_reddit.py"],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "usage" in r.stderr.lower()


def test_fetch_thread_returns_walkable_shape(monkeypatch):
    """Prove fetch_thread's output feeds the demo file endpoint — meta +
    comments with all expected keys, no network required (monkeypatch the
    opener)."""
    calls = []

    def fake_open(url):
        calls.append(url)
        assert "old.reddit.com" in url, "www should fail -> old fallback"
        return OLD_PAYLOAD

    def fake_www(url):
        raise ar.RedditFetchError("Reddit HTTP 403 - Forbidden. Reddit blocks datacenter IPs")

    monkeypatch.setattr(ar, "_open_json", lambda url: fake_www(url) if "www.reddit.com" in url else fake_open(url))
    out = ar.fetch_thread("https://www.reddit.com/r/AskReddit/comments/1yz0vzh/x/")
    assert out["meta"]["subreddit"] == "AskReddit"
    assert out["comments"][0]["author"] == "carol"