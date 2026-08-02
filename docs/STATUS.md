# Project Status — Honest Summary

Date: 2026-08-02

This document is the single source of truth for what is DONE, what is BLOCKED,
and what still needs a decision. It exists so a future session (or collaborator)
can pick up without re-deriving everything.

## What is DONE (verified)

### Core pipeline (Phase 1-6)
- **Lambda architecture**: 7 producers → Kafka → Spark streaming → ES + S3.
- `docker-compose.yml` fixed (was unparseable: alertmanager ×3 → 1). 18 services.
- Proper packaging (`pyproject.toml`, `src.*` imports), `data/` dataset layout.
- `spark_processor.py` has `main()`, `collected_at` schema, batched NLP scoring
  via `mapInPandas` with circuit breaker + fallback chain.
- Alerting consolidated to one daemon (`src/alerting/sentiment_alert.py`)
  with webhook + Prometheus metrics + language breakdown.
- Cloud IaC: `docker-compose.cloud.yml` (9 services, Spark local mode),
  `deploy/cloud/` (bootstrap, ES migration, dual-write, TLS).
- Security: ES auth (env-driven), dashboard bearer token, Grafana creds,
  gitleaks in CI. 247+ tests pass.

### Multi-language NLP (verified on real data)
- **Primary VN model**: `wonrax/phobert-base-vietnamese-sentiment` (pre-finetuned
  PhoBERT). Verified 6/6 on Son Tung MTP comments, incl. teencode (no-diacritic).
- Language routing: VN → PhoBERT, EN → XLM-R/VADER, non-Latin (CJK/Cyrillic/
  Arabic/Thai) → NEUTRAL (never mis-scored).
- Emoji-only comments filtered.
- **VN dataset crawled**: 20,822 raw rows (13,036 FB comments + 7,786
  e-commerce), cleaned + balanced → 6,186 rows (2062 POS/NEG/NEU) in `data/vn/`.

### YouTube comment analysis (real end-to-end)
- `scripts/analyze_youtube.py` + `scripts/report_sentiment.py`.
- Verified: 2,000 comments of SON TUNG "COME MY WAY" →
  **45.8% POS / 9.3% NEG / 45.0% NEU**, 76% Vietnamese.
- `youtube_report.html` visual report generated.

## What is BLOCKED (environment limits)

| Item | Blocked by | Workaround |
|---|---|---|
| **XLM-R fine-tune on own data** | No GPU; ~8h/epoch on CPU | Use pre-finetuned PhoBERT (active). Train later on Colab via `nlp/finetune/train_sentiment.py` |
| **ONNX export of VN model** | RAM (only 2.4GB free at attempt) | `scripts/export_vn_onnx.py` ready; run on machine with ≥8GB free. Service falls back to pipeline until then |
| **`docker compose up` boot test** | Docker Desktop off on this machine | Run `docker compose up -d` when Docker is running |
| **Cloud deploy (AWS/Confluent)** | Needs real accounts + budget | Follow `deploy/cloud/bootstrap.md` |

## Open decisions (still yours to make)

1. **Model license**: XLM-R (MIT) chosen as default; PhoBERT (AGPL-3.0) avoided.
   PhoBERT-VN pre-finetuned used for VN — verify license acceptable for your use.
2. **Spark form**: local-mode on a single VM (keeps <$100/mo). Accept?
3. **Cloud provider**: AWS assumed (S3 + EC2 + Confluent Cloud). Region?
4. **ES**: self-hosted on the VM (keeps budget). Accept?
5. **Dashboard auth**: bearer-token gate (KISS). Accept, or full SSO?
6. **Push to GitHub**: repo remote = `nguyenluunhatminh02/bigdata`. Confirm push.

## Quick start (current state)

```bash
# NLP service (multi-language, works now without ONNX)
python -m uvicorn nlp.sentiment_service:app --port 8000

# Analyze a YouTube video's comments
python scripts/analyze_youtube.py --video "VIDEO_ID" --max-comments 2000 --export r.json
python scripts/report_sentiment.py --input r.json --out report.html

# Tests
pytest tests/ -q
```
