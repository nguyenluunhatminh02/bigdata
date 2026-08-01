# Dual-Write Migration Plan — Local Kafka → Confluent Cloud

Goal: switch producers from self-hosted Kafka to Confluent Cloud with **no
data loss**. Producers are already written against the Kafka protocol; the only
change is bootstrap + SASL/SSL.

## How producers authenticate (Phase 5 change)

`src/producers/base_producer.py` now reads these env vars and passes them to
`KafkaProducer`:

```bash
KAFKA_SECURITY_PROTOCOL=SASL_SSL
KAFKA_SASL_MECHANISM=PLAIN
KAFKA_SASL_USERNAME=<confluent-key>
KAFKA_SASL_PASSWORD=<confluent-secret>
```

## Step 1 — Prepare Confluent

1. Create topics `social-media-topic`, `dead-letter-queue` (3 partitions).
2. Create API key with `ACL` allowing produce/consume on those topics.

## Step 2 — Run producers against BOTH brokers (dual-write)

For a verification window (e.g. 1–7 days), run a **second instance** of each
producer pointed at Confluent:

```bash
# Instance 1 — existing, self-hosted Kafka (unchanged)
KAFKA_SERVERS=localhost:9092 python src/producers/simulated_producer.py

# Instance 2 — Confluent Cloud
KAFKA_SERVERS=pkc-xxxxx.region.confluent.cloud:9092 \
KAFKA_SECURITY_PROTOCOL=SASL_SSL KAFKA_SASL_MECHANISM=PLAIN \
KAFKA_SASL_USERNAME=<key> KAFKA_SASL_PASSWORD=<secret> \
  python src/producers/simulated_producer.py
```

## Step 3 — Verify parity

Compare counts between the two brokers for the same time window:

```bash
# Old Kafka
kafka-console-consumer --bootstrap-server localhost:9092 \
  --topic social-media-topic --from-beginning --timeout-ms 10000 | wc -l

# Confluent
kafka-console-consumer --bootstrap-server <confluent-bootstrap> \
  --consumer-property security.protocol=SASL_SSL \
  --consumer-property sasl.mechanism=PLAIN \
  --consumer-property sasl.username=<key> \
  --consumer-property sasl.password=<secret> \
  --topic social-media-topic --from-beginning --timeout-ms 10000 | wc -l
```

Counts should match within the gap of stream timing (at-least-once acceptable
for a sentiment dashboard).

## Step 4 — Cut over

1. Stop the self-hosted-Kafka producer instances.
2. Update `.env`: `KAFKA_SERVERS`, `KAFKA_SECURITY_PROTOCOL`,
   `KAFKA_SASL_*` → Confluent.
3. Restart producers → they now write only to Confluent.
4. Point Spark-submit (`docker-compose.cloud.yml`) at Confluent bootstrap +
   SASL config so the consumer reads from the same topics.

## Step 5 — Retire old stack

- `docker compose down` for zookeeper/kafka/schema-registry (local compose
  retained for dev only).
- Keep HDFS volumes or archive; cold data already in Parquet (now → S3).

## Rollback

To revert: point `KAFKA_SERVERS` back to `localhost:9092`, clear SASL env.
No code change needed — the producer is protocol-compatible.

## Notes

- Confluent Cloud Basic caps partitions (~1,500) — fine at our scale.
- Schema Registry is optional on Basic; producers default to JSON.
- Set a Confluent budget alert before going live.
