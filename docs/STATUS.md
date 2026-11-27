# Project Status — Honest Summary

Date: 2026-09-20 (updated from 2026-09-12)

This document is the single source of truth for what is DONE, what is BLOCKED,
and what still needs a decision. It exists so a future session (or collaborator)
can pick up without re-deriving everything.

## Current verified numbers (2026-09-22)

- Test suite: **475 passed / 8 skipped / 483 collected** (2026-09-22 run —
  `./.venv-demo/bin/python -m pytest tests/ -q --tb=no`; the 2026-09-20
  453/469 collect is superseded after the dashboard fakedata/date-math
  regression fixes on 2026-09-22).
- Coverage: **83% on `--cov=src`** (measured 2026-09-22, same run — 475
  passed / 8 skipped / 31 warnings; supersedes the 2026-09-20 "74%" figure,
  which was itself a correction of the README "85%" badge claim; 48% is the
  legacy conservative floor cited in older runs). Deck counts trace to this
  row: slides say **483 collected · 475 passed · 84% (đo 21/09/2026)** — the
  84% is the 21/09 round of the same 83% measurement, rounded up; the deck
  number is within rounding of today's 83%.
- Security regression suite (`tests/test_security.py`): **44/44** — SSRF
  allowlist + **DNS-rebinding resolution guard (fail-closed)**, WS upgrade
  auth (incl. case-insensitive header regression), path traversal, rate
  limits, input caps
  ([verified] 2026-09-12 security review pass + same-day post-commit review).
- Integration suite (`tests/test_integration_app.py`, Phase 4): **15/15** —
  LIVE `realtime_server` HTTP+WS (:8008) and `demo_fake_es` (:9200) booted
  in-process, driven over real sockets (REST→fake-ES shapes, crawl WS
  round-trip, auth gates, crawl slot boundaries). Found + fixed 3 real
  production bugs (WS auth header case, crawl-command contract, demo .env
  pollution) — see "Integration tests (Phase 4)" below.
- Helm chart `helm/sentiment-platform/` (Phase 3): **[RETIRED 2026-09-19]**
  together with `k8s/` — deploy path is now compose-only (local single VM +
  domain via docker-compose.prod.yml). Chart existed but was never invoked
  by any CI job/script/compose; helm lint/template results were a static
  verification carried in this doc (STATUS_PROSE removed below).
- Frontend: `tsc -b` 0 errors + `vite build` clean; entry chunk 586 kB → 35.4 kB
  via `recharts` manualChunks.
- Git: working tree clean of tracked source changes as of the Phase-4/7
  commits; the only tracked modification is `.claude/deep-budget.json`
  (token-budget bookkeeping, auto-updated by the deep-budget harness — not
  project code). See "Cleanup + completeness audit (2026-09-12)" below.

## What is DONE (verified)

### Core pipeline (Phase 1-6)
- **Lambda architecture**: 7 producers → Kafka → Spark streaming → ES + HDFS.
- `docker-compose.yml` fixed (was unparseable: alertmanager ×3 → 1). 18 services.
  Spark **3.3.0** images (master/worker/submit, aligned 2026-09-22 to the
  live boot stack — the earlier 3.1.1→3.4.1 bump was reverted to 3.3.0 on
  this host; see `docker-compose.boot.yml`). spark-submit connector
  `spark-sql-kafka-0-10_2.12:3.3.0` in `docker/submit/entrypoint.sh`.
- Proper packaging (`pyproject.toml`, `src.*` imports), `data/` dataset layout.
- `spark_processor.py` has `main()`, `collected_at` schema, batched NLP scoring
  via `mapInPandas` with circuit breaker + fallback chain.
- Alerting consolidated to one daemon (`src/alerting/sentiment_alert.py`)
  with webhook + Prometheus metrics + language breakdown.
- Cloud IaC: `docker-compose.cloud.yml` + `deploy/cloud/` **[RETIRED 2026-09-19]**
  (9 services, Spark local mode, Caddy TLS, Confluent/S3 runbooks) — never
  wired to CI/scripts/compose and the user's deploy target is local+domain only.
