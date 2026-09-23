# SECURITY-CONTRACT — Thống nhất & Bắt buộc (2026-08-29)

Hợp đồng duy nhất cho lớp security/data-truth của pipeline. Mọi triển khai (docker-compose,
scripts, code) **bắt buộc** tuân theo tài liệu này; nếu một triển khai lệch → đó là bug.

Nguồn gốc: [docs/VERIFY-REPORT.md](VERIFY-REPORT.md) (deep-research 103-agent, 24 claims
confirmed). File này là phần "luật", report là phần "bằng chứng".

---

## 1. Kafka — xác thực & phân quyền (BẮT BUỘC khi production)

1. **Listener** (mỗi broker):
   - `SASL_PLAINTEXT://<host>:9092` — **external, loopback dev** (host producers/CLI).
     SCRAM-auth bắt buộc — không còn PLAINTEXT *unauthenticated* listener nào được phục vụ.
     Ghi chú bảo mật: TLS tùy chọn trên loopback; **nếu listener này từng được expose ra
     mạng khác loopback → bắt buộc nâng lên SASL_SSL + real CA**.
   - `SASL_PLAINTEXT://<host>:29092` — **internal** (docker network / k8s cluster):
     SCRAM-auth bắt buộc như external. TLS inter-broker/service là mục P2 (todo riêng);
     khi nâng → `SASL_SSL` + `ssl.client.auth=required`, keystore/truststore PEM sinh
     tự động (scripts/gen_certs.sh), real CA khi production.
2. **Cơ chế**: **SASL_SCRAM-SHA-512**, user `admin` (super.user) + user `client` (ứng dụng).
   Alias bắt buộc: `KAFKA_SASL_MECHANISM=SCRAM-SHA-512` (KHÔNG dùng PLAIN - chỉ để tương thích
   ngược cloud cũ; confluent-local dùng SCRAM).
3. **Authorizer**: `authorizer.class.name` = `kafka.security.authorizer.AclAuthorizer` với
   `super.users=User:admin`. **ACL mặc định cấm hết trừ super.user** — mọi app phải có ACL tường minh.
4. **Inter-broker**: chạy qua `SASL_SSL` với `ssl.client.auth=required` (SCRAM token + TLS
   encryption bắt buộc ở mọi hop giữa các broker/service container).
5. **ACL tối thiểu (đã cấp khi tạo broker-credentials)**:
   ```text
   --allow-host '*' --operation All --topic '*' --group '*' --cluster
   ```
   Áp dụng cho `User:admin` (super) — app client tinh chỉnh sau theo nhu cầu thật.
6. **Retention (hợp đồng dữ liệu)**: `KAFKA_LOG_RETENTION_HOURS=168` (7 ngày) — **cố định**,
   không hạ xuống 24h khi "chữa cháy" disk (RUNBOOK cũ) vì nó mở rộng cửa sổ silent data-loss
   dưới `failOnDataLoss`.

## 2. Elasticsearch — xác thực (MẶC ĐỊNH BẬT)

1. `xpack.security.enabled` **mặc định `true`** (KHÔNG còn drift "docs giả định bật, compose tắt").
   Dev muốn tắt → set `ES_AUTH=false` một cách **tường minh**.
2. Credentials từ **secret duy nhất**:
   - `ELASTIC_PASSWORD` → tài khoản superuser `elastic` (chỉ admin tooling/human).
   - `ES_PASSWORD` → tài khoản ứng dụng (đặt tên `es_app` — tự tạo sẵn README/scripts); mọi
     client (spark/dashboard/alerting/kibana) dùng user này, KHÔNG dùng `elastic`.
   - **API keys**: `POST /_security/api_key` — `Authorization: ApiKey <base64(id:api_key)>`
     (không cần lưu password phía client). Ưu tiên cho client mới.
3. **TLS**: sản xuất dùng CA hợp lệ; **KHÔNG** dùng `es.net.ssl.cert.allow.self.signed=true` ở
   production. Self-signed chỉ trong dev bootstrap.

## 3. Spark — cấu hình

1. **failOnDataLoss**: mặc định `true` (safe). Khi `false` được set tường minh → validation job
   bắt buộc.
2. **Validation job** (`scripts/validate_kafka_offsets.py`): chạy TRƯỚC khi start spark-streaming:
   - Đọc topic head offsets (linear seek) + so checkpoint offsets (COMMITTED) → cảnh báo
     cả 2 mode STARTING_OFFSETS: checkpoint-exists (resume) / none (latest).
   - Quyết định: mất > X records → WARN; topic trống + checkpoint không tồn tại → INFO.
