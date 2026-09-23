# Journal — 2026-09-20: Full-Stack Boot Completed

## What happened
The 17-service big-data stack (kafka/zk, hadoop, spark, ES+ITS, kafka-connect,
schema-registry, monitoring: prometheus+grafana+alertmanager+kibana+kibana+dashboard,
sentiment-service, alerting-service, demo dashboard) now boots to ~full healthy
on one `docker compose up` (docker-compose.boot.yml), under a remapped port set.

## The real problems (in boot order)
1. **Port collisions** — live demo owns 9200(ES)/8008(dash); remapped the whole
   boot stack: ES 9200→9201, dashboard 8008→8009, kibana 5601, plus :8002
   sentiment, :808q spark, etc. Mapping is deterministic because
   docker-compose remaps are explicit `ports:` entries, not env games.
2. **ES auth** — had to set `ELASTIC_PASSWORD` (was empty → 401 on every probe).
   Generated per-boot password, appended to `.env`. Kibana needed its own
   service user (`kibana_system`) since Kibana forbids `elastic` superuser for
   its ES username (fail-closed on config).
3. **Kafka SCRAM** — brokers declare `admin`/`client` SCRAM users in JAAS but
   **no SCRAM user was ever bootstrapped into ZooKeeper** (bootstrap stage 2
   `--users` had never run). schema-registry/schema-registry crashing with
   `invalid credentials SCRAM-SHA-512`. Fix: run the repo's own
   `bootstrap_kafka_security.sh --users` (creates admin+client SCRAM in ZK via
   kafka-configs) and point schema-registry at the `client` user. Also fixed
   JAAS configs that used a nonexistent `client-admin-secret`.
4. **Healthchecks** — dashboard/sentiment images lack `curl`; healthchecks
   rewritten to `python3 -c urllib` probes. alertmanager.yml had invalid
   `timeout:` under webhook `http_config` (line 60/70) → alertmanager crashloop.
   spark-master healthcheck probed `localhost` while server binds `spark-master`
   (SPARK_LOCAL_IP) → switched probe to `http://spark-master:8080`.
   kibana healthcheck required `kibana_system` user → created it, set kibana-only
   env.

## Root causes worth remembering
- `.env` had `ES_AUTH=true` but **no `ELASTIC_PASSWORD`** → every ES consumer 401s.
- compose `${ES_USERNAME:-elastic}` / `${ES_PASSWORD:-}` fallbacks hide the bug:
  empty-valued vars are NOT unset, so defaults never kick in → containers got
  empty creds and healthchecks silently "passed" as unhealthy.
- The kafka image SCRAM username (`client`, `admin`) must exist in ZK **before**
  brokers start; JAAS files alone are not enough.
- dashboard/sentiment images are python, not curl → healthcheck must use python3.

## Verification
- 17/17 services Up; 15/15 with healthchecks healthy (2 monitoring exporter
  containers have no healthcheck and show plain Up).
- Demo untouched: demo-dash 200, fake-ES 200, stats total=0 (empty).
- HTTP smoke: kibana 5601 200 (via proxy+auth), schema 8084 200, grafana,
  prometheus 9090, alertmanager 9091 200, sentiment 8002, spark 8080/8082,
  namenode 9870, datanode 9864/8081.

## Emotional note
This was the single hardest thing in the whole project: a compose file with
five different auth systems (Kafka SCRAM, ES reserved users, kibana service
user, sentiment JAAS, alertmanager agent) that each failed closed, colliding
ports held by another live stack, healthchecks that lied. The breakthrough
was stopping the "restart and hope" loop and actually reading the compose +
scripts to find the bootstrap script that was *supposed* to create the SCRAM
users but had never been run. Lesson: when a security stack "should work" but
nothing authenticates, the missing user was never created — find the bootstrap.
