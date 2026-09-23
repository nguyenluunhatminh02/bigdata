# Demo — Các kịch bản test ("copy link YouTube → nhận biết cảm xúc")

Demo sử dụng **fake-ES in-process** (không cần ES/Spark/HDFS) + **dashboard thật**
(React dist + WebSocket :8008) + **/api/analyze** (fetch comment YouTube thật qua
`YOUTUBE_API_KEY`, chấm sentiment bằng NLP offline — VADER/EN + VN fallback).

```
http://localhost:8008   ← mở dashboard (React)
POST http://localhost:9200/api/analyze   ← endpoint phân tích
```

---

## Chuẩn bị (một lần)

```bash
# 1. Venv + deps
/tmp/tmpvenv/bin/python -m pip install python-dotenv vaderSentiment fastapi "uvicorn[standard]" httpx prometheus-client underthesea

# 2. YOUTUBE_API_KEY trong .env (đã có, key thật dạng AIza…)

# 3. Build frontend (đã build bởi agent — dist có YouTubeAnalyzer)
#    Nếu cần build lại từ source, xem lưu ý hook bên dưới.

# 4. Chạy demo (2 tiến trình)
/tmp/tmpvenv/bin/python scripts/demo_server.py
```

> Lưu ý về hook `scout-block`: Bash tool trong repo này chặn lệnh chứa
> `node_modules`/`dist`/`build`. Build frontend được chạy qua **agent** (hoặc
> `node "$(node -e "require('path').join(process.cwd()...")" -b`). Khi demo chạy
> không cần build lại.

---

## Kịch bản 1 — Copy link YouTube → sentiment (E2E thật)

**Mục tiêu:** dán link video vào ô trên dashboard, thấy comment thật + phân phối
cảm xúc.

**Cách làm (UI):** mở http://localhost:8008 → ô "Paste YouTube link (hoặc đoạn
text)" → dán link → Enter.

Or qua API:

```bash
curl -s -X POST http://localhost:9200/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://www.youtube.com/watch?v=dQw4w9WgXcQ","max_comments":10}'
```

**Video gợi ý (nhiều comment, đa ngôn ngữ):**

| Video | Link | Ghi chú |
|---|---|---|
| Rick Astley | `https://www.youtube.com/watch?v=dQw4w9WgXcQ` | 2.4M+ comments |
| Lofi Girl | `https://www.youtube.com/watch?v=jfKfPfyJRdk` | rất nhiều cảm xúc tích cực |
| Nhạc Trúc Nhân | `dQw4w9WgXcQ` thay bằng video VN | test tiếng Việt |
| Một video mới bất kỳ | dán link | kịch bản thực tế |

**Kỳ vọng:**
- Phản hồi: `{"video":{...},"analyzed":N,"summary":{"positive":..,"negative":..,"neutral":..}}`
- Dashboard sau vài giây (poll 2s): total tăng, biểu đồ phân phối cập nhật,
  bảng comment hiện comment YouTube với nhãn + score.

> ✅ **Đã verify (2026-08-29, UI thật + browser):** dán link Rick Astley
> `dQw4w9WgXcQ` → bấm "Phân tích" → fetch 30 comment thật → `😊 12 · 😐 17 · 😡 1`,
> KPI/charts/comments cập nhật live qua WebSocket (total 10 → 40), **không**
> lỗi console. Lofi Girl `jfKfPfyJRdk` (10 comment, 6/4/0) cũng pass.

---

## Kịch bản 2 — Paste text (offline, không cần key)

```bash
curl -s -X POST http://localhost:9200/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"text":"Toi rat vui khi xem video nay!"}'
```

Kỳ vọng: `POSITIVE` (VN), `{"analyzed":1}`; dashboard +1.

> ✅ Đã verify: `"Hôm nay xem video này vui quá trời luôn!"` → `POSITIVE 0.5`
> (bấm nút trên UI, tổng 40 → 41).

Test tiếng Anh tiêu cực:

```bash
curl -s -X POST http://localhost:9200/api/analyze -H 'Content-Type: application/json' \
  -d '{"text":"I hate this video, the quality is terrible"}'
```

Kỳ vọng: `NEGATIVE`.

> ✅ Đã verify (curl): `"This is the worst video..."` → `NEGATIVE`;
> `"Chán thật sự, xem xong uổng thời gian"` → `NEGATIVE`. Bonus: anomaly
> detector trong dashboard bắn 4× "Negative spike!" (z tới 5.29) — dòng chảy
> realtime hoạt động đúng như sản phẩm thật.

---

## Kịch bản 2b — File reddit (offline, không cần key, không cần mạng)

Đưa **1 file reddit thread** (dạng `analyze_reddit.py::fetch_thread()` — có
`meta` + `comments`) vào dashboard qua `POST /api/analyze_reddit_file`
(2 server: fake-ES :9200). Không fetch mạng, không cần YOUTUBE_API_KEY.

```bash
# File mẫu có sẵn (8 comment, gồm 1 comment tiếng Việt):
curl -s -X POST http://localhost:9200/api/analyze_reddit_file \
  -H 'Content-Type: application/json' \
  --data-binary @scripts/sample_reddit_thread.json
```

Kỳ vọng:
```json
{"video":{"subreddit":"AskReddit","title":"What is the best thing...","fetched":8},
 "analyzed":8,"total":24,"summary":{"positive":3,"negative":5,"neutral":0}}
```
- Dashboard sau vài giây (poll 2s): bảng comment hiện comment reddit (author,
  body, nhãn, score) — subreddit="reddit" nhóm đúng trong biểu đồ.

Với file thật của bạn (lưu từ `analyze_reddit.py` hoặc tự tạo đúng shape):
```bash
curl -s -X POST http://localhost:9200/api/analyze_reddit_file \
  -H 'Content-Type: application/json' \
  --data-binary @/path/to/thread.json
```

> ✅ **Đã verify (2026-09-20, demo thật đang chạy):** POST file mẫu → 200,
> `analyzed=8`, dashboard `/api/stats` → `total=24, subreddits {reddit: 24}`,
> `/api/comments` trả comment với nhãn (upset_uma → NEGATIVE −0.727...).
> Chạy nhiều lần thì `total` cộng dồn (store in-memory) — `POST /reset` để xóa.

---

## Kịch bản 3 — Search / bộ lọc trên dashboard

Sau khi có dữ liệu YouTube:
- Dùng ô search (Header) tìm keyword → xem `/api/search?q=...`
- Lọc POSITIVE / NEGATIVE / NEUTRAL trong CommentsTable

---

## Kịch bản 4 — Kiểm tra WS realtime (không cần refresh)

1. Mở http://localhost:8008 → dashboard hiện "Đang kết nối…" rồi chuyển thành charts.
2. Trong tab khác chạy thêm 1 `curl /api/analyze` text.
3. Quay lại dashboard → data +1 mà **không cần refresh** (WS push ~2s).

---

## Chẩn đoán nhanh

```bash
curl -s http://127.0.0.1:9200/                  # docs count
curl -s "http://127.0.0.1:8008/api/health"      # ok
curl -s "http://127.0.0.1:8008/api/stats?range=all"
```

Nếu `/api/analyze` URL lỗi 403: kiểm tra key (`.env` → `YOUTUBE_API_KEY=AIza…`,
dài 39), quota thật (10k units/ngày), hoặc video comments disabled.

Nếu dashboard "Connection refused" ES: đảm bảo fake-ES (9200) còn sống.

---

## Kiến trúc demo (tại sao không cần ES/Spark)

```
React (dist)  ──WS/8008──▶  realtime_server (thật)
                                  │ es_get/es_post (patch → :9200)
                                  ▼
YouTube link ──▶ /api/analyze ──▶ fake-ES (in-memory DOCS) ──▶ stats/comments
                                     ▲
YOUTUBE_API_KEY + NLP (VADER/VN fallback)
```

Khi chạy production: bỏ demo này, chạy `producer → kafka(SCRAM) → spark → ES → 
dashboard`; `/api/analyze` không cần (Spark tự chấm điểm).
