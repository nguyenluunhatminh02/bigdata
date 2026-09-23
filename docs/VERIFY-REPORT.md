# VERIFY-REPORT — Đánh giá production-readiness (2026-08-29)

Báo cáo xác minh dự án **Big Data Sentiment Analysis Platform** bằng deep-research workflow:
103 agent · 5 góc search · 21 nguồn fetched · 96 claims trích xuất → 25 claims verified
(3-phiếu phản biện độc lập) → 24 confirmed / 1 bị bác · đối chiếu trực tiếp code + config trong repo.

Trạng thái: **sau khi các thay đổi P0/P1 (xem git log) được thực hiện, các mục
"Deploy gates" bên dưới cần được re-verify bằng một lần `docker compose up` thật.**

> **📍 Deployment note (2026-09-22) — version hiện tại là 3.3.0, không phải 3.4.1.**
> Báo cáo này xác minh chống source **v3.4.1** (đúng thời điểm 2026-08-29). Stack
> deploy thực tế trên host chạy **Spark 3.3.0** (`docker-compose.boot.yml`, Spark images
> 3.3.0-hadoop3.3 + connector `spark-sql-kafka-0-10_2.12:3.3.0`) và deck thuyết trình
> ghi 3.3.0. Hệ quả: các mục bên dưới ghi "đã fix bởi upgrade 3.1.1 → 3.4.1" (SPARK-41375)
> hoặc "chưa fix trên 3.4.1" (SPARK-49878) là đúng chống source v3.4.1 nhưng **không áp
> dụng nguyên văn cho 3.3.0** — trên 3.3.0 cả hai issue đều thuộc nhánh cũ hơn và các
> mitigation (validation offset startup `validate_kafka_offsets.py` + `failOnDataLoss=true`)
> vẫn là biện pháp giữ nguyên. Cần re-verify các mục này trên 3.3.0 khi hạ tầng chạy
> lại đủ stack (xem "what is NOT verified" trong docs/STATUS.md).

---

## 1. Kết luận tổng quát

| Hạng mục | Kết luận | Confidence |
|---|---|---|
| Kiến trúc (true Lambda) | **Âm thanh, đúng chuẩn** — khớp pattern thật của các repo tham chiếu | high |
| Production-readiness | **CHƯA sẵn sàng** trước khi đóng 2 deploy gates P0/P1 bên dưới | high |
| Lỗi nằm ở đâu | Lớp **security/ops**, không phải concept thiết kế | high |

