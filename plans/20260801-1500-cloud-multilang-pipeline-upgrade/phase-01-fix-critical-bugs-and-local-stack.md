# Phase 1: Fix Critical Bugs + Local Stack Boots

## Context Links
- plan.md (overview)
- Verified: `docker-compose.yml` alertmanager defined at lines 448, 534, 596 (3x) → compose fails to parse
- `git rev-parse` → "not a git repository"
- `sentiment140.csv` = 238MB at repo root; `.gitignore` already excludes it
- Producers import `from base_producer import ...` (7 files) — CWD-dependent
- `spark_processor.py` has no `main()`, schema drops `collected_at`

## Overview
- Date: 2026-08-01 | Priority: CRITICAL | Status: PLANNED
- Purpose: Make the repo a working, versioned, well-packaged baseline so every later phase has a stable foundation. Currently `docker compose config` errors, so nothing runs.

## Key Insights
- One YAML duplicate key (alertmanager x3) blocks the ENTIRE stack. Fix is delete-only, no behavior change.
- Repo is not under git yet → "remove secrets from history" is trivially satisfied by scanning BEFORE first commit (no history exists). Do NOT commit `.env`.
- `sentiment140.csv` should live under `data/` (a gitignored data dir), not repo root.
- Packaging: standardize on `src.producers.base_producer` etc. via a `pyproject.toml` so `pip install -e .` works and Docker build contexts work from repo root.
- Spark schema must include `collected_at` to match `build_record`.

## Requirements
1. `docker compose config -q` exits 0.
2. Repo initialized as git; first commit clean; gitleaks scan clean.
3. `sentiment140.csv` moved to `data/sentiment140.csv`; all references updated.
4. Producers import `from src.producers.base_producer import ...`; package installable.
5. `spark_processor.py` wrapped in `main()` and `if __name__ == "__main__"`.
6. Spark schema includes `collected_at`; Avro schema too.
7. ES index mapping created idempotently by script (not hand-rolled).
8. All existing tests pass (pytest).

## Architecture
- No architecture change. Pure hygiene + packaging. Compose stays single-file for local dev;
  duplicates removed; volumes/named services unchanged.

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.yml` — delete alertmanager blocks at lines 534-560 and 596-611; KEEP the block at 448 (most complete: has healthcheck + prometheus_alerts mount). Re-verify indentation of remaining file.
- `c:\Users\Lenovo\Desktop\bigdata\src\producers\base_producer.py` — no change needed itself (it is the module others import), but confirm it can be imported as `src.producers.base_producer`.
- `c:\Users\Lenovo\Desktop\bigdata\src\producers\simulated_producer.py` — change `DATA_FILE` default to `data/sentiment140.csv`; change import to `from src.producers.base_producer import (...)`.
- `c:\Users\Lenovo\Desktop\bigdata\src\producers\reddit_producer.py`, `youtube_producer.py`, `hackernews_producer.py`, `newsapi_producer.py`, `rss_producer.py`, `data_bot.py` — same import change.
- `c:\Users\Lenovo\Desktop\bigdata\src\processing\spark_processor.py` — wrap all module-level execution in `def main():` + `if __name__ == "__main__": main()`; add `collected_at` (StringType) to `schema`; read from env for HDFS/ES paths (already env-driven).
- `c:\Users\Lenovo\Desktop\bigdata\schemas\social_media_message.avsc` — add `collected_at` field (string).
- `c:\Users\Lenovo\Desktop\bigdata\.env.example` — update `DATA_FILE=data/sentiment140.csv`.
- `c:\Users\Lenovo\Desktop\bigdata\download_data.ps1` — target `data/sentiment140.csv`.
- `c:\Users\Lenovo\Desktop\bigdata\scripts\benchmark_runner.py` — point to `data/sentiment140.csv`.
- `c:\Users\Lenovo\Desktop\bigdata\README.md`, `QUICKSTART.md`, `docs\DEPLOYMENT.md` — update dataset path + git init instructions.

### Create
- `c:\Users\Lenovo\Desktop\bigdata\pyproject.toml` — setuptools config, packages under `src/`, entry points for producers optional. KISS: packages discovery `["src"]`.
- `c:\Users\Lenovo\Desktop\bigdata\scripts\create_es_mapping.py` — idempotent ES 8.12 index template/mapping for `reddit_sentiment_index` + `sentiment_insights_daily` (fields: comment_id keyword, author, body text, cleaned_body, sentiment_score double, sentiment_label keyword, timestamp date, collected_at date, subreddit keyword, language keyword). Uses env `ES_URL`.
- `c:\Users\Lenovo\Desktop\bigdata\data\.gitkeep` — so `data/` is tracked.

### Delete
- `c:\Users\Lenovo\Desktop\bigdata\sentiment140.csv` → moved to `data/sentiment140.csv` (gitignored).

## Implementation Steps
1. Fix docker-compose: with `docker-compose.yml` open, delete lines 534-560 (2nd alertmanager block) and 596-611 (3rd block). Keep the 448 block. Run `docker compose config -q` — must exit 0.
2. `git init`; verify `.env`, `data/sentiment140.csv`, `node_modules/`, `dist/` are ignored; add `data/` to `.gitignore`.
3. Move dataset: `mkdir data` then move `sentiment140.csv` into `data/`. Update every reference (grep `sentiment140.csv` across repo).
4. Add `pyproject.toml` (setuptools, `[tool.setuptools.packages.find] where=["src"]`). `pip install -e .`.
5. Convert all 7 producers to `from src.producers.base_producer import (...)`.
6. Wrap spark_processor in `main()`; add `collected_at` to schema; add env `COLLECTED_AT` no — just add the field.
7. Update Avro schema with `collected_at`.
8. Write `scripts/create_es_mapping.py`; add a compose one-shot service (profile `mapping`) or call it from `docker/submit/entrypoint.sh` before spark-submit.
9. Run `pytest` — fix any import breakage. `pip install -e .` should make `src.*` importable from repo root.
10. First commit: `gitleaks detect` (install if missing), then commit baseline.

## Todo list
- [ ] Delete duplicate alertmanager blocks; `docker compose config -q` passes
- [ ] `git init` + `.gitignore` audit (data/, .env, node_modules)
- [ ] Move `sentiment140.csv` → `data/`; update all references
- [ ] Add `pyproject.toml`; `pip install -e .` works
- [ ] Convert producer imports to `src.producers.*`
- [ ] Add `main()` to `spark_processor.py`; add `collected_at` to Spark + Avro schema
- [ ] `scripts/create_es_mapping.py` (idempotent)
- [ ] All pytest green
- [ ] First git commit (gitleaks-clean)

## Success Criteria
- `docker compose config -q` exit 0; `docker compose up -d` brings up core services without YAML error.
- `git log` shows a clean baseline commit; `gitleaks detect` reports 0 leaks.
- `pytest` passes (existing ~50 tests).
- Kafka messages from `simulated_producer` land in ES docs containing `collected_at`.

## Risk Assessment
- Deleting wrong YAML block could drop needed mounts: the 448 block is the most complete; keep it.
- Import conversion may break tests that monkeypatch `base_producer`: fix by importing module path once in tests.
- Moving the CSV breaks anything hard-coding root path: grep-guard.
- Spark schema change is backward-compatible (additive field).

## Security Considerations
- `.env` must NEVER be committed (already in .gitignore — verify).
- Run gitleaks before first commit; no secrets currently suspected (keys were purged per memory).
- Do not commit `data/` dataset or node_modules.

## Next Steps
- Proceed to Phase 2 (multi-language NLP service).
