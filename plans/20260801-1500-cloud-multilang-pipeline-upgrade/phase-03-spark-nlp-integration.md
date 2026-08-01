# Phase 3: Spark ↔ NLP Integration + Preprocessing Alignment

## Context Links
- `phase-02-multilang-nlp-service.md` (the service this phase consumes)
- `research\researcher-03-reference-repos.md` (trained-model-in-streaming pattern → ML baseline fallback)
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\spark_processor.py` (current VADER pandas UDF)
- `c:\Users\Lenovo\Desktop\bigdata\nlp\sentiment_service.py` (current preprocessing — INCONSISTENT with Spark)

## Overview
- Date: 2026-08-01 | Priority: HIGH | Status: PLANNED
- Purpose: Replace the in-process VADER UDF with a batched HTTP call to the Phase-2 NLP service; align Spark & FastAPI preprocessing so cleaning is identical; add `language` + `collected_at` to the output schema. Keep Spark in the streaming path (Lambda architecture preserved).

## Key Insights
- **mapPartitions pattern**: one pooled HTTP client per executor JVM, batch 50-500 texts per request → far cheaper than per-row HTTP.
- **Resilience**: NLP endpoint is external → MUST have timeout + circuit breaker + fallback (VADER/underthesea via `language` field), else a dead NLP service stalls every micro-batch.
- **Consistency**: Spark currently uses `[^\w\s]` (drops VN diacritics) while FastAPI uses `[^a-zA-Z\s]`; both MUST call the SAME canonical cleaner (`nlp/preprocess.py`) so scores are stable regardless of path.
- **LRU cache** in the UDF: social streams are 10-30% duplicate → big win at 10K msg/min.
- Spark driver needs the model only as a thin client — no 270M weights in executors.
- **Model-over-lexicon (from reference repos)**: trained model in the streaming path is the industry pattern (Repo 1). Fallback chain upgrade: XLM-R primary → **ML-baseline (LR+TF-IDF) for EN** → VADER last → underthesea for VN. Do NOT fall VN straight to VADER. Ref: `researcher-03-reference-repos.md`.

## Requirements
1. Spark consumes Phase-2 `/batch_predict` from `mapPartitions` with a pooled `httpx`/`requests.Session` client.
2. UDF returns: `sentiment_score`, `sentiment_label`, `language`; survives NLP outage via fallback.
3. Timeout (e.g. 2s) + circuit breaker (open after N fails, half-open retry) + logging.
4. Preprocessing: single source of truth `nlp/preprocess.py` imported by BOTH Spark and FastAPI.
5. Output schema includes `collected_at` (from Phase 1) + `language`; ES mapping updated (Phase 1 script).
6. No new heavy deps in Spark container beyond a tiny HTTP client (already `requests`? use `urllib3`/`httpx`).

## Architecture
```
kafka_df → parse/validate → clean (nlp.preprocess) → tokenize
        → mapPartitions(_score_batch)  ──HTTP batch──▶ NLP /batch_predict
             ├─ fallback VADER(EN)/underthesea(VN) on failure/timeout
        → select score,label,language
        → foreachBatch: HDFS/S3 Parquet + ES upsert + DLQ
```
- `nlp_client.py` holds the pooled client, cache, circuit breaker — shared by UDF.
- Cleaner `nlp.preprocess` already exists from Phase 2; Spark container must have `nlp/` on its path (copy into image or add to spark-submit volumes).

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\spark_processor.py`
  - Import `nlp.preprocess` for cleaning (replace inline regex chain) and `src.processing.nlp_client`.
  - Replace `vader_compound` UDF with `nlp_batch_udf` using `mapPartitions`.
  - Add `language` to schema; ensure `collected_at` present.
  - Keep `foreachBatch` write to HDFS/S3 + ES (Phase 5 switches HDFS→S3).
