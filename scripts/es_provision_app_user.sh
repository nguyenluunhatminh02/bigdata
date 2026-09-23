#!/usr/bin/env bash
# =============================================================================
# ES app-user provisioning — compose-path replacement for the retired k8s
# Job `k8s/elasticsearch/provision-job.yaml` (removed 2026-09-19).
# =============================================================================
# SECURITY-CONTRACT.md §2: every client (spark / dashboard / alerting)
# authenticates as the *app user* (`es_app`), never as superuser `elastic`.
# With k8s gone, this script is the ONLY provisioner of that user — run it once
# after the ES container is healthy (compose: `docker compose --profile
# provision up es-provision`). Without it, clients 401 and the stack
# fail-closed under ES auth (prod compose default).
#
# Idempotent: PUT role + POST user (upsert).
#
# Env contract:
#   ES_URL            http://<es-host>:9200   (default http://localhost:9200)
#   ELASTIC_PASSWORD  superuser password (required)
#   ES_APP_USER       default es_app
#   ES_APP_PASSWORD   app-user password (required)
#   ES_INDEX          default reddit_sentiment_index (role-scope)
# =============================================================================
set -eu

ES_URL=${ES_URL:-http://localhost:9200}
ES_APP_USER=${ES_APP_USER:-es_app}
ES_INDEX=${ES_INDEX:-reddit_sentiment_index}
AUTH_HEADER="Authorization: Basic $(printf 'elastic:%s' "${ELASTIC_PASSWORD:?ELASTIC_PASSWORD required}" | base64)"

# Wait for ES to be reachable (bounded)
for i in $(seq 1 30); do
  if curl -sf -H "$AUTH_HEADER" "${ES_URL}/_cluster/health" >/dev/null; then
    break
  fi
  echo "  waiting for ES (${i}/30)..."
  sleep 2
done

# App role — read/write on the sentiment index (mirrors the k8s job)
curl -sf -H "$AUTH_HEADER" -X PUT "${ES_URL}/_security/role/es_app_role" \
  -H 'Content-Type: application/json' \
  -d "{\"indices\":[{\"names\":[\"${ES_INDEX}\"],\"privileges\":[\"read\",\"write\",\"create_index\",\"view_index_metadata\"]}],\"cluster\":[\"monitor\"]}" >/dev/null

# Create/update es_app user
curl -sf -H "$AUTH_HEADER" -X POST "${ES_URL}/_security/user/${ES_APP_USER}" \
  -H 'Content-Type: application/json' \
  -d "{\"password\":\"${ES_APP_PASSWORD:?ES_APP_PASSWORD required}\",\"roles\":[\"es_app_role\"],\"full_name\":\"sentiment app client\"}" >/dev/null

echo "==> es_app provisioned (role es_app_role on ${ES_INDEX})."