Kiến trúc Lambda (7 producers → Kafka → Spark Structured Streaming 3.4.1 + NLP microservice
qua `mapInPandas` + DLQ → dual-write ES 8.12 + HDFS Parquet) là pattern chuẩn đang chạy thật
trong [HashtagCashtag](https://github.com/shafiab/HashtagCashtag) và
[AleFlu/Big_Data](https://github.com/AleFlu/Big_Data) — thiết kế của dự án khớp, không cần đổi kiến trúc.

---

## 2. Deploy gates (P0/P1) — trước khi nói "production-ready"

### P0-1 — Kafka cluster đang zero security (verified 3-0, đối chiếu code thật)

- Trạng thái: PLAINTEXT listeners, không SASL, không TLS, không authorizer/ACLs
  ([docker-compose.yml](docker-compose.yml) `KAFKA_LISTENER_SECURITY_PROTOCOL_MAP
  =PLAINTEXT:PLAINTEXT,PLAINTEXT_INTERNAL:PLAINTEXT`; the k8s manifest mirror
  was retired with `k8s/` 2026-09-19).
- Hệ quả (nguồn: [Confluent security overview](https://docs.confluent.io/platform/current/security/overview.html),
  [Kafka authorization docs](https://kafka.apache.org/34/security/authorization-and-acls/)):
  không cấu hình authorizer → **mọi authorization check pass**; nếu cấu hình AclAuthorizer mà
  không có ACL nào → **ngoài super.users bị khóa hết**.
- Khuyến nghị đã áp dụng: SASL_SCRAM client auth (listener `SASL_SSL`), inter-broker SSL
  `ssl.client.auth=required`, tắt cổng PLAINTEXT, cấp ACL, bạn đồng hành schema-registry/connect
  dùng SCRAM credentials.

### P0-2 — Elasticsearch auth default TẮT (verified 3-0)

- Trạng thái: [docker-compose.yml](docker-compose.yml) `xpack.security.enabled=${ES_AUTH:-false}`
  — docs/side đã giả định bật xong, nhưng triển khai mặc định tắt (drift "default-vs-reality").
- Nguồn: [Elastic 8.12 secure-cluster](https://www.elastic.co/guide/en/elasticsearch/reference/8.12/secure-cluster.html)
  ("first principle: run ES with security enabled"; security on-by-default cho cluster mới).
- Khuyến nghị đã áp dụng: mặc định `ES_AUTH=true`; client dùng **API keys** (`POST /_security/api_key`,
  header `Authorization: ApiKey <base64(id:api_key)>` — nguồn
  [security-api-create-api-key](https://www.elastic.co/guide/en/elasticsearch/reference/8.13/security-api-create-api-key.html));
  loại bỏ `es.net.ssl.cert.allow.self.signed=true` ở default-path.

### P1-1 — Bug SPARK-49878: offset sai âm thầm (verified 3-0 chống source v3.4.1)

- [SPARK-49878](https://issues.apache.org/jira/browse/SPARK-49878) (Open/Unresolved, không fix trên
  branch-3.4 lẫn master): `fetchLatestOffsets` trong
  [KafkaOffsetReaderConsumer.scala](https://github.com/apache/spark/blob/v3.4.1/connector/kafka-0-10-sql/src/main/scala/org/apache/spark/sql/kafka010/KafkaOffsetReaderConsumer.scala#L342-L395)
  retry tối đa `fetchoffset.numretries` (mặc định 3) rồi **tiếp tục im lặng với offset sai (thường = 0)**
  thay vì fail — reprocess từ partition 0 và **ghi offset sai vào checkpoint**.
- Cộng hưởng với `failOnDataLoss=false` + retention 24–168h → một sự cố leader change có thể
  reprocess hàng ngày dữ liệu mà không có log lỗi.
- Giảm thiểu (đã áp dụng): startup validation so sánh checkpoint offsets vs topic head; quyết định
  hợp đồng data-loss thống nhất (mặc định `failOnDataLoss=true` với validation job mềm).

### P1-2 — Đánh đổi data-loss vs recovery là THẬT (confidence: medium, vote 2-1)

- `failOnDataLoss=false` + retention hữu hạn → dữ liệu hết hạn bị skip âm thầm. Thiệt hại có giới
  hạn vì sink idempotent (ES upsert theo `es.mapping.id=comment_id`, HDFS Parquet theo checkpoint),
  nhưng **khái niệm DLQ bị phá sản** nếu retry-topic quá retention.
- Chính sách đã chốt: **at-least-once + sink idempotent làm hợp đồng dữ liệu**, validation job lúc
  startup, retention Kafka cố định và được ghi rõ (NO tùy biến 24h "chữa cháy" ngoài contract).

---

## 3. Điểm đúng chuẩn — giữ nguyên (verified high, 3-0)

1. **Exactly-once-serving đúng chuẩn sách**: replayable source (Kafka + HDFS checkpoint) × sink
   idempotent (ES upsert `es.mapping.id=comment_id`, HDFS Parquet per-batch qua WAL).
   Nguồn: [Spark § Fault Tolerance Semantics](https://github.com/apache/spark/blob/v3.4.1/docs/structured-streaming-programming-guide.md),
   [ES-Hadoop Spark](https://www.elastic.co/guide/en/elasticsearch/hadoop/current/spark.html).
2. **Restart contract** (state schema / grouping keys / aggregates / sink-type không đổi giữa các
   restart cùng checkpoint): hiện dùng `mapInPandas` stateless trên windowed aggregation → rủi ro
   chứa được; quy tắc này đã thành luật deploy trong SECURITY-CONTRACT.md.
3. **SPARK-41375** (duplicate read do offsetLog rỗng) đã được sửa bởi upgrade 3.1.1 → 3.4.1
   (fixVersions 3.3.2/3.4.0) — không còn trong pipeline. Tàn dư "3.1.1" đã được dọn.

---

## 4. Roadmap (P2)

- **KRaft migration**: Kafka 4.0 đã bỏ ZooKeeper (chỉ còn KRaft) — topology ZooKeeper/schema-registry
  hiện tại là legacy. Lên lịch migration (an toàn nhất: cluster mới + replay từ HDFS).
- **Checkpoint migration plan** cho Spark upgrade kế tiếp (3.4.1 → 4.x): fresh checkpoint + replay
  hoặc transformWithState trên checkpoint mới.
- **Cloud deploy + compose boot test** (4 mục BLOCKED trong docs/STATUS.md) là điều kiện cuối
  cùng để xác nhận production-ready — báo cáo này không thay thế một lần `docker compose up` thật.

---

## 5. Sources chính

- [SPARK-49878 — JIRA](https://issues.apache.org/jira/browse/SPARK-49878) · [v3.4.1 KafkaOffsetReaderConsumer.scala](https://github.com/apache/spark/blob/v3.4.1/connector/kafka-0-10-sql/src/main/scala/org/apache/spark/sql/kafka010/KafkaOffsetReaderConsumer.scala)
- [SPARK-41375 — JIRA](https://issues.apache.org/jira/browse/SPARK-41375)
- [Spark Structured Streaming guide v3.4.1](https://github.com/apache/spark/blob/v3.4.1/docs/structured-streaming-programming-guide.md)
- [Confluent security overview](https://docs.confluent.io/platform/current/security/overview.html) · [security tutorial](https://docs.confluent.io/platform/current/security/security_tutorial.html)
- [Kafka 3.4 authorization & ACLs](https://kafka.apache.org/34/security/authorization-and-acls/)
- [Elastic 8.12 secure-cluster](https://www.elastic.co/guide/en/elasticsearch/reference/8.12/secure-cluster.html) · [create-api-key 8.13](https://www.elastic.co/guide/en/elasticsearch/reference/8.13/security-api-create-api-key.html)
- [ES-Hadoop Spark integration](https://www.elastic.co/guide/en/elasticsearch/hadoop/current/spark.html)
- Reference pipelines: [HashtagCashtag](https://github.com/shafiab/HashtagCashtag) · [AleFlu/Big_Data](https://github.com/AleFlu/Big_Data)
- [Kafka 4.0 upgrade docs (KRaft-only)](https://github.com/apache/kafka/blob/4.0.0/docs/upgrade.html) ·
  [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)