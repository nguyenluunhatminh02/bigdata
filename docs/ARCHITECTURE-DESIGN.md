# Thiết kế kiến trúc — Hệ thống phân tích cảm xúc mạng xã hội thời gian thực

> **Bản đồ chuẩn của hệ thống.** Mọi con số trong báo cáo và slide thuyết trình phải truy được về
> đây, rồi về file nguồn mà tài liệu này trích dẫn.
>
> **Nguyên tắc số 1 của tài liệu này:** phân biệt rõ *cấu hình khai báo* với *trạng thái thật
> tại thời điểm chạy*. Dự án có nhiều giá trị mặc định khác nhau giữa `.env`, `docker-compose.yml`
> và mã nguồn; chỉ con số nào đo được hoặc đọc được từ container đang chạy mới được gọi là "số thật".

---

## 1. Bản đồ tổng thể

```
                       ┌──────────── 7 nguồn dữ liệu ────────────┐
  Reddit · HackerNews · NewsAPI · YouTube · RSS(24 feed) · Sentiment140 · Data Bot
        │                          │                      │
        └──────────────────────────┴──────────────────────┘
                                   │
                          Kafka topic (SCRAM)
                                   │
                    ┌──────────────┴──────────────┐
                    │  Spark Structured Streaming │
                    │  micro-batch 5 s · AQE      │
                    └───┬──────────────────────┬───┘
                        │                      │
              ┌─────────┴────────┐   ┌─────────┴──────────┐
              │  Cold: Parquet   │   │  Fast: NLP score   │
              │  HDFS append     │   │  → /batch_predict  │
              │  mỗi 5 s        │   │  batch 100         │
              └──────────────────┘   │  timeout 2000 ms   │
                                     │  LRU client 4096   │
                                     └─────────┬──────────┘
                                               │
                    ┌──────────────────────────┼──────────────────────┐
                    │                          │                      │
            Elasticsearch 8.12            FastAPI :8000          WebSocket
            (upsert theo comment_id)      (dashboard đọc)        (push 2 s)
                    │                                               │
                    ├──────────► caddy :8090 (forward_auth)        │
                    │                                               │
                    └──────────► Grafana · Prometheus · Alertmanager
                                                                alerting-service
```

## 2. Vận hành: 4 file compose, 4 bộ số khác nhau

Đây là nguồn gây nhầm lẫn nhiều nhất trong tài liệu. Số đo thật:

| File | Mục đích | Service | Named volume | Cổng dashboard |
|---|---|---|---|---|
| `docker-compose.yml` | phát triển | **20** khai báo / **18** chạy | **9** | `127.0.0.1:8008:8008` |
| `docker-compose.boot.yml` | boot production | **22** | 9 | 8009 + 8008 |
| `docker-compose.prod.yml` | production (overlay) | ghi đè 15–16 service | không khai báo | — |
| `docker-compose.override.yml` | ghi đè dev | — | — | — |

**Ba con số khác nhau, đều đúng, tùy câu hỏi:**

- **20** = số service *khai báo* trong `docker-compose.yml`
- **18** = số service *thực sự khởi động* bằng `docker compose up` trần, vì
  `spark-submit` bị gate bởi `profiles: [submit]` và `es-provision` bởi
  `profiles: [provision]`
- **22** = số service của `docker-compose.boot.yml` (thêm `hn-producer`, `rss-producer`)

→ Vì vậy câu *"hệ thống có 19 service"* **không khớp số nào cả**. Khi viết, phải chọn rõ
đang nói *khai báo* hay *đang chạy*.

**9 named volume** (không phải 7):
`hadoop_namenode` · `hadoop_datanode` · `elasticsearch_data` · `kafka_data` ·
`prometheus_data` · `grafana_data` · `alertmanager_data` · `caddy_data` · `caddy_config`

**Về `bigdata_network`:** đây là *logical key* trong compose, **không phải tên network thật**.
Cả 3 file đều khai `name: bigdata_net`, nên tên Docker thật là `bigdata_net`
(`docker-compose.yml:11-13`, `boot:2-4`, `prod:180-186` — bản prod thêm ipam
`172.20.0.0/16`). Viết "network bigdata_network" là nói về khoá, không phải về tên.

> `docker-compose.prod.yml` chứa thẻ YAML `!reset` — `yaml.safe_load` **ném lỗi** với file này.
> Muốn đọc bằng máy thì phải đọc dạng text thô hoặc dùng loader nới lỏng. Đây là điểm hay
> gặp lỗi khi ai đó cố "verify bằng script".

### 2.1 Bẫy env: cùng một biến, ba giá trị