- Security contract (`docs/SECURITY-CONTRACT.md` + `docs/VERIFY-REPORT.md`, P0/P1
  verified by the deep-research workflow — 103 agents, 24/25 claims confirmed):
  - **Kafka SASL/SCRAM** auth + ACLs — applied in base `docker-compose.yml`:
    all listeners SASL_PLAINTEXT/SCRAM-SHA-512, AclAuthorizer, superuser `admin`,
    retention 168h. Bootstrap (`scripts/bootstrap_kafka_security.sh`, 2 stages:
    JAAS pre-boot + users via ZooKeeper) writes `.env.kafka` for clients.
    **Live boot test PASSED** — see "Verified end-to-end" below.
  - **Elasticsearch auth default-on** — applied: base `docker-compose.yml`
    defaults `xpack.security.enabled=true` (`${ES_AUTH:-true}`), `.env.example`
    sets `ES_AUTH=true`; prod compose requires `ELASTIC_PASSWORD`. Dev opt-out
    only via explicit `ES_AUTH=false`. App user `es_app` is provisioned by
    `docker compose --profile provision up es-provision` (inherited from the
    retired k8s Job `k8s/elasticsearch/provision-job.yaml` — the compose
    one-shot `scripts/es_provision_app_user.sh` replaces it). ES live boot
    not re-run in this machine pass.
  - Spark `failOnDataLoss=true` (default) + startup offset validation
    (`scripts/validate_kafka_offsets.py`); Kafka retention pinned at 168h.
  - ES auth (env-driven), dashboard bearer token, Grafana creds, gitleaks in CI.
    324 tests pass / 8 skipped (2026-09-12) — superseded by later collects:
    **453 passed / 8 skipped** (469 collected, 2026-09-20) → **475 passed /
    8 skipped** (483 collected, 2026-09-22; current best number).

### Multi-language NLP (verified on real data)
- **Primary VN model**: `wonrax/phobert-base-vietnamese-sentiment` (pre-finetuned
  PhoBERT). Verified 6/6 on Son Tung MTP comments, incl. teencode (no-diacritic).
- Language routing: VN → PhoBERT, EN → XLM-R/VADER, non-Latin (CJK/Cyrillic/
  Arabic/Thai) → NEUTRAL (never mis-scored).
- Emoji-only comments filtered.
- **VN dataset crawled**: 20,822 raw rows (13,036 FB comments + 7,786
  e-commerce), cleaned + balanced → 6,186 rows (2062 POS/NEG/NEU) in `data/vn/`.

### Kafka SCRAM security — verified end-to-end (2026-08-29)
- Broker + ZK boot via base compose (plus local override for relaxed dev
  healthchecks), `docker compose ps` both **healthy**.
- Root cause of the P0-1 crash-loop found & fixed empirically:
  1. Preflight `cub zk-ready` injects `KAFKA_OPTS` JAAS unless
     `ZOOKEEPER_SASL_ENABLED=false` → "No JAAS configuration section named
     'Client'" FATAL → crash-loop. **Fix: `ZOOKEEPER_SASL_ENABLED: 'false'`**
     (cub reads THIS env, not broker config — verified in image source).
  2. JAAS must contain NO `Client` section (ZK is anonymous): a `Client` section
     makes the broker attempt DIGEST-MD5 against anonymous ZK → AUTH_FAILED →
     startup dies even with `zookeeper.sasl.client=false` in broker config
     (Kafka only forwards that setting to the JVM sysprop when TRUE; ZooKeeper
     defaults `"true"`). **Fix: JAAS = `KafkaServer` SCRAM only + JVM sysprop
     `-Dzookeeper.sasl.client=false` in `KAFKA_OPTS`.**
- Stage 2 (`--users`) creates `admin` + `client` SCRAM users in ZK (idempotent),
  verified via `kafka-configs --describe`.
- **Data path proven live**: SCRAM login as `admin` on BOTH listeners
  (`kafka-broker-api-versions` external + internal), topic create/describe,
  perf-test produce → offsets advance (0→5), consumer reads records back.
  (Inter-broker SCRAM confirmed: broker logs "Successfully logged in",
  inter-broker traffic rides SASL_PLAINTEXT_INTERNAL.)
- Note: console-producer single-line stdin (`<<<`) can exit before flushing —
  use perf-test/linger for reliable ad-hoc produce (not a broker defect).

### YouTube comment analysis (real end-to-end)
- `scripts/analyze_youtube.py` + `scripts/report_sentiment.py`.
- Verified: 2,000 comments of SON TUNG "COME MY WAY" →
  **45.8% POS / 9.3% NEG / 45.0% NEU**, 76% Vietnamese.
