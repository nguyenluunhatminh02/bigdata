#!/usr/bin/env python3
"""Finalize one raw evaluate file: attach meta, write out/<slug>.json,
append results.jsonl. Usage: python finalize.py <raw_file> <url> <subreddit>
"""
import json, re, sys

raw_file, url, sub = sys.argv[1], sys.argv[2], sys.argv[3]
m = re.search(r"/comments/([A-Za-z0-9]+)", url)
slug = m.group(1) if m else "unknown"

data = json.load(open(raw_file))
comments = data.get("comments", [])
count = len(comments)
title = data.get("postTitle", "")

if count:
    data["meta"] = {
        "subreddit": sub, "title": title, "post_url": url,
        "post_id": slug, "thread_total": count, "source": "mcp-browser-dom",
    }
    with open(f"/home/kronosss2002/bigdata/.benchmark/out/{slug}.json", "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    status = "ok"
else:
    status = "fail"
rec = json.dumps({"url": url, "slug": slug, "sub": sub, "status": status,
                  "comments": count, "title": title, "err": ""})
with open("/home/kronosss2002/bigdata/.benchmark/results.jsonl", "a") as f:
    f.write(rec + "\n")
print(rec, flush=True)
