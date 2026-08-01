# Cloud Deployment — Bootstrap Guide

Target: run the full sentiment pipeline on cloud for **≤ $100/month**.
Shape: **managed Kafka (Confluent Cloud Basic) + S3 cold storage + ONE small VM**
running Spark LOCAL mode + self-hosted ES + NLP + dashboard + monitoring.

> Spark stays in the streaming path (Lambda architecture preserved) but in
> **local mode on a shared VM** — the only shape satisfying both "keep Spark"
> and "<$100/mo". EMR/MSK clusters ($250+/mo) are out of budget.

## Cost model (target ≤ $100/mo)

| Item | Est. |
|---|---|
| Confluent Cloud Basic (first eCKU free + usage) | $20–80 |
| VM t3.medium (2 vCPU / 4 GB) on-demand, 100GB gp3 EBS | ~$30 |
| Self-hosted ES + Spark-local + NLP on same VM | $0 (included) |
| S3 + Glacier Instant (5–10 GB/day) | ~$5–10 |
| Grafana Cloud free tier (optional; self-hosted also fine) | $0 |
| **Total** | **~$55–120** |

Fallback if Confluent usage creeps: self-hosted KRaft Kafka on the VM (~$0).

## Prerequisites

- AWS account (or GCP/Azure — adjust VM/S3 names)
- Confluent Cloud account (free tier)

## Step 1 — Confluent Cloud

1. Sign in at https://confluent.cloud → create **Basic** cluster (or serverless).
2. Create topics: `social-media-topic`, `dead-letter-queue` (3 partitions, RF=3).
3. Create an **API key** (Cluster API Keys). Note bootstrap URL, key, secret.
4. Set a **budget alert** in Confluent console (e.g. $40) so cost can't silently spike.

## Step 2 — S3 bucket

1. Create bucket `bigdata-sentiment-<your-suffix>` (region matches VM).
2. Lifecycle rule: Standard → **Glacier Instant Retrieval** after 30 days.
3. If using IAM instance role (recommended), attach policy granting
   `s3:GetObject/PutObject/ListBucket` on that bucket to the VM's instance role.
   Otherwise set `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in `.env`.

## Step 3 — VM (t3.medium)

1. Launch EC2 **t3.medium** (2 vCPU / 4 GB), Ubuntu 22.04, 100GB gp3 EBS.
2. Security group: allow SSH (22), 80/443, and optionally 3000/9090/9200/8008
   (or keep internal-only and rely on Caddy).
3. SSH in and install Docker + compose plugin:
   ```bash
   sudo apt update && sudo apt install -y docker.io docker-compose-plugin
   sudo usermod -aG docker $USER   # re-login after
   ```
4. Clone repo, set `.env`:
   ```bash
   git clone https://github.com/nguyenluunhatminh02/bigdata.git && cd bigdata
   cp .env.example .env
   # fill CONFLUENT_BOOTSTRAP / CONFLUENT_KEY / CONFLUENT_SECRET
   # fill S3_PATH / AWS creds (or rely on instance role)
   chmod 600 .env
   ```

## Step 4 — Start cloud stack

```bash
docker compose -f docker-compose.cloud.yml up -d
docker compose -f docker-compose.cloud.yml ps   # wait for healthy
```

Services (all on VM): ES :9200, dashboard :8008, NLP :8000 (internal),
alerting :9101, Prometheus :9090, Grafana :3000, Alertmanager :9093, Caddy :80/443.

## Step 5 — S3 Spark write (hadoop-aws)

`spark_processor.py` writes cold Parquet to `HDFS_PATH` — set it to `s3a://...`.
The `hadoop-aws` jar must be added to spark-submit packages. Entrypoint
(`docker/submit/entrypoint.sh`) already passes `--packages`; add:
```
org.apache.hadoop:hadoop-aws:3.2.0,com.amazonaws:aws-java-sdk-bundle:1.11.901
```
if not already present. Credentials come from env or the instance role.

## Step 6 — ES migration (from existing local cluster)

See `deploy/cloud/es_migration.md` — snapshot/restore or reindex from Parquet.

## Step 7 — Dual-write + cutover

See `deploy/cloud/dual_write.md`. Run producers against BOTH old Kafka (dev) and
Confluent for a window, compare counts, then cut over and retire the old stack.

## Step 8 — Verify

- Dashboard: http://<vm-ip> or via Caddy domain → live VN+EN sentiment.
- Grafana: check NLP fallback rate, ES heap, Spark throughput.
- Cost: Confluent console + AWS Cost Explorer after 1 week.

## Next

- Phase 6 (security): ES xpack auth, dashboard/NLP auth, CI/CD, docs.
- See `docker-compose.cloud.yml` for the exact service definitions.