3. **Restart contract** (luật deploy — từ VERIFY-REPORT §3.2): KHÔNG đổi state-schema / 
   grouping-keys / aggregates / sink-type giữa các restart cùng checkpoint; thay đổi → 
   fresh checkpoint + replay từ Kafka (hoặc validation job trước).

## 4. Deploy (docker-compose — k8s/Helm retired 2026-09-19)

1. Mọi secret: `.env` của VM (gitignored) + compose `env_file`; không có k8s
   Secret nữa — transient credentials cũng nằm trong `.env` (file tạm như
   `.env.kafka` sinh bởi bootstrap script chỉ ở dev host, không commit).
2. Không hardcode credentials trong compose/script (kể cả comment).

## 5. Quy tắc tài liệu

1. Nếu một hướng dẫn (RUNBOOK, README, script) đưa ra giá trị khác contract → **sửa tài liệu**,
   không sửa contract. (Vi phạm đã biết: RUNBOOK retention 24h → đã cập nhật.)
2. Mọi cổng public (9092/9200/5601/...) khi production cần cân nhắc network policy / ingress —
   trách nhiệm deploy, ngoài contract.
3. Dev bootstrap (P0 — broker không boot được nếu thiếu JAAS): chạy **stage 1
   trước** `docker compose up`:
   ```bash
   ./scripts/bootstrap_kafka_security.sh             # pre-boot: viết JAAS + client configs
   docker compose up -d
   ./scripts/bootstrap_kafka_security.sh --users     # sau khi broker/ZK lên: SCRAM users (qua ZooKeeper)
   ```
   Script tạo: broker JAAS (CHỈ section `KafkaServer` — KHÔNG section `Client`),
   `client_admin.properties` (healthcheck/CLI), `.env.kafka` (gitignored — client creds
   cho producer host / spark-submit / dashboard). Toàn bộ stack lúc chạy (cả producer
   host) đọc từ `.env.kafka` / env vars tương ứng. `run_pipeline.ps1` làm đúng thứ tự
   này tự động.

   **ZK-anonymous, verified end-to-end** (broker healthy + SCRAM login qua cả hai
   listener + produce/consume round-trip):
   - JAAS KHÔNG được chứa section `Client`: ZooKeeper chạy không SASL, và nếu có
     `Client` thì broker vẫn cố SASL (DIGEST-MD5) dù `zookeeper.sasl.client=false`
     trong broker config → AUTH_FAILED → broker chết ngay startup (đã tái hiện).
   - `ZOOKEEPER_SASL_ENABLED=false` (compose): tắt JAAS-injection của preflight
     `cub zk-ready` (`/etc/confluent/docker/ensure` → `io.confluent.admin.utils`
     ZookeeperReadyCommand). Không có nó, preflight chạy với `auth.login.config`,
     JAAS thiếu section `Client` → "No JAAS configuration section named 'Client'"
     FATAL → preflight exit non-zero → broker crash-loop (root cause P0-1 gốc).
     `cub` đọc env này, KHÔNG đọc `zookeeper.sasl.client` broker-config.
   - `-Dzookeeper.sasl.client=false` trong `KAFKA_OPTS` (compose): broker's own ZK
     client anonymous. Broker-config `zookeeper.sasl.client=false` (KAFKA_ZOOKEEPER_
     SASL_CLIENT) là KHÔNG đủ — kafka.zookeeper chỉ copy sang system property khi
     giá trị TRUE, còn ClientCnxn default `System.getProperty("zookeeper.sasl.client",
     "true")` nên vẫn cố SASL (đã tái hiện: "SASL authentication failed using login
     context 'Client'").
   - Stage 2 `kafka-configs --zookeeper` chạy với `-e KAFKA_OPTS='-Dzookeeper.sasl
     .client=false'` (trong script) vì cùng lý do trên.

---

## 6. Bổ sung ghi chú version lớn
- Kafka 4.0 đã bỏ ZooKeeper (KRaft-only) → roadmap migration riêng (P2, không nằm trong đợt này).
- Spark 3.3.0 (stack deploy thực tế; VERIFY-REPORT xác minh chống v3.4.1 — re-verify trên
  3.3.0 khi chạy lại đủ stack) có SPARK-49878 (offset sai âm thầm) chưa fix → validation job và
  failOnDataLoss mặc định `true` là giảm thiểu chính của chúng ta.