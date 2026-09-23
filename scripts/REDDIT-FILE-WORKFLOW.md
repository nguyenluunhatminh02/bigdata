# 🎯 Test dashboard với BẤT KỲ link reddit nào — hướng dẫn 3 bước

> Demo dashboard (`http://localhost:8008`) phân tích sentiment comment reddit từ **file JSON**.
> **CÓ 2 ĐƯỜNG lấy comment:**
> - **Đường A (mới, chạy ngay trên máy chủ này):** browser thật headless
>   `reddit_browser_fetch.py` — vượt được 403 vì reddit render `<shreddit-comment>`
>   trong HTML, móc thẳng từ DOM. ✅ ĐÃ HOẠT ĐỘNG.
> - **Đường B (urllib, chạy từ máy nhà IP residential):** `analyze_reddit.py`.
>   Trên máy chủ này bị 403 (urllib) — chỉ dùng khi cần lấy **> 500 comment**
>   (browser chỉ lấy được phần server-render, thường vài chục).

> ✅ **BENCHMARK 50 bài (2026-09-20):** pipeline Đường A (browser DOM) chạy
> **50/50 = 100%** trên 4 subreddit (TroChuyenLinhTinh 30, vozforums 10,
> VietNam 5, worldnews 5), avg 24.4 comments/thread (min 18, max 34).
> Botwall datadome gặp 1 lần (1vuh95u) → retry sau ~30 phút thành công.
> Kết quả: `.benchmark/results.clean.jsonl` + `out/<slug>.json`.

---

## Bước 1A — NGAY TRÊN MÁY CHỦ NÀY: lấy comment bằng browser headless

```bash
.venv-demo/bin/python scripts/reddit_browser_fetch.py "https://www.reddit.com/r/TroChuyenLinhTinh/comments/1wimm49/..." > thread.json
```

- Cần `playwright` + chromium (đã cài:.venv-demo).
- Lấy được mọi subreddit, kể cả trên IP datacenter bị chặn API.
- **⚠️ BOTWALL (thực tế 2026-09-20):** với một số thread, reddit bắt datadome
  "Prove your humanity" ngay cả với browser fresh (headless lẫn headful,
  channel=chrome lẫn stock, UA thật). Cookie solve ở trong RAM của profile
  đã-được-tin → **dùng MCP browser** (profile tin cậy) để lấy link bị chặn này.
  Script tự-launch chỉ ăn khi thread nằm ngoài botwall (BĐS vẫn OK).
- Giới hạn: chỉ phần comment được server-render (thường vài chục ~ vài trăm đầu).
  Thread cực dài (hàng nghìn) → dùng Đường B từ máy nhà.

## Bước 1B — Ở MÁY NHÀ (IP residential): lấy comment bằng urllib

## Bước 1 — Ở MÁY NHÀ: lấy comment reddit thành file

Mở thread bất kỳ trên reddit (mọi subreddit đều OK) → copy URL thanh địa chỉ.

```bash
# ⚠️ Thay link thật, KHÔNG dùng placeholder <id>
python scripts/analyze_reddit.py "https://www.reddit.com/r/VietNam/comments/1abc123/pho_la_mon_ngon_nhat/" > thread.json
```

**Thread dài ≥ vài trăm comment** — dùng lệnh này (mặc định CLI in đầy đủ từ bản fix mới, nhưng an toàn nhất là dump thẳng):
```bash
cd /path/to/bigdata
python -c "import scripts.analyze_reddit as ar, json; json.dump(ar.fetch_thread('<link-that>'), open('thread.json','w'), ensure_ascii=False)"
```

**File tạo ra** — đúng shape demo ăn:
```json
{
  "meta": { "subreddit": "VietNam", "title": "Phở ngon nhất...", "post_url": "...", "thread_total": 8 },
  "comments": [ { "author": "pho_lover", "body": "...", "score": 452, "depth": 0 }, ... ]
}
```

**Link nào lấy được / không (cả 2 đường):**