| Biến | `.env` | mặc định trong mã | `docker-compose.yml` | Thắng |
|---|---|---|---|---|
| `ALERT_WINDOW` | 120 | 120 (`sentiment_alert.py:39`) | **900** | compose khi chạy bằng compose |
| `CHECK_INTERVAL` | 30 | 30 (`sentiment_alert.py:40`) | **60** | compose |
| `NEG_THRESHOLD_PCT` | 25 | 25 (`sentiment_alert.py:41`) | **30** | compose |

→ Vì vậy **không được viết "cửa sổ 120 s" như một sự thật tuyệt đối** mà không ghi rõ chạy bằng
gì. Cách viết đúng: *"mặc định 120 s / 30 s / 25%; `docker-compose.yml` ghi đè thành
900 s / 60 s / 30%."*

### 2.2 Auth của dashboard: hai tầng, dễ mô tả sai

`docker-compose.yml` đặt `DASHBOARD_AUTH=on` — nhưng trong mã, `realtime_server.py:70`
mặc định là `off`. **Compose mới là thứ quyết định.** Ba tầng cần nói rõ:

| Tầng | Cơ chế | Khi nào kích hoạt |
|---|---|---|
| 1 | Bearer token (`DASHBOARD_TOKEN`) chặn REST + WS handshake | `DASHBOARD_AUTH=on` **và** token được đặt |
| 2 | **Fail-closed**: `on` mà token rỗng → từ chối mọi request, có log cảnh báo | `on` + token rỗng |
| 3 | Bootstrap token sinh ngẫu nhiên mỗi tiến trình, lấy qua `/api/token` | luôn khi `on` — để SPA lấy được token mà không cần hardcode |

Cổng publish `127.0.0.1:8008:8008` — **chỉ loopback**, không ra ngoài. Cổng public là
Caddy `:8090` đứng trước.

> Câu viết đúng: *"dashboard chạy trên loopback, auth bearer bật theo compose, fail-closed
> khi thiếu token."* Câu viết sai: *"auth bearer mặc định bật"* — bỏ qua việc mã mặc định là `off`.

## 3. Hai pipeline NLP song song — nguồn hiểu lầm lớn nhất

Dự án có **hai** đường chấm cảm xúc và chúng **khác nhau ở nhiều hằng số**:

| | Spark (`spark_processor.py`) | FastAPI (`nlp/`) |
|---|---|---|
| Token hóa | `Tokenizer` — **không** có `minLength` | `preprocess.tokenize(min_len=2)` — có |
| Stopword | `StopWordsRemover` — **181** từ, **không** có `http/com/reddit` | `preprocess.STOPWORDS` — **183** từ, **có** `http/com/reddit` |
| LRU | `nlp_client.CACHE_SIZE` = **4096** (client mỗi executor) | `model_loader` 8192 · `language_router` 4096 |
| Mô hình VN | cùng service | `vn-phobert-int8.onnx` ✓ tồn tại |

**Vì sao dễ nhầm:** danh sách 181 từ nằm *trong jar pyspark*, không phải trong gói Python —
`glob` trong `site-packages` trả về rỗng và rất dễ kết luận nhầm là "không có danh sách".
Đọc đúng:

```python
import pyspark, zipfile, glob, os
jar = glob.glob(os.path.join(os.path.dirname(pyspark.__file__), 'jars', 'spark-mllib_2.12-*.jar'))[0]
with zipfile.ZipFile(jar) as z:
    words = z.read('org/apache/spark/ml/feature/stopwords/english.txt').decode().split()
```

Hằng số client NLP (`src/processing/nlp_client.py:26-28`):
`NLP_BATCH_SIZE=100` · `NLP_TIMEOUT_MS=2000` · `NLP_CACHE_SIZE=4096` —
khớp đúng slide 8/9 của deck.

## 4. Trạng thái mô hình thật tại thời điểm này

| Thành phần | Khai báo | **Thực tế trên đĩa** | Hệ quả |
|---|---|---|---|
| PhoBERT VN | `NLP_VN_ONNX` | `vn-phobert-int8.onnx` (135,8 MB) | ✅ chạy thật |
| XLM-R EN | `NLP_MODEL_PATH` | **không có `xlmr-int8.onnx`** | ⤵️ rơi về VADER |
| fastText `lid.176` | `FASTTEXT_LID_PATH` | **không có `lid.176.bin`**, `fasttext` chưa cài | ⤵️ dùng heuristic dấu |
| `finetuned/` | — | rỗng | chưa fine-tune |

