"""
Analyze YouTube video comments with the multi-language sentiment pipeline.

Usage:
    # By video URL or ID
    python scripts/analyze_youtube.py --video "https://www.youtube.com/watch?v=XXXX"
    # By search keyword (analyzes top N videos' comments)
    python scripts/analyze_youtube.py --search "Son Tung MTP" --max-comments 200
    # Limit comments per video
    python scripts/analyze_youtube.py --video XXX --max-comments 100 --top 10

Requires YOUTUBE_API_KEY env var (YouTube Data API v3, free).
Output: per-comment sentiment + summary (positive/negative/neutral counts).
"""

import argparse
import json
import os
import sys
import time
from collections import Counter
from urllib.parse import parse_qs, urlparse
import re
from urllib.request import Request, urlopen

# Ensure project root on path
_src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _src_root not in sys.path:
    sys.path.insert(0, _src_root)

def _load_env() -> None:
    """Load .env so YOUTUBE_API_KEY works when run directly (NOT at import).

    Loading at module level would mutate os.environ and pollute other tests /
    modules in the same process — only load when the script is actually run.
    """
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(_src_root, ".env"))
    except ImportError:
        pass

# Force UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

API_KEY = os.getenv("YOUTUBE_API_KEY", "")


def get_api_key() -> str:
    """Return YOUTUBE_API_KEY, refreshing from env after _load_env() runs."""
    global API_KEY
    if not API_KEY:
        API_KEY = os.getenv("YOUTUBE_API_KEY", "")
    return API_KEY
API = "https://www.googleapis.com/youtube/v3"


def _json_get(url: str) -> dict:
    req = Request(url, headers={"User-Agent": "BigDataSentiment/1.0"})
    with urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def _is_meaningful(text: str) -> bool:
    """True if the comment has real textual content (letters/digits).

    Filters out emoji-only / symbol-only comments ("❤❤❤", "🔥🔥🔥") that the
    sentiment models would mis-score as positive. Keeps anything with at least
    one letter or digit (including Vietnamese diacritics).
    """
    stripped = re.sub(r"[\W\s_]+", "", text, flags=re.UNICODE)
    return bool(stripped)


def video_id_from_url(url: str) -> str | None:
    """Extract video ID from various YouTube URL forms."""
    if not url:
        return None
    if "youtu.be/" in url:
        return url.split("youtu.be/")[1].split("?")[0]
    parsed = urlparse(url)
    if "youtube.com" in parsed.netloc:
        return parse_qs(parsed.query).get("v", [None])[0]
    # Already a raw ID?
    if len(url) == 11 and not url.startswith("http"):
        return url
    return None


def search_videos(keyword: str, max_results: int = 5) -> list[dict]:
    """Search YouTube for videos matching keyword."""
    url = (f"{API}/search?part=snippet&q={keyword}&type=video"
           f"&maxResults={max_results}&key={get_api_key()}")
    items = _json_get(url).get("items", [])
    return [
        {
            "id": it["id"]["videoId"],
            "title": it["snippet"]["title"],
            "channel": it["snippet"]["channelTitle"],
        }
        for it in items
    ]


def get_comments(video_id: str, max_comments: int = 300, max_total: int = 2000) -> list[str]:
    """Fetch top-level comments for a video (paginated).

    Up to 100 comments per page; we keep paging through nextPageToken until we
    have `max_comments` meaningful comments or the video runs out. `max_total`
    is a hard safety cap on raw API items processed (rate-limit protection);
    a short delay between pages keeps burst-y requests under the quota.
    """
    comments: list[str] = []
    page_token = ""
    fetched = 0
    while len(comments) < max_comments and fetched < max_total:
        url = (f"{API}/commentThreads?part=snippet&videoId={video_id}"
               f"&maxResults=100&textFormat=plainText&key={get_api_key()}")
        if page_token:
            url += f"&pageToken={page_token}"
        data = _json_get(url)
        items = data.get("items", [])
        fetched += len(items)
        if not items:
            break  # no more pages
        for it in items:
            snippet = it["snippet"]["topLevelComment"]["snippet"]
            text = snippet.get("textDisplay", "").strip()
            if len(text) >= 2 and _is_meaningful(text):
                comments.append(text)
            if len(comments) >= max_comments:
                break
        page_token = data.get("nextPageToken", "")
        if not page_token:
            break
        time.sleep(0.6)  # play nice with the quota across many pages
    return comments[:max_comments]


def analyze(text: str) -> tuple[str, str, float]:
    """Return (language, label, score) via the NLP pipeline."""
    from nlp.sentiment_service import _analyze
    from nlp.language_router import detect_language

    lang = detect_language(text)
    score, label = _analyze(text)
    return ("vi" if lang == "VIETNAMESE" else "en"), label, score