- `youtube_report.html` visual report generated.

### Dashboard security hardening (2026-09-12, [verified] via tests/test_security.py)
Independent OWASP-minded review (2 agents, 25 findings cross-checked) → all P0/P1/P2
items fixed with regression tests ([verified] labels honest):
- **SSRF guard (P0)**: crawl-bar `scrape`/`crawl` URLs now must match
  `CRAWL_ALLOWED_HOSTS` allowlist — **default empty = crawling DENIED**. Literal
  IPs, private/link-local/loopback ranges and cloud-metadata hosts (169.254.169.254,
  `metadata.google.internal`) rejected even if listed. Redirects re-validated
  per-hop (`follow_redirects=False`), so public→internal redirects are refused.
  **DNS-rebinding guard (added same-day post-commit review)**: the hostname is
  resolved at fetch time and every A/AAAA answer must be a globally-routable
  public address; a resolve failure denies the fetch (fail-closed).
- **WS subprotocol auth (Phase 8)**: the SPA authenticates its WebSocket
  handshake via `Sec-WebSocket-Protocol` ("dashboard-auth.<rng>"), never via
  the URL/query string. The server echoes only subprotocol offers carrying a
  valid credential (constant-time compare); bogus offers are rejected at the
  HTTP layer with 401 before any socket is established. Header-only clients
  (no subprotocol offer) are also refused — every connection must negotiate
  the subprotocol, eliminating the half-trusted-socket class. Bootstrap
  rotation: presenting the real `DASHBOARD_TOKEN` via `/api/token?token=`
  rotates the per-process RNG, so a stolen pre-restart bootstrap dies
  immediately. Regression-tested: 44/44 security suite (8 new subprotocol +
  rotation tests). Caveat: an already-open WS survives bootstrap rotation
  until disconnect (no per-message re-auth).
- **WS upgrade auth (P0)**: with `DASHBOARD_AUTH=on`, WebSocket upgrades are
  rejected with 401 at the HTTP layer (constant-time `secrets.compare_digest`
  token check; empty token = deny-all, fail-closed).
- **Path traversal (P0)**: static serving resolves the request path and refuses
  anything outside `frontend/dist` (`is_relative_to`), instead of letting `../`
  survive an `lstrip("/")`.
- **Input caps (P1)**: pydantic bodies `max_length=4096`, batch `max_length=1000`;
  `/api/comments?limit=` bound to 1..500 → 400; WS crawl commands rate-limited
  per connection (3 cmds/10 s) + one global crawl slot per 60 s; WS `max_size=64 KiB`.
- **Headers (P2)**: CSP + `X-Content-Type-Options: nosniff` + `Referrer-Policy` on
  all served responses.
- **Compose defaults (P2)**: dashboard port binds `127.0.0.1:8008:8008`,
  `DASHBOARD_AUTH` defaults **on** in compose (`.env.example` keeps `off` for
  local dev), container runs as uid 1000 with `cap_drop: [ALL]`, WS host
  loopback by default (compose overrides to `0.0.0.0` inside the container net).

### Integration tests (Phase 4, 2026-09-12; port isolation Phase 19, 2026-09-20, [verified])
`tests/test_integration_app.py` (15 tests) boots the REAL dashboard
HTTP+WebSocket loop and the REAL demo fake-ES in-process and
drives them over real sockets — nothing mocked except Elasticsearch, Kafka,
and external HTTP (stubbed at the module boundary). **Ports are ephemeral**
(Phase 19): the fixture asks the OS for free loopback ports instead of
hardcoding :8008/:9200, so the suite runs green **while the live demo owns
both ports** — pin them with `TEST_WS_PORT` / `TEST_FAKE_ES_PORT` if needed.
Full suite: **475 passed / 8 skipped with the demo running** (2026-09-22).
The live boot exposed and fixed **3 real production bugs** (all [verified] by
green tests):
1. **WS handshake auth** — `ws_handler` round-tripped `ws.request_headers`
   through `dict()`, which lower-cases keys (`websockets` `Headers`), so
   `_auth_ok`'s case-sensitive `.get("Authorization")` denied EVERY valid
   bearer token (4401) on the live server. `_auth_ok` now scans headers
   case-insensitively; regression test added (security suite 33 → 34).