→ **Cách nói trung thực:** "Tiếng Việt dùng PhoBERT; tiếng Anh dùng XLM-R ONNX *khi tệp model
nạp được*, nếu không thì VADER; ngôn ngữ khác gán NEUTRAL." Không được viết
"dùng XLM-R cho tiếng Anh" như một sự thật không điều kiện.

Cũng lưu ý: `docs/ARCHITECTURE.md:181` còn mô tả fastText `lid.176` như đang dùng —
**stale**, mâu thuẫn với `nlp/models/README.md` (ghi reality). Nên sửa.

## 5. Frontend: đo lại bundle, đừng tin comment cũ

Số liệu build hiện tại (`src/dashboard/frontend/dist/`, entry theo `index.html`):

| Chunk | Kích thước |
|---|---|
| `index-DHBJ60y5.js` (entry) | **35,4 kB** |
| `charts-Csx7zYn4.js` (recharts) | 539,7 kB |
| `index-CLkLVuPC.js` | 27,3 kB |
| `index-BOc9O4GS.css` | 14,1 kB |

`manualChunks: {charts: ['recharts']}` tách đúng thư viện nặng. Con số **33,5 kB**
từng lặp ở 9 chỗ — `STATUS.md`, 3 file architecture HTML, `build_pptx.py`,
`build_native_pptx.py`, `generate_report.py`, deck `.pptx` và script diễn giải —
tất cả đều lấy từ comment cũ chứ không phải đo. **Đã sửa hết ngày 26/09.**
Số đo được là **35,4 kB** (`index-DHBJ60y5.js` = 36.199 byte).

> Bài học chung: **comment trong config là ý kiến, không phải phép đo.** Khi viết tài liệu,
> chạy build và đọc kích thước thật.

## 6. Hằng số học máy (đã đối chiếu — toàn bộ khớp)

Nguồn: `src/processing/ml_train_pipeline.py`

| Hằng | Giá trị | Dòng |
|---|---|---|
| `MIN_SAMPLES` | 5000 | 45 |
| `randomSplit` | 0.8 / 0.2, seed 42 | 80 |
| `ChiSqSelector(numTopFeatures)` | 5000 | 88, 119 |
| `HashingTF(numFeatures)` | 10 000 | 96, 106, 167 |
| `LogisticRegression` | maxIter 50, regParam 0.01, elasticNet 0.5 | 111 |
| `LinearSVC` | maxIter 50, regParam 0.01 | 112, 172 |

⚠️ **`CountVectorizer` không có `numFeatures` cố định** (`minDF=2`, `maxDF=0.95`) — chỉ
`HashingTF` là 10 000. Viết "HashingTF/CountVectorizer 10 000 đặc trưng" là sai một nửa.

## 7. Kafka

Đọc từ `docker-compose.yml` (giá trị nội tuyến, không phải biến):

| Thuộc tính | Giá trị |
|---|---|
| Image | `confluentinc/cp-kafka:7.3.0` (single broker) |
| `KAFKA_NUM_PARTITIONS` | 3 |
| `KAFKA_LOG_RETENTION_HOURS` | 168 (= 7 ngày) |
| `KAFKA_LOG_RETENTION_BYTES` | 1 073 741 824 (1 GiB) |
| `KAFKA_AUTHORIZER_CLASS_NAME` | `kafka.security.authorizer.AclAuthorizer` |
| Replication factor | 1 (đơn broker) |

## 8. Dữ liệu

- `data/sentiment140.csv` — 238.803.811 byte = **238,8 MB** ✓ nằm thật trong repo
- RSS: **24 feed = 10 quốc tế + 14 tiếng Việt**, `POLL_INTERVAL=180` s
- Dò `src/producers/rss_producer.py::DEFAULT_FEEDS` để đếm lại khi feed đổi

## 9. Danh sách kiểm trước khi viết bất cứ con số nào vào tài liệu

- [ ] Số này đếm được từ **mã nguồn** chứ không phải từ comment hay tài liệu cũ?
- [ ] Số này thuộc đường **Spark** hay đường **FastAPI**? Đã nói rõ chưa?
- [ ] Số này là **khai báo** hay **đang chạy**? (`xlmr-int8.onnx` là ví dụ điển hình)
- [ ] Chạy bằng compose nào? Biến môi trường nào ghi đè nó?
- [ ] Đã kiểm lại bằng script chạy được chưa, hay chỉ đọc? (`yaml.safe_load` với `!reset` sẽ ném lỗi)
- [ ] Có con số nào trong tài liệu mà tôi không tìm ra bằng chứng? → **xoá**, đừng đoán.