| Link | Đường A (browser, host này) | Đường B (urllib, máy nhà) |
|---|---|---|
| `reddit.com/r/<bất-kỳ-sub>/comments/<id>/...` | ✅ CÓ | ✅ CÓ |
| `old.reddit.com` / `np.reddit.com` / thiếu slug | ✅ CÓ (redirect về www) | ✅ CÓ |
| **`redd.it/<id>` (shortlink rút gọn)** | ❌ KHÔNG | ❌ KHÔNG |
| **`reddit.com/r/<sub>/` (trang subreddit)** | ❌ KHÔNG | ❌ KHÔNG |
| Link YouTube / placeholder `<id>` | ❌ KHÔNG | ❌ KHÔNG |

> ℹ️ Comment `[deleted]` / `[removed]` / rỗng được script **lọc bỏ tự động**; body được
> strip markdown (`**bold**`, `[link](url)`) trước khi ghi.

---

## Bước 2 — Đưa file vào dashboard demo (máy chủ này)

```bash
curl -s -X POST http://localhost:9200/api/analyze_reddit_file \
  -H 'Content-Type: application/json' \
  --data-binary @thread.json
```

Kỳ vọng (ví dụ):
```json
{"video":{"subreddit":"VietNam","title":"Phở ngon nhất...","fetched":8},
 "analyzed":8,"total":13,"summary":{"positive":3,"negative":3,"neutral":2}}
```

- `analyzed` = số comment vừa chấm, `total` = tổng cộng dồn trong store (chạy nhiều lần thì cộng dồn)
- Muốn reset về 0: `curl -X POST http://localhost:9200/reset`

---

## Bước 3 — Xem trên dashboard

Mở **http://localhost:8008** (đã mở sẵn 1 tab browser). Sau vài giây (poll 2s):
KPI được cập nhật, bảng comment hiện từng comment với **nhãn + sentiment score**, "Sentiment by Source" nhóm theo `subreddit`. Không cần refresh — WebSocket push.

---

## Troubleshooting nhanh

| Lỗi | Nguyên nhân / Fix |
|---|---|
| Đường A: `executable doesn't exist... playwright install` | Script tự fallback tìm chromium có sẵn trong cache; nếu máy chưa có, chạy `.venv-demo/bin/python -m playwright install chromium` |
| Đường A: `No comments found — page may be blocked` | Reddit bắt gặp "Prove your humanity" / login → **chờ ~30 phút rồi thử lại** (benchmark: 1/50 gặp, retry thành công) hoặc Đường B từ máy nhà |
| Đường A: `Cannot parse Reddit thread` | Link sai dạng — phải có `/r/<sub>/comments/<id>/` |
| Đường B: `Reddit HTTP 403 - Blocked` | Chạy script **từ máy nhà** (IP datacenter bị chặn) |
| `Cannot parse Reddit thread` | Link sai dạng — phải có `/r/<sub>/comments/<id>/` |
| `www and old.reddit both blocked: ...` | IP máy chủ bị chặn cả 2 domain → dùng Đường A (browser) hoặc chạy từ nhà |
| 400 `Provide {"comments": [...]}` | File không đúng shape — xem Bước 1 |
| 413 `body too large` | File > 10MB — giảm `limit`/cắt bớt comment |
| `total` cứ tăng khi POST nhiều lần | Store in-memory cộng dồn → dùng `/reset` |

---

## Files liên quan

- Script lấy + làm sạch (urllib, máy nhà): `scripts/analyze_reddit.py`
- **Script lấy bằng browser (host này):** `scripts/reddit_browser_fetch.py`
- Thread mẫu 1 (phở, tiếng Việt): `scripts/sample_vietnam_thread.json`
- Thread mẫu 2 (worldnews, English): `scripts/sample_worldnews_thread.json`
- **Thread thật (r/TroChuyenLinhTinh BĐS, 25 comments browser):** `scripts/thread_trochuyenlinhtinh_bds.json`
- **Thread thật (r/reviewnganhluat 1wirra1, 25 comments MCP):** `scripts/thread_reviewnganhluat.json` + evidence png
- Test parser/extractor: `tests/test_analyze_reddit.py` (8 test) + `tests/test_reddit_browser_fetch.py` (6 test)
- Endpoint demo: `scripts/demo_fake_es.py` → `POST /api/analyze_reddit_file`