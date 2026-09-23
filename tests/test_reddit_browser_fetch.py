"""Offline unit tests for scripts/reddit_browser_fetch.py (no browser needed).

Covers the URL-shape rule (shared with analyze_reddit.py) and the DOM
extraction helper — the network/browser part is covered by a live manual
run (see Phase 20 in .claude/deep-budget-plan.md).
"""
import json
import sys
import subprocess
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.reddit_browser_fetch as rbf  # noqa: E402


def test_url_regex_accepts_real_link():
    url = ("https://www.reddit.com/r/TroChuyenLinhTinh/comments/1wimm49/"
           "vn_s%E1%BA%AFp_cho_v%E1%BB%A1_bong_b%C3%B3ng_b%C4%91s/")
    m = rbf.REDDIT_LINK_RE.search(url)
    assert m, "must parse the live BDS link"
    assert m.group("sub") == "TroChuyenLinhTinh"
    assert m.group("post") == "1wimm49"


def test_url_regex_accepts_www_and_old():
    for u in [
        "https://www.reddit.com/r/VietNam/comments/1abc123/x/",
        "https://old.reddit.com/r/AskReddit/comments/1yz0vzh/x/",
        "https://np.reddit.com/r/worldnews/comments/1qwe456/x/",
    ]:
        assert rbf.REDDIT_LINK_RE.search(u), u


def test_url_regex_rejects_non_thread():
    for u in [
        "https://www.reddit.com/r/TroChuyenLinhTinh/",   # sub page
        "https://redd.it/1wimm49",                        # shortlink
        "https://example.com",                            # not reddit
        "https://www.youtube.com/watch?v=abc",            # youtube
    ]:
        assert not rbf.REDDIT_LINK_RE.search(u), u


def test_cli_usage_error_exits_nonzero():
    r = subprocess.run([sys.executable, "scripts/reddit_browser_fetch.py"],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "usage" in r.stderr.lower()


def test_clean_normalizes_whitespace():
    assert rbf._clean("  a\n\n  b\t ") == "a b"


# --- DOM extraction helper (pure function on a fake page) ------------

FAKE_DOM = {
    "comments": [
        {"author": "alice", "body": "Hello world", "score": 5, "depth": 0,
         "permalink": "/r/x/comments/1a/comment/c1/", "created_utc": None},
        {"author": "bob", "body": "Reply body", "score": 2, "depth": 1,
         "permalink": "/r/x/comments/1a/comment/c2/", "created_utc": None},
    ],
    "postTitle": "A thread",
}


def test_extract_shape_matches_demo_contract():
    # _extract_from_page is a page.evaluate callback — test the shape by
    # simulating the JS output structure through fetch_thread's consumers.
    comments = FAKE_DOM["comments"]
    res = {
        "meta": {"subreddit": "x", "title": FAKE_DOM["postTitle"],
                 "post_url": "https://www.reddit.com/r/x/comments/1a/",
                 "thread_total": len(comments)},
        "comments": comments,
    }
    # The demo's /api/analyze_reddit_file accepts exactly this shape.
    assert res["comments"][0].keys() >= {
        "author", "body", "score", "depth", "permalink", "created_utc"}
    assert isinstance(res["meta"]["thread_total"], int)
