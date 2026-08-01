# Phase 4: Consolidate Alerting + Observability

## Context Links
- `c:\Users\Lenovo\Desktop\bigdata\alerting\alert_service.py` (daemon: argparse + webhook, deployed via Dockerfile.alerting)
- `c:\Users\Lenovo\Desktop\bigdata\src\alerting\sentiment_alert.py` (env-driven daemon, duplicated logic)
- `c:\Users\Lenovo\Desktop\bigdata\monitoring\prometheus.yml`, `prometheus_alerts.yml`, `alertmanager.yml`, `grafana-dashboard.json`

## Overview
- Date: 2026-08-01 | Priority: MEDIUM | Status: PLANNED
- Purpose: Two alerting implementations exist (`alerting/alert_service.py` + `src/alerting/sentiment_alert.py`). Consolidate to ONE env-driven daemon; add NLP-service health, fallback-rate, and pipeline-lag alerts; add multi-language observability to Grafana.

## Key Insights
- DRY: keep `src/alerting/sentiment_alert.py` (already env-driven, matches dashboard config style) and **delete** `alerting/alert_service.py`; port its webhook feature into the survivor so no capability is lost.
- Alerting should monitor the NEW failure modes (NLP fallback rate, service latency) in addition to ES negative-sentiment spikes.
- Prometheus already scrapes the NLP service (`/metrics`) → add `nlp_*` alert rules; Spark exposes metrics via `spark.ui.prometheus.enabled=true` on driver:4040 (optional, nice-to-have).
- Grafana dashboard: add VN vs EN sentiment split (source of `language` field from Phase 3).

## Requirements
1. One alerting daemon: `src/alerting/sentiment_alert.py` — env-config, ES negative-threshold + webhook + Prometheus metrics.
2. Delete `alerting/alert_service.py` + `docker/Dockerfile.alerting` re-pointed (or delete image build).
3. Alert rules: NLP service down (probe), fallback rate > 5%, ES write latency, Kafka consumer lag (via `kafka-lag-exporter` or EL export).
4. Grafana: multi-language (VN/EN) sentiment panel + model latency + fallback gauge.
5. All alert routes go through Alertmanager → webhook/Slack (keep single alertmanager service — Phase 1 dedupe).

## Architecture
```
sentiment_alert.py (ONE daemon) ──reads──▶ ES (negative spike %, window)
        ├─ Prometheus metrics (/metrics on port 9101)
        ├─ webhook on threshold breach
        └─ runs on cron/loop (env ALERT_INTERVAL)
Prometheus ──scrapes──▶ sentiment-service, alerting-daemon, ES exporter, spark driver(4040, optional)
        └─▶ Alertmanager ──▶ webhook/slack
```

## Related Code Files
### Modify
- `c:\Users\Lenovo\Desktop\bigdata\src\alerting\sentiment_alert.py` — add: webhook dispatch (port from `alert_service.py`), Prometheus `Counter`/`Gauge` metrics, `--once` mode, `language`-aware negative aggregation (VN vs EN breakdown).
- `c:\Users\Lenovo\Desktop\bigdata\monitoring\prometheus.yml` — add scrape targets: `alerting-service:9101` (metrics), sentiment-service (already), elasticsearch-exporter (already).
- `c:\Users\Lenovo\Desktop\bigdata\monitoring\prometheus_alerts.yml` — add rules: `NlpServiceDown`, `NlpFallbackRateHigh`, `EsWriteLatencyHigh`, `SentimentNegativeSpike` (threshold).
- `c:\Users\Lenovo\Desktop\bigdata\monitoring\grafana-dashboard.json` — add panels: VN vs EN sentiment over time, NLP batch latency p95, fallback counter, negative-spike alert panel.
- `c:\Users\Lenovo\Desktop\bigdata\docker-compose.yml` — `alerting-service` image: point to `src/alerting/sentiment_alert.py`; expose 9101; env from `.env` (ALERT_WINDOW, NEG_THRESHOLD_PCT, WEBHOOK_URL).

### Create
- `c:\Users\Lenovo\Desktop\bigdata\docker\Dockerfile.alerting` — replace build to COPY `src/alerting/sentiment_alert.py` + prometheus_client dep (or reuse).
- `c:\Users\Lenovo\Desktop\bigdata\tests\test_alerting.py` — extend: webhook fired on threshold, metrics increment, VN/EN aggregation.

### Delete
- `c:\Users\Lenovo\Desktop\bigdata\alerting\alert_service.py`
- `c:\Users\Lenovo\Desktop\bigdata\alerting\__init__.py` (if it becomes unused)
- `c:\Users\Lenovo\Desktop\bigdata\docker\alerting-requirements.txt` (fold into requirements.txt)

## Implementation Steps
1. Port webhook + `--once` + metrics from `alert_service.py` into `src/alerting/sentiment_alert.py`; keep env-driven defaults (ES_URL, INDEX, WINDOW, INTERVAL, NEG_THRESHOLD_PCT, WEBHOOK_URL).
2. Update `docker-compose.yml` alerting-service to run the survivor module; add port 9101.
3. Update `monitoring/prometheus.yml` scrape config; add alert rules to `prometheus_alerts.yml`; verify Alertmanager route (webhook receiver).
4. Update Grafana dashboard JSON with VN/EN + model panels.
5. Delete legacy `alerting/` files + Dockerfile.alerting old build; update tests.
6. Restart stack; verify metrics appear in Prometheus and Grafana panels populate.
7. Run pytest (test_alerting).

## Todo list
- [ ] Sentinel: merge webhook + `--once` + metrics into `sentiment_alert.py`
- [ ] Update compose alerting-service (module + port 9101)
- [ ] Prometheus scrape + new alert rules
- [ ] Grafana VN/EN + latency + fallback panels
- [ ] Delete `alerting/alert_service.py` + old Dockerfile deps
- [ ] tests/test_alerting.py extended; pytest green
- [ ] Smoke: kill NLP service → alert fires; negative spike → webhook

## Success Criteria
- Exactly one alerting daemon runs (no duplicate polling).
- Stopping `sentiment-service` triggers `NlpServiceDown` alert within scrape interval.
- Negative-sentiment spike fires webhook (Slack/Discord) with VN/EN breakdown.
- Grafana shows VN vs EN sentiment trends; fallback counter visible.

## Risk Assessment
- Losing webhook feature in consolidation → mitigated by porting before delete.
- Alert fatigue → tune thresholds; use `for:` durations.
- ES negative threshold on multilingual mix: negative ratio per-language avoids skewed global threshold.
- Alertmanager duplicate config (Phase 1) must be gone before this phase to avoid race.

## Security Considerations
- Webhook URL is a secret → env var, never logged.
- Alertmanager API exposed internally only; Grafana behind auth (Phase 6).
- Metrics endpoints must not leak document content (only counters/histograms).

## Next Steps
- Phase 5: cloud migration within $100/mo.
