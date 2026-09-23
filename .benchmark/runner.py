#!/usr/bin/env python3
"""Benchmark runner: test scripts/reddit_browser_fetch.py against N reddit
threads; log pass/fail with reason. Resume-safe via .benchmark/results.jsonl."""
import json, os, subprocess, sys, time, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "reddit_browser_fetch.py")
URLS = json.load(open(os.path.join(os.path.dirname(__file__), "urls.json")))
RESULTS = os.path.join(os.path.dirname(__file__), "results.jsonl")
OUTDIR = os.path.join(os.path.dirname(__file__), "out")

def log(msg): print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

def already_done():
    if not os.path.exists(RESULTS): return set()
    done = set()
    for line in open(RESULTS):
        try: done.add(json.loads(line)["url"])
        except Exception: pass
    return done

def classify(stderr: str, url: str, code: int) -> str:
    s = stderr.lower()
    if "failed to parse" in s or "cannot parse" in s: return "bad_url"
    if "prove your humanity" in s or "?solution=" in s or "botwall" in s: return "botwall"
    if "is not defined" in s: return "js_error"
    if "block" in s or "login" in s: return "login_wall"
    return "error"

def run_one(url: str) -> dict:
    slug = url.rstrip("/").split("/")[-2]
    rec = {"url": url, "sub": url.split("/r/")[1].split("/")[0], "post": slug, "t": time.time()}
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, SCRIPT, url], capture_output=True, text=True, timeout=120)
        dt = round(time.time() - t0, 1)
        rec["sec"] = dt
        if r.returncode == 0:
            d = json.loads(r.stdout)
            rec["status"] = "ok"
            rec["comments"] = len(d["comments"])
            rec["title"] = d["meta"]["title"][:60]
            json.dump(d, open(os.path.join(OUTDIR, f"{slug}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        else:
            rec["status"] = classify(r.stderr, url, r.returncode)
            rec["err"] = r.stderr.strip()[:180]
    except subprocess.TimeoutExpired:
        rec["status"] = "timeout"; rec["sec"] = 120.0
    except Exception as e:
        rec["status"] = "crash"; rec["err"] = str(e)[:180]
    return rec

def main():
    os.makedirs(OUTDIR, exist_ok=True)
    done = already_done()
    todo = [u for u in URLS if u not in done]
    log(f"total={len(URLS)} done={len(done)} todo={len(todo)}")
    for i, url in enumerate(todo, 1):
        log(f"[{i}/{len(todo)}] {url.split('/r/')[1].split('/')[0]}/{url.rstrip('/').split('/')[-2]}")
        rec = run_one(url)
        with open(RESULTS, "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        st = rec["status"]
        extra = f' | {rec.get("comments")} comments' if st == "ok" else f' | {rec.get("err","")[:100]}'
        log(f"  -> {st}{extra} ({rec.get('sec')}s)")
        time.sleep(2)  # pacing, tránh rate-limit reddit
    # summary
    print("\n=== SUMMARY ===")
    import collections
    counts = collections.Counter()
    per = collections.defaultdict(lambda: collections.Counter())
    for line in open(RESULTS):
        r = json.loads(line); counts[r["status"]] += 1; per[r["sub"]][r["status"]] += 1
    print("status:", dict(counts))
    for sub, c in sorted(per.items()): print(f"  {sub}: {dict(c)}")
    if counts["ok"]:
        print(f"success rate: {counts['ok']/len(URLS)*100:.0f}% ({counts['ok']}/{len(URLS)})")

if __name__ == "__main__":
    main()
