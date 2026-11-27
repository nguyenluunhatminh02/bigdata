# OPS GUIDE — BigData Stack Local (bật/tắt máy)

> Cập nhật: 2026-09-25. Máy đang chạy **3 stack độc lập** trên cùng host.
> Toàn bộ data (ES index, Kafka log, HDFS, Postgres) nằm trong **anonymous volumes** — **KHÔNG bao giờ `down -v`**.

---

## ⚡ TẮT / BẬT NHANH

```bash
# ── TẮT TOÀN BỘ STACK BIGDATA (mai bật lại ko mất gì) ──
cd /home/kronosss2002/bigdata
docker compose -f docker-compose.boot.yml stop

# ── BẬT LẠI TOÀN BỘ ──
cd /home/kronosss2002/bigdata
docker compose -f docker-compose.boot.yml up -d
```

> ⚠️ `stop` ≠ `down`:
> - **`stop`** = dừng container, GIỮ data + cấu hình → bật lại nhanh bằng `up -d`. **Đây là lệnh bạn cần.**
> - **`down`** = xóa container + network (data vẫn còn trừ khi thêm `-v`). Chỉ dùng khi dọn sạch/rebuild.
> - **`down -v` = MẤT SẠCH DATA** (ES, Kafka, HDFS, PG). Cấm dùng.

---

## 📊 TRỰC QUAN (GUI)

| Công cụ | URL | Dùng để |
|---|---|---|
| **Portainer** | `https://localhost:9443` (cert tự ký → Advanced → Proceed) | **Bấm nút Start/Stop từng container**, xem log & stats CPU/RAM |
| **Grafana** | `http://127.0.0.1:3030` (admin/admin) | Dashboard metrics (Prometheus) |
| **Prometheus** | `http://127.0.0.1:9090` | Truy vấn metrics thô |
| **Dashboard bigdata** | `http://127.0.0.1:8090` | UI phân tích sentiment |

---

## 🗂 3 STACK TRÊN CÙNG 1 MÁY

### 1) `bigdata-boot` (CÁI CHÍNH) — 21 container đang chạy
Compose file: `docker-compose.boot.yml` trong `/home/kronosss2002/bigdata`
Restart policy: tất cả `unless-stopped`

| Nhóm | Container | Port host | Ghi chú |
|---|---|---|---|
| **Kafka** | zookeeper, kafka, schema-registry | kafka `9092`, schema-reg `8084` | schema-reg phụ thuộc kafka |
| **HDFS/Spark** | namenode (9000/9870), datanode (9864), spark-master (8080/7077), spark-worker (8082), spark-submit | | spark-submit dùng profile `submit` |
| **ES** | elasticsearch | `9201` (thật 9200) | bật lại mất 1-2p mới healthy |
| **App** | dashboard (8008/8009), caddy (8090), analyzer (8010), sentiment-service (8002) | | **analyzer thuộc file legacy** (xem mục 6) |
| **Ingest** | hn-producer, rss-producer | | + host process riêng (mục 4) |
| **Monitor** | prometheus (9090), grafana (3030), alertmanager (9093), alerting-service (9101), cadvisor (8083), elasticsearch-exporter (9114) | | |

### 2) `lms_ielts` (project LMS — KHÔNG phải bigdata)
Compose: `/home/kronosss2002/project/LMS_IELTS/docker-compose.prod.yml`
Container: postgres (5433), redis (6379), tts (5050), pronunciation (5051), backup, web
> ⚠️ **`ielts-lms-web` đang crash-loop "Restarting"** — nginx không tìm thấy upstream `api` vì `ielts-lms-api` exited 6 ngày. Kiểm tra/khởi động `api` thì web hết restart.

### 3) `kiwi-tcms`
Compose: `/home/kronosss2002/kiwi-tcms/docker-compose.yml` — kiwi_web (8081/8444), kiwi_db

### Ngoài docker (host process)
- **cloudflared** (PID thay đổi, `ps aux | grep cloudflared`) — tunnel phục vụ `sentiment.caphesuachua.blog` → localhost:8090. **Tắt nó = mất web public.**
- **python host producers**: `src/producers/hackernews_producer.py` (PID 1818884), `src/producers/rss_producer.py` (PID 2988979)
- Port 8741/8792/8199/1903 (python, chức năng chưa rõ)

---

## 🔍 TRUY VẤN NHANH

```bash
cd /home/kronosss2002/bigdata
docker compose -f docker-compose.boot.yml ps -a        # trạng thái stack
docker ps                                              # mọi container trên máy
docker stats --no-stream                               # CPU/RAM thời gian thực
ss -tlnp                                               # port host đang nghe
docker logs --tail 50 analyzer                         # log container bất kỳ
curl -s http://localhost:8090/api/health               # smoke test qua Caddy
```

---

## 🔧 BẬT/TẮT TỪNG NHÓM

```bash
# Kafka (zookeeper + kafka + schema-registry)
docker compose -f docker-compose.boot.yml up -d zookeeper kafka schema-registry
docker compose -f docker-compose.boot.yml stop zookeeper kafka schema-registry

# Spark (kèm profile submit nếu muốn chạy spark-submit)
docker compose -f docker-compose.boot.yml --profile submit up -d spark-master spark-worker spark-submit
docker compose -f docker-compose.boot.yml stop spark-master spark-worker spark-submit

# Elasticsearch
docker compose -f docker-compose.boot.yml up -d elasticsearch
docker compose -f docker-compose.boot.yml stop elasticsearch

# Dashboard (UI chính 8090 qua Caddy, hoặc 8008 trực tiếp)
docker compose -f docker-compose.boot.yml up -d dashboard
docker compose -f docker-compose.boot.yml stop dashboard

# Analyzer ⚠️ thuộc file legacy → dùng docker theo container name
docker start analyzer
docker stop analyzer

# Sentiment-service
docker compose -f docker-compose.boot.yml up -d sentiment-service
docker compose -f docker-compose.boot.yml stop sentiment-service

# Caddy (entrypoint 8090 + public URL)
docker compose -f docker-compose.boot.yml up -d caddy
docker compose -f docker-compose.boot.yml stop caddy

# Producers (hn + rss — container)
docker compose -f docker-compose.boot.yml up -d hn-producer rss-producer
docker compose -f docker-compose.boot.yml stop hn-producer rss-producer

# Chạy 1 lần: provision ES
docker compose -f docker-compose.boot.yml --profile provision up es-provision
```

---

## 🚨 LƯU Ý QUAN TRỌNG

1. **KHÔNG `down -v`** — anonymous volumes chứa toàn bộ data.
2. **Dashboard trap**: frontend baked trong image tại `/app/src/dashboard/frontend/dist` (KHÔNG phải `/app/dist`). Đổi source frontend phải:
   `docker compose -f docker-compose.boot.yml up -d --build dashboard` rồi re-copy file crawler nếu cần (xem memory Phase 41/46/47).
3. **analyzer** quản lý qua `docker compose -f docker-compose.boot.yml` có thể bị recreate theo file legacy — muốn ổn định dùng `docker start/stop analyzer`.
4. **spark-submit**: `up -d` đơn thuần KHÔNG bật lại (profile `submit`). Muốn bật: thêm `--profile submit`.
5. **Tunnel cloudflared** là host process — `stop` stack không tắt nó. Tắt công khai web: `pkill cloudflared` (không khuyến khích).
6. Stack khác (lms_ielts, kiwi, mc backend) không bị đụng bởi lệnh boot.yml.
7. Git HEAD hiện tại `000911f`; working tree dirty ở docs/presentation — không bake vào image nên không ảnh hưởng deploy.