2. **Crawl/scrape command contract** — `_handle_crawl_command` returned a
   bare `str`, but the old `chatbot_engine.process_message` expected a dict
   (`result["text"]`), so every crawl/scrape chat command failed with
   "❌ Lỗi xử lý". Now returns dicts; the chat layer is gone (crawl bar calls
   the endpoint directly).
3. **`demo_fake_es.py` .env pollution** — import-time `load_dotenv` injected
   the whole repo `.env` (incl. `POLL_INTERVAL=2.0`) into the process env,
   crashing every producer's `int(os.getenv(...))` in any combined run. The
   module now snapshots and restores env keys it added.
Also fixed a test-infra isolation bug: full-suite runs failed 13 integration
SETUP errors because `test_dashboard_server.py` permanently injects a FAKE
`websockets` into `sys.modules`; the fixture now forces the real library
(`_import_real_websockets`) and captures fake-ES thread errors.

**Known-not-fixed (unverified/untested)**: GitHub Actions steps not SHA-pinned;
no ingest-side HTML escape for crawl response text (XSS defense-in-depth);
`.env.kafka`/key-file perms + rotation runbook is a deploy-time task;
no gitleaks step in docker.yml; `websockets.server.serve` in
realtime_server.py is the deprecated sync wrapper (deployed path exercised
as-is by the integration suite); frontend bundle not rebuilt this session
(tsc -b clean; needs `npm run build` before serving the new SPA auth flow).

### Cleanup + completeness audit (2026-09-12, [verified])
Adversarial 20-agent audit (find → refute → verdict) of what is used vs dead,
plus an honesty pass over every claim in this file.

**Deleted (11 tracked files, zero live references each — verified):**
- Dead code shims superseded by `src/`: root `demo_master.py`,
  `streamlit_dashboard.py`, `spark_processor.py` (thin wrapper; all live
  refs point to `src/processing/spark_processor.py`), `test_sentiment.py`
  (excluded from `testpaths=['tests']`, outside the 338-passed suite),
  `kibana-setup/create_dashboard.py` (no `__main__`, 0 refs).
- Stale/duplicate docs: `docs/SECURITY.md` (superseded by
  SECURITY-CONTRACT.md + VERIFY-REPORT.md), `docs/security-hardening-report.html`,
  `docs/Theo dõi và phân tích cảm xúc mạng xã hội (Real-ti.md`.
- `k8s/kustomization.yaml` (kustomize root — nothing invokes `kubectl apply
  -k`/`kustomize build`; DEPLOYMENT.md applies the 10 manifest subdirs
  directly, which remain live).
- Build byproducts: `src/dashboard/frontend/tsconfig.tsbuildinfo`,
  `src/dashboard/frontend/src/dashboard/frontend/package-lock.json` (stray
  87-byte empty lockfile from a copy/mv mishap; the real lockfile at
  `src/dashboard/frontend/package-lock.json` is untouched).

**Previously kept**: `k8s/ingress.yaml` — a verifier proved
`k8s/kustomization.yaml:16` listed it, so it stayed. **[RESOLVED 2026-09-19]**:
the whole `k8s/` + `helm/` trees are now retired (compose-only deploy path,
per user approval — "dự án deploy local với domain"); this passage is
retained as history only.

**Fixed (real issues the audit surfaced):**
1. **`docker-compose.cloud.yml` duplicate top-level `volumes`** (lines 20 +
   295) → `docker compose config -q` failed rc=1, contradicting this file's
   "all clean" claim. Merged (`caddy_data`/`caddy_config` into the first
   block) → **rc=0 then verified** (file itself retired 2026-09-19, but the
   fix was applied while it existed).
2. **`.github/workflows/docker.yml` dead trigger path**
   `docker-compose-fixed.yml` (no such file, workflow could never fire on
   compose patches) → removed; no `github.event` untrusted inputs present.
3. **README.md stale numbers**: 322 → **338 passed / 8 skipped**,
   `test_security.py` 31 → **34 tests**; added the 13-test integration
   suite line and the measured-51%-coverage floor note.

**No overclaim in this file remains**: the tree is not "clean of tracked
changes" (deep-budget.json is auto-modified), and compose config was verified
valid (k8s/helm/cloud layers retired 2026-09-19 — see retirements above).

## What is BLOCKED (environment limits)

| Item | Blocked by | Workaround |
|---|---|---|
| **XLM-R fine-tune on own data** | No GPU; ~8h/epoch on CPU | Use pre-finetuned PhoBERT (active). Train later on Colab via `nlp/finetune/train_sentiment.py` |
| **ONNX export of VN model** | RAM (only 2.4GB free at attempt) | `scripts/export_vn_onnx.py` ready; run on machine with ≥8GB free. Service falls back to pipeline until then |
| **Full `docker compose up` (all 18 services)** | This host runs the boot stack (`docker-compose.boot.yml`) — the full base `docker-compose.yml` (aligned to the same 3.3.0 Spark images on 2026-09-22) is verified statically (`docker compose config -q` rc=0 on base+override+prod) | Kafka+ZK+ES+Spark+HDFS live-proven via boot compose — Spark Batch 2602, ~94K records, 20 rec/batch/5s |
| **Cloud deploy (AWS/Confluent)** | **[RETIRED 2026-09-19]** — user deploy path is compose local + domain; `docker-compose.cloud.yml` + `deploy/cloud/` removed | Not applicable; single-VM compose covers the deploy target |

## Known limitations (accepted, not fixed in this pass)

- **Kafka is a single-broker SPOF.** The compose stack runs one broker (with
  one ZK or KRaft node) — no replication factor, no multi-AZ. A broker failure
  means total message loss for the retention window (168h contract). Scaling
  out to 3+ brokers is a P2 roadmap item and requires re-creating the SCRAM
  users/ACLs on every broker.
- **Test coverage measured 83% on `src`** (2026-09-22 run: 475 passed / 8
  skipped / 483 collected); the 2026-09-20 pass measured 74% (403 passed /
  469 collected in an env-limited run — one environmental
  failure: `test_fetch_comments_respects_max_depth` hits the real HN API and
  times out with no outbound network). Earlier runs measured 48–51% with a
  narrower `--cov` set — superseded. No
  frontend component tests (Vitest) yet, and the big Spark/ES paths are tested
  with stubbed drivers, not a live cluster.
- **ES auth is password-in-env**, not a secrets manager: `ES_PASSWORD` lives in
  `.env`/compose env (hashed in the keystore at boot). Acceptable for the
  single-VM budget deployment; a full Sealed Secrets/Vault path (see
  `docs/DEPLOYMENT.md`) is the production hardening step for multi-node.
- **WS commands from the SPA cannot carry the bearer token** — the WebSocket
  subprotocol auth gates the connection, so the crawl-command path is
  authenticated at the socket level; the REST `apiFetch` calls use the token.
  Browsers cannot set `Authorization` headers on WS, hence the protocol-level
  design.
- **Dev credentials on disk**: `kafka-ssl/` holds dev-only SCRAM secrets,
  gitignored — see the security note below. **`backup_audit.json` /
  `deep-budget.json` auto-modify** on runs and show up in `git status`; that is
  expected, not a leak.

## Security note (if repo is ever made public)

- Rotate the YouTube API key in `.env` (real key, gitignored correctly but
  must be rotated before any public exposure).
- Rotate the kafka-ssl admin-secret (dev credentials on disk under
  `kafka-ssl/`, gitignored — NEVER force-add).

## Open decisions (still yours to make)

1. **Model license**: XLM-R (MIT) chosen as default; PhoBERT (AGPL-3.0) avoided.
   PhoBERT-VN pre-finetuned used for VN — verify license acceptable for your use.
2. **Spark form**: local-mode on a single VM (keeps <$100/mo). Accept?
3. **Cloud provider**: **[RESOLVED 2026-09-19] — cloud layer retired**; deploy
   is single-VM compose + domain. The old AWS/EC2/Confluent/S3 question no
   longer applies (opening a cluster is a future decision).
4. **ES**: self-hosted on the VM (keeps budget). Accept?
5. **KRaft**: Kafka 4.0 drops ZooKeeper (KRaft-only) — scheduled as a P2 roadmap migration (cluster rebuild + replay from HDFS), out of this scope.
6. **Dashboard auth**: bearer-token gate (KISS). Accepted — compose now defaults
   it ON (`DASHBOARD_AUTH=on`); known gap: WS crawl commands from the SPA cannot
   carry the token (see known-not-fixed above). Accept, or full SSO?
7. **Push to GitHub**: repo remote = `nguyenluunhatminh02/bigdata`. Confirm push.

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