def main():
    _load_env()  # only when run directly
    ap = argparse.ArgumentParser(description="Analyze YouTube comments sentiment")
    ap.add_argument("--video", help="video URL or ID")
    ap.add_argument("--search", help="search keyword (analyzes top videos)")
    ap.add_argument("--max-comments", type=int, default=100)
    ap.add_argument("--top", type=int, default=10, help="top comments to print")
    ap.add_argument("--export", default="", help="optional JSON export path")
    args = ap.parse_args()

    if not get_api_key() or "your_" in get_api_key():
        print("❌ Chua co YOUTUBE_API_KEY. Vui long: (xem huong dan trong cau tra loi)")
        sys.exit(1)

    # Collect video IDs
    videos = []
    if args.video:
        vid = video_id_from_url(args.video)
        if not vid:
            print(f"❌ Khong the lay video ID tu: {args.video}")
            sys.exit(1)
        videos = [{"id": vid, "title": args.video, "channel": "?"}]
    elif args.search:
        videos = search_videos(args.search, max_results=3)
        print(f"🔎 Tim thay {len(videos)} video cho '{args.search}':")
        for v in videos:
            print(f"   - [{v['id']}] {v['title'][:60]}")
    else:
        ap.print_help()
        sys.exit(1)

    all_results = []
    for v in videos:
        try:
            comments = get_comments(v["id"], args.max_comments)
        except Exception as exc:
            print(f"⚠️ Video {v['id']}: khong lay duoc comment ({exc})")
            continue
        if not comments:
            print(f"⚠️ Video {v['id']}: khong co comment")
            continue

        print(f"\n📹 [{v['id']}] {v['title'][:60]}")
        print(f"   {len(comments)} comments -> phan tich cam xuc...")

        # Analyze each comment (with simple progress)
        analyzed = []
        for i, c in enumerate(comments, 1):
            lang, label, score = analyze(c)
            analyzed.append({"text": c, "lang": lang, "label": label, "score": round(score, 3)})
            if i % 20 == 0 or i == len(comments):
                print(f"   ... {i}/{len(comments)}")

        all_results.extend(analyzed)

        # Per-video summary
        labels = Counter(a["label"] for a in analyzed)
        langs = Counter(a["lang"] for a in analyzed)
        print(f"   ✅ TOM TAT video nay: POSITIVE={labels.get('POSITIVE',0)} "
              f"NEGATIVE={labels.get('NEGATIVE',0)} NEUTRAL={labels.get('NEUTRAL',0)} "
              f"| VN={langs.get('vi',0)} EN={langs.get('en',0)}")

    if not all_results:
        print("❌ Khong co comment nao phan tich duoc.")
        sys.exit(1)

    # Overall summary
    total = len(all_results)
    labels = Counter(a["label"] for a in all_results)
    langs = Counter(a["lang"] for a in all_results)
    pos_pct = labels.get("POSITIVE", 0) / total * 100
    neg_pct = labels.get("NEGATIVE", 0) / total * 100

    print("\n" + "=" * 55)
    print("📊 KET QUA TONG HOP")
    print("=" * 55)
    print(f"   Tong comments:  {total}")
    print(f"   POSITIVE:       {labels.get('POSITIVE',0)} ({pos_pct:.1f}%)  😊")
    print(f"   NEGATIVE:       {labels.get('NEGATIVE',0)} ({neg_pct:.1f}%)  😡")
    print(f"   NEUTRAL:        {labels.get('NEUTRAL',0)} ({100-pos_pct-neg_pct:.1f}%)  😐")
    print(f"   Tieng Viet:     {langs.get('vi',0)}  |  Tieng Anh: {langs.get('en',0)}")

    # Top comments
    print(f"\n🏆 TOP {args.top} COMMENT (theo do tich cuc/tiêu cuc):")
    ranked = sorted(all_results, key=lambda a: abs(a["score"]), reverse=True)
    for a in ranked[:args.top]:
        emoji = "😊" if a["label"] == "POSITIVE" else ("😡" if a["label"] == "NEGATIVE" else "😐")
        print(f"   {emoji} [{a['label']:<8} {a['score']:+.2f}] {a['text'][:80]}")

    if args.export:
        with open(args.export, "w", encoding="utf-8") as f:
            json.dump({"video": videos, "comments": all_results}, f, ensure_ascii=False, indent=2)
        print(f"\n💾 Da export: {args.export}")


if __name__ == "__main__":
    main()
