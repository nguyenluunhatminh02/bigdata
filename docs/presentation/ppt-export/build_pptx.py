#!/usr/bin/env python3
"""Build thuyet-trinh16.pptx from the 16 captured slide images.

Each slide = full-bleed 1920x1080 PNG (16:9) + speaker notes (deck text).
Image order must follow the deck. Run: python build_pptx.py
"""
from pptx import Presentation
from pptx.util import Inches
from pptx.enum.text import PP_ALIGN

SLIDE_DIR = "."
OUT = "thuyet-trinh16.pptx"

# (title, notes) per slide — notes = text content of each deck slide
SLIDES = [
    (
        "Hệ thống phân tích cảm xúc mạng xã hội thời gian thực trên nền tảng Big Data",
        "Kafka · Spark Structured Streaming · FastAPI NLP (PhoBERT / XLM-R / VADER) · Elasticsearch · React. "
        "7 nguồn dữ liệu · micro-batch 5s · WebSocket push 2s · tests 483/475 · coverage 83% (đo 21-22/09/2026). "
        "Triển khai compose-only trên 1 VM (từ 19/09/2026).",
    ),
    (
        "Đặt vấn đề",
        "Dữ liệu mạng xã hội thô: khối lượng lớn, đa định dạng, thời gian thực. "
        "1,6 triệu dòng tweet (Sentiment140), 20.822 bình luận tiếng Việt tự thu thập. "
        "7 nguồn · 24 feed RSS · micro-batch 5s · Kafka retention 168h · botwall ~30 phút retry · teencode.",
    ),
    (
        "Bản chất dữ liệu — khung 4V",
        "Volume: 1,6 triệu tweet + 20.822 VN + 1.218 Reddit. Velocity: micro-batch 5s, push 2s, 3 partitions, 168h. "
        "Variety: 7 nguồn, Việt/Anh. Veracity: teencode, không dấu, botwall Datadome, dead-letter queue.",
    ),
    (
        "Tầng thu thập — 7 producer",
        "simulated (Sentiment140) · reddit (OAuth2 + crawler dual-path) · youtube · newsapi · hackernews · rss (24 feed) · data_bot. "
        "Crawler Reddit vượt botwall: benchmark 50/50 thread, 1.218 bình luận, browser DOM + fallback urllib. "
        "Kafka cp-kafka:7.3.0, SCRAM-SHA-512, AclAuthorizer, 3 partitions, retention 168h, throughput thực đo ~2 msg/s.",
    ),
    (
        "Kiến trúc Lambda — Speed + Batch trên 1 VM",
        "20 service (18 mặc định + 2 profile). Ingestion: 7 producers → Kafka. Speed: Spark Streaming 3.3.0 micro-batch 5s + "
        "NLP batch mapInPandas. Batch: Parquet → HDFS + ml_train_pipeline. Serving: ES 8.12, React :8008 WS push 2s. "
        "Hợp đồng at-least-once + sink idempotent — KHÔNG phải exactly-once.",
    ),
    (
        "Lưu trữ 2 cấp — HDFS (cold) + Elasticsearch (hot)",
        "HDFS 3.2.1: namenode 9870/9000, datanode 9864, Spark ghi Parquet coalesce(1) mỗi 5s, replay/batch/training, "
        "checkpoint streaming. ES 8.12.0: single-node :9200, reddit_sentiment_index, upsert theo comment_id, dashboard poll 2s. "
        "Kafka không phải kho lưu trữ dài hạn — 168h chỉ là khung replay.",
    ),
    (
        "Tiền xử lý tiếng Việt — 4 bước",
        "1. Làm sạch/chuẩn hóa (19 emoji, bỏ URL/@/#, Unicode-safe, giữ dấu). 2. Dò ngôn ngữ (heuristic dấu VN mặc định; fastText lid.176 chỉ nếu có model, NFD chỉ cho cache). "
        "3. Tách từ (Spark Tokenizer, subword — không cần word-segmentation). 4. Loại stopword (181 từ EN của Spark, chưa có VN — nêu thẳng). "
        "VN: PhoBERT · EN: XLM-R ONNX int8 fallback VADER · Khác: NEUTRAL.",
    ),
    (
        "Trích xuất đặc trưng — TF-IDF vs PhoBERT",
        "TF-IDF + Spark ML (batch): HashingTF 10.000 features, LR/LinearSVC/NaiveBayes, split 80/20 seed 42. "
        "PhoBERT (speed): wonrax pre-finetuned, subword, 6/6 kiểm chứng thủ công, XLM-R ONNX int8 + VADER fallback. "
        "Chưa có số accuracy/F1 đo thực được commit.",
    ),
    (
        "Hệ sinh thái công nghệ — 20 service",
        "Kafka stack 7.3.0 (zookeeper/kafka SCRAM/schema-registry) · Spark 3.3.0 (master/worker 2GB 2 cores) · HDFS 3.2.1 · "
        "Elastic 8.12.0 (auth bật, kibana, es-provision) · Monitoring (Prometheus v2.51 6 scrape job đang bật (kafka/node/spark-master/zookeeper đã comment trong prometheus.yml), "
        "Grafana 10.4, Alertmanager, cadvisor) · sentiment-service FastAPI :8000 PhoBERT/XLM-R/VADER · alerting :9101 · "
        "React dashboard :8008 bind 127.0.0.1 auth bearer. 9 named volumes, network bigdata_net.",
    ),
    (
        "Huấn luyện mô hình",
        "Trung thực: không huấn luyện phân tán — mô hình phục vụ là pre-trained, job Spark ML chạy một node thủ công. "
        "VN: wonrax/phobert-base-vietnamese-sentiment. EN: XLM-R ONNX int8 (nlp/models/xlmr-int8.onnx). CPU-only. "
        "~500 req/s ~10ms là mục tiêu thiết kế (chưa benchmark). Data VN: 20.822 → 6.186 cân bằng, chia 80/20. "
        "Fine-tune XLM-R script sẵn sàng, CHƯA từng chạy (BLOCKED: no GPU, ~8h/epoch CPU, RAM 2.4GB).",
    ),
    (
        "So sánh phương pháp",
        "Ma trận 3x3 có thật trong code: HashingTF+IDF×LR (huấn luyện batch), CountVectorizer/HashingTF ngram 3, "
        "LinearSVC/NaiveBayes, PhoBERT wonrax (Đang phục vụ · 6/6), XLM-R ONNX int8 (Đang phục vụ), VADER fallback (Đang phục vụ). "
        "Không có accuracy/F1 đo thực; 0.85 trong test là mock.",
    ),
    (
        "Spark Structured Streaming — micro-batch 5s",
        "Dual-write: ES upsert (1000 entries/5MB) + Parquet append HDFS. Fault-tolerance: checkpoint HDFS, DLQ trigger 10s, "
        "failOnDataLoss=true + validate_kafka_offsets.py (WARN 100/FAIL 10.000). NLP: batch 100, timeout 2000ms, LRU 4096, "
        "circuit breaker. ~10K msg/s là mục tiêu thiết kế, chưa đo pipeline toàn phần.",
    ),
    (
        "Kết quả thực nghiệm",
        "Reddit 50/50 thread · 1.218 bình luận · phân bố nhãn 45,8/9,3/45,0 POS/NEG/NEU (2.000 comment YouTube, 76% VN — không phải accuracy) · "
        "72 bình luận E2E xuyên pipeline · 483 tests/475 passed. Coverage 83% (--cov=src, đo lại 22/09). Integration 15/15, "
        "security 44/44, bundle 586→35,4 kB, 24/25 claims đối chiếu được.",
    ),
    (
        "Dashboard — WebSocket 2 giây",
        "React :8008 WS push 2s (KPI, biểu đồ, bình luận), recharts, bundle 35,4 kB. Bảo mật: bind 127.0.0.1, auth bearer theo compose, fail-closed khi thiếu token. "
        "Anomaly: Z-score 30 mẫu, |z|>2,5 (negative_spike/positive_surge). Alerting :9101 ngưỡng 30% negative/15 phút. "
        "Observability: Prometheus 6 scrape job đang bật, Grafana provisioning, 9 alert rules (trạng thái runtime — kiểm tại /alerts).",
    ),
    (
        "Giá trị thực tiễn",
        "Giám sát thương hiệu theo từ khóa + cảnh báo khủng hoảng PR (anomaly |z|>2,5, webhook negative>30%/15 phút). "
        "Bằng chứng: Reddit 50/50 · 1.218 bình luận · YouTube 2.000 comment · 14 feed VN + 10 intl · crawl 3 thread 72 bình luận. "
        "Botwall Datadome retry ~30 phút chứng tỏ pipeline đọc được dữ liệu thật kể cả khi bị chặn.",
    ),
    (
        "Tổng kết",
        "Pipeline Big Data hoàn chỉnh 1 VM · 483 tests/475 passed/83% coverage · integration 15/15 · security 44/44 · P0→0 · "
        "24/25 claims. Giới hạn nêu thẳng: huấn luyện chưa phân tán, fine-tune VN chờ GPU, HDFS/ES verified statically, "
        "throughput lớn là mục tiêu thiết kế. Lộ trình: fine-tune XLM-R trên Colab, benchmark throughput thực, boot full stack.",
    ),
]


def build():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    for i, (title, notes) in enumerate(SLIDES, start=1):
        slide = prs.slides.add_slide(blank)
        pic = slide.shapes.add_picture(
            f"{SLIDE_DIR}/slide-{i:02d}.png",
            left=0, top=0,
            width=prs.slide_width,
            height=prs.slide_height,
        )
        # Speaker notes
        notes_slide = slide.notes_slide
        tf = notes_slide.notes_text_frame
        tf.text = f"{title}\n\n{notes}"

    prs.save(OUT)
    print(f"OK: {OUT} — {len(SLIDES)} slides")


if __name__ == "__main__":
    build()