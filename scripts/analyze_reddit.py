#!/usr/bin/env python3
"""Reddit comment fetch -> clean -> normalize cho demo dashboard."""
import html
import json
import re
import sys
import urllib.request

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

REDDIT_LINK_RE = re.compile(
    r"reddit\.com/r/(?P<sub>[A-Za-z0-9_]+)/comments/(?P<post>[A-Za-z0-9]+)", re.I)
MARKDOWN_RE = re.compile(r"\[.*?\]\(.*?\)|[*_>`#~]")


class RedditFetchError(Exception):
    pass


def is_reddit_url(url: str) -> bool:
    return bool(REDDIT_LINK_RE.search(url))


def to_json_url(url: str) -> str:
    m = REDDIT_LINK_RE.search(url)
    if not m:
        raise RedditFetchError(f"Cannot parse Reddit thread from: {url}")
    return (f"https://www.reddit.com/r/{m.group('sub')}/comments/"
            f"{m.group('post')}.json?sort=top&limit=500")


def clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = MARKDOWN_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Reddit sentinel for removed/deleted comments — the empty string, not
    # the literal "[deleted]", so downstream scoring treats it as no-text.
    if text.lower() in {"[deleted]", "[removed]"}:
        return ""
    return text


def walk_children(children, depth, out):
    for child in children or []:
        d = child.get("data") or {}
        if child.get("kind") != "t1":
            continue
        body = clean_text(d.get("body"))
        if not body:
            # Deleted/removed/blank comment — drop it entirely (the demo's
            # /api/analyze_reddit_file does the same for malformed rows).
            continue
        out.append({
            "author": d.get("author", " "),
            "body": body,
            "score": d.get("score", 0),
            "depth": depth,
            "permalink": "https://www.reddit.com" + (d.get("permalink") or ""),
            "created_utc": d.get("created_utc"),
        })
        replies = ((d.get("replies") or {}).get("data") or {}).get("children") or []
        if replies:
            walk_children(replies, depth + 1, out)


def _open_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            # Reddit sometimes answers 200 with an HTML block page
            # (data.expanded-content placeholder) instead of JSON.
            if not resp.headers.get("Content-Type", "").startswith("application/json"):
                raise RedditFetchError(f"Reddit returned non-JSON ({resp.headers.get('Content-Type')})")
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise RedditFetchError(
            f"Reddit HTTP {e.code} - {e.reason}. "
            f"Reddit blocks datacenter IPs for .json; run this from a "
            f"residential IP, or import Playwright and fetch via a real browser."
        ) from e
    except RedditFetchError:
        raise
    except Exception as e:  # noqa: BLE001
        raise RedditFetchError(f"Reddit fetch failed: {e}") from e


def _extract_thread(payload: dict, url: str) -> dict:
    """Normalize the two shapes Reddit actually returns:

    - www (JSON .json endpoint): array [post_listing, comments_listing]
    - old.reddit.com:            object {"data": {..., "comments": {"data": {"children": [...]}}}}
    Both contain a top-level post and a comment listing; old.reddit's
    comments listing has no "dist", so fall back to the walked length.
    """
    if isinstance(payload, list) and len(payload) >= 2:
        post = ((payload[0].get("data") or {}).get("children") or [{}])[0].get("data") or {}
        listing = (payload[1].get("data") or {}) if len(payload) > 1 else {}
    else:
        data = (payload.get("data") or {}) if isinstance(payload, dict) else {}
        post = (((data.get("children") or [{}])[0]).get("data") or {}) or {}
        comments_data = (((data.get("comments") or {}).get("data") or {}))
        listing = comments_data or {}

    comments = []
    walk_children(listing.get("children") or [], 0, comments)

    return {
        "meta": {
            "subreddit": post.get("subreddit"),
            "title": clean_text(post.get("title")),
            "post_url": url,
            "thread_total": listing.get("dist", len(comments)),
        },
        "comments": comments,
    }


def fetch_thread(url: str) -> dict:
    # Try www first; old.reddit.com is a fallback for datacenter/IP blocks.
    www = to_json_url(url)
    try:
        payload = _open_json(www)
    except RedditFetchError as e:
        if "403" not in str(e):
            # Non-JSON/HTML response: not a block, just not the answer.
            raise
        old_url = "https://old.reddit.com" + www.split("reddit.com", 1)[1]
        try:
            payload = _open_json(old_url)
        except RedditFetchError as e2:
            raise RedditFetchError(
                f"www and old.reddit both blocked: {e}; {e2}"
            ) from e2
    return _extract_thread(payload, url)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: analyze_reddit.py <reddit_thread_url>")
    res = fetch_thread(sys.argv[1])
    # Full JSON, no truncation: the demo file endpoint takes the whole file
    # and a large thread must not lose its tail comments.
    print(json.dumps(res, indent=2, ensure_ascii=False))
