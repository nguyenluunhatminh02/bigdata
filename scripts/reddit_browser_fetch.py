#!/usr/bin/env python3
"""Fetch a Reddit thread via a REAL browser (headless Chromium).

Why: Reddit blocks datacenter IPs on the .json API (HTTP 403) and returns
an HTML login page on old.reddit. The regular HTML page still renders for
a real browser, and the new UI server-renders each comment as a
<shreddit-comment> web component — so we scrape those straight from the
DOM. This is the same route proven manually via Playwright MCP; this
script makes it repeatable from the CLI.

Usage:
    python scripts/reddit_browser_fetch.py "https://www.reddit.com/r/<sub>/comments/<id>/..." > thread.json

Output shape matches scripts/analyze_reddit.py (the demo's
/api/analyze_reddit_file accepts both).
"""
import json
import re
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# Same URL shape rule as analyze_reddit.py — keep them in sync.
REDDIT_LINK_RE = re.compile(
    r"reddit\.com/r/(?P<sub>[A-Za-z0-9_]+)/comments/(?P<post>[A-Za-z0-9]+)", re.I)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _extract_from_page(page) -> dict:
    return page.evaluate(
        """() => {
          const clean = (t) => (t || '').replace(/\\s+/g, ' ').trim();
          const comments = [];
          for (const c of document.querySelectorAll('shreddit-comment')) {
            // Slot content is this comment's own body; #comment-body id can
            // be shared by nested replies and would duplicate text.
            const bodyEl = c.querySelector('[slot="comment"]');
            const body = clean(bodyEl ? bodyEl.textContent : '');
            if (!body) continue;  // deleted/removed/blank
            comments.push({
              author: c.getAttribute('author') || ' ',
              body,
              score: Number(c.getAttribute('score')) || 0,
              depth: Number(c.getAttribute('depth')) || 0,
              permalink: 'https://www.reddit.com' + (c.getAttribute('permalink') || ''),
              created_utc: null,
            });
          }
          const postTitle = clean(document.querySelector('h1')?.textContent) || '';
          return { comments, postTitle };
        }"""
    )


def _chromium_path() -> str | None:
    """Fall back to any already-downloaded chrome binary when playwright's
    own revision (1243) isn't installed yet — lets us run without waiting
    for `playwright install chromium`."""
    import glob
    for pat in ("chromium-*/chrome-linux*/chrome",
                "chromium_headless_shell-*/chrome-headless-shell-linux64/"
                "chrome-headless-shell"):
        hits = glob.glob(
            f"/home/kronosss2002/.cache/ms-playwright/{pat}")
        if hits:
            return sorted(hits)[-1]
    return None


def _launch_kwargs():
    """Prefer real Google Chrome (installed here) — reddit's challenge
    botwall treats a fresh headless Chromium more harshly. Fall back to
    any playright-downloaded chromium binary."""
    import shutil
    if shutil.which("google-chrome-stable"):
        return {"channel": "chrome"}
    path = _chromium_path()
    return {"executable_path": path} if path else {}


def fetch_thread(url: str, timeout_ms: int = 45000) -> dict:
    m = REDDIT_LINK_RE.search(url)
    if not m:
        raise ValueError(f"Cannot parse Reddit thread from: {url}")

    # Canonical URL: strip query params so the permalink in meta is clean.
    parsed = urlparse(url)
    canonical = f"https://www.reddit.com{parsed.path}"

    chrome_path = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, **_launch_kwargs(),
            args=["--disable-blink-features=AutomationControlled"],
        )
        # Do NOT override user_agent: datadome fingerprint-checks
        # navigator.userAgentData against the header UA, and a stale
        # hardcoded Chrome/126 against a real Chrome 15x is an instant
        # botwall trigger. Let the browser present its own UA.
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        page = context.new_page()
        try:
            page.goto(canonical, wait_until="domcontentloaded", timeout=timeout_ms)
            # Thread page renders comments progressively; the top-level
            # shreddit-comment elements are server-rendered but wait for
            # the first batch deterministically instead of sleeping.
            page.wait_for_selector(
                "shreddit-comment[permalink]", timeout=timeout_ms)
            # Comments lazy-load in batches as the page hydrates. Settle by
            # requiring the count to be stable across 2 checks spaced by the
            # wait, not a fixed sleep.
            last_count = 0
            stable_rounds = 0
            while stable_rounds < 2:
                page.wait_for_timeout(2000)
                n = page.evaluate(
                    "() => document.querySelectorAll('shreddit-comment').length")
                stable_rounds = stable_rounds + 1 if n == last_count else 0
                last_count = n
            data = _extract_from_page(page)
        finally:
            browser.close()

    if not data["comments"]:
        raise ValueError(
            f"No comments found on {canonical} — page may be blocked "
            f"(login/gandalf) or the thread is empty.")

    return {
        "meta": {
            "subreddit": m.group("sub"),
            "title": data["postTitle"],
            "post_url": canonical,
            "thread_total": len(data["comments"]),
        },
        "comments": data["comments"],
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: reddit_browser_fetch.py <reddit_thread_url>")
    try:
        res = fetch_thread(sys.argv[1])
    except Exception as e:  # noqa: BLE001
        sys.exit(f"reddit_browser_fetch failed: {e}")
    print(json.dumps(res, indent=2, ensure_ascii=False))