- `c:\Users\Lenovo\Desktop\bigdata\docker\spark\requirements.txt` — add `httpx` (or urllib3), `underthesea` (fallback), `vaderSentiment` (already there).
- `c:\Users\Lenovo\Desktop\bigdata\docker\spark\Dockerfile` — copy `src/processing/` + `nlp/` into image or set `PYSPARK_PYTHON` path; ensure `nlp.preprocess` importable from executors.
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.yml` — spark-submit service: mount `./nlp:/app/nlp:ro` + `./src/processing:/app/src/processing:ro`; env `NLP_ENDPOINT=http://sentiment-service:8000`.
- `c:\Users\Lenovo\Desktop\bigdata\docker\submit\entrypoint.sh` — pass `NLP_ENDPOINT` + `BATCH_INTERVAL` to spark-submit env.
- `c:\Users\Lenovo\Desktop\bigdata\scripts\create_es_mapping.py` — add `language` keyword field.

### Create
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\nlp_client.py` — class `NlpBatchClient`: `httpx.Client(timeout=2)`, `predict(texts, lang)` → list of (score,label); LRU cache; circuit breaker (failures>3 → open 30s → half-open); fallback selection by language: EN → ML-baseline (LR+TF-IDF from Phase 2) → VADER; VN → underthesea.
- `c:\Users\Lenovo\Desktop\bigdata\tests\test_nlp_client.py` — unit tests: happy path, timeout, fallback, cache hit.

### Delete
- None (inline regex in spark_processor replaced, not deleted separately).

## Implementation Steps
1. Create `nlp_client.py`; ensure fallback imports `vaderSentiment` (EN) and `underthesea` (VN) do NOT crash if missing (try/except).
2. Refactor `spark_processor.py`:
   - `from src.processing.nlp_client import NlpBatchClient`
   - `from nlp.preprocess import clean_text` (or replicate via `mapPartitions` calling `clean` then grouping)
   - Write `_score_batch(rows)` iterator: collect ≥1 text, if ≥batch_size or first-row flush → call client.
   - Attach `language` by returning it from client response; fallback path uses `language` to pick VADER vs underthesea.
3. Add `NLP_ENDPOINT` env (default `http://sentiment-service:8000`), `NLP_BATCH_SIZE=100`, `NLP_TIMEOUT_MS=2000`.
4. Update ES mapping script to include `language`.
5. Update Dockerfile + compose mounts + entrypoint so the service is reachable as `sentiment-service:8000`.
6. Update `tests/test_spark_processor.py` — mock `NlpBatchClient`; keep existing VADER tests via fallback path.
7. Integration smoke: run stack, produce VN + EN messages, confirm ES docs carry `language` and non-trivial scores for VN.
8. Run pytest.

## Todo list
- [ ] `nlp_client.py` (pooled client + LRU + circuit breaker + fallback)
- [ ] spark_processor uses `nlp.preprocess` cleaner (consistency)
- [ ] Replace VADER UDF with mapPartitions batch UDF
- [ ] Schema: `language`, `collected_at` present
- [ ] Dockerfile + compose + entrypoint wired (NLP_ENDPOINT)
- [ ] ES mapping has `language`
- [ ] `test_nlp_client.py` + spark tests updated
- [ ] VN+EN smoke test via stack; pytest green

## Success Criteria
- Vietnamese text produces meaningful labels end-to-end (matches Phase-2 single-service result on same input).
- Simulated NLP outage (stop sentiment-service) → Spark still completes batches using fallback within timeout; no job death; alerts/logs show fallback count.
- Spark cleaning output == FastAPI cleaning output on a 100-sample mixed corpus (consistency test).
- Throughput 1-10K msg/min holds with micro-batch 5s; backpressure visible.

## Risk Assessment
- NLP down → stall: mitigated by timeout + breaker + fallback; DLQ not needed for NLP errors (downgrade, not drop).
- Executor JVM client pooling: one client per executor via `mapPartitions` closure (no per-row init).
- ONNX model cold start in service (Phase 2) — warm once at boot.
- Checkpoint incompatibility when schema changes (added `language`) → **start fresh checkpoint** (delete checkpoint dir or new name) once during rollout.

## Security Considerations
- NLP endpoint is internal network only (no public exposure; Phase 6 adds auth anyway).
- No secrets in spark env beyond endpoint URL.
- Truncate `body` in logs (social content) — log text length, not content.

## Next Steps
- Phase 4: consolidate alerting + observability.
