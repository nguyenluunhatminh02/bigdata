#!/usr/bin/env python3
"""Save one MCP-fetched reddit thread from base64 supplied as $1 to
.benchmark/out/<post_id>.json and append a record to results.jsonl.
Usage: python mcp_save.py <url> <subreddit> <b64> [extra_err]
"""
import base64, json, os, re, sys

url, sub, b64 = sys.argv[1], sys.argv[2], sys.argv[3]
extra = sys.argv[4] if len(sys.argv) > 4 else ""
m = re.search(r"/comments/([A-Za-z0-9]+)", url)
slug = m.group(1) if m else "unknown"

data = json.loads(base64.b64decode(b64))
comments = data.get("comments", [])
count = len(comments)
title = data.get("postTitle", "")

if count and not extra:
    data["meta"] = {
        "subreddit": sub, "title": title, "post_url": url,
        "post_id": slug, "thread_total": count, "source": "mcp-browser-dom",
    }
    outdir = "/home/kronosss2002/bigdata/.benchmark/out"
    os.makedirs(outdir, exist_ok=True)
    with open(f"{outdir}/{slug}.json", "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    status = "ok"
else:
    status = "fail"
rec = json.dumps({"url": url, "slug": slug, "sub": sub, "status": status,
                  "comments": count, "title": title, "err": extra})
with open("/home/kronosss2002/bigdata/.benchmark/results.jsonl", "a") as f:
    f.write(rec + "\n")
print(rec, flush=True)
