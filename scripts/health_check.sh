#!/bin/bash
# =============================================================================
# System Health Check – curl-based
# =============================================================================
# Checks all services in the Big Data pipeline and reports status.
# Usage:  bash scripts/health_check.sh
#         bash scripts/health_check.sh --json   (machine-readable)
# =============================================================================

set -euo pipefail

# --- Configuration -----------------------------------------------------------
# Prefer .env values where they exist, then defaults. Note the boot stack
# (docker-compose.boot.yml) remaps ES to host 9201 and does not publish
# Zookeeper's 2181 to the host at all — set ES_PORT (and skip the ZK TCP
# check) accordingly when checking the boot stack.
_KV() { grep -E "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- || true; }
ENV_ES_PORT="$(_KV ES_PORT)"
KAFKA_HOST="${KAFKA_HOST:-localhost}"
KAFKA_PORT="${KAFKA_PORT:-9092}"
ES_HOST="${ES_HOST:-localhost}"
ES_PORT="${ES_PORT:-$ENV_ES_PORT}"
ES_PORT="${ES_PORT:-9200}"
ZK_PORT="${ZK_PORT:-2181}"
ES_INDEX="${ES_INDEX:-reddit_sentiment_index}"
ES_USERNAME="${ES_USERNAME:-$(_KV ES_USERNAME)}"
ES_PASSWORD="${ES_PASSWORD:-$(_KV ES_PASSWORD)}"
SPARK_MASTER="${SPARK_MASTER:-localhost}"
SPARK_PORT="${SPARK_PORT:-8080}"
HDFS_HOST="${HDFS_HOST:-localhost}"
HDFS_PORT="${HDFS_PORT:-9870}"
TIMEOUT=5
JSON_MODE=false

# ES auth (compose defaults ES_AUTH=true — without credentials every ES
# check 401s and the script reports DOWN on a healthy stack).
ES_CURL_AUTH=()
if [[ -n "$ES_USERNAME" ]]; then
    ES_CURL_AUTH=(--user "${ES_USERNAME}:${ES_PASSWORD}")
fi

[[ "${1:-}" == "--json" ]] && JSON_MODE=true

# --- Colors ------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# --- Helpers -----------------------------------------------------------------
PASS=0
FAIL=0
WARN=0

check() {
    local name="$1" url="$2" expected_code="${3:-200}"
    local code
    # Capture only the http_code; `|| true` prevents `set -e` from killing
    # the script on connection failure (curl exits non-zero). Without `-f`
    # we would get the real code (401/503) instead of silent failure.
    code=$(curl -s "${ES_CURL_AUTH[@]}" -o /dev/null -w "%{http_code}" --max-time "$TIMEOUT" "$url" 2>/dev/null) || true
    code="${code:-000}"

    # NOTE: ++X (pre-increment) — post-increment returns the OLD value, so
    # ((PASS++)) evaluates falsy when 0→1 and `set -e` kills the script.
    if [[ "$code" == "$expected_code" ]]; then
        ((++PASS))
        $JSON_MODE || echo -e "  ${GREEN}✅ $name${NC}  (HTTP $code)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"UP\",\"http_code\":$code}"
    else
        ((++FAIL))
        $JSON_MODE || echo -e "  ${RED}❌ $name${NC}  (HTTP $code, expected $expected_code)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"DOWN\",\"http_code\":$code}"
    fi
    # Explicit success: the trailing `$JSON_MODE && echo` returns 1 in
    # human-readable mode, which `set -e` would treat as a fatal error.
    return 0
}

check_tcp() {
    local name="$1" host="$2" port="$3"
    if (echo > /dev/tcp/"$host"/"$port") 2>/dev/null; then
        ((++PASS))
        $JSON_MODE || echo -e "  ${GREEN}✅ $name${NC}  (TCP $host:$port)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"UP\",\"port\":$port}"
    else
        ((++FAIL))
        $JSON_MODE || echo -e "  ${RED}❌ $name${NC}  (TCP $host:$port unreachable)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"DOWN\",\"port\":$port}"
    fi
    return 0
}

# =============================================================================
# MAIN
# =============================================================================
$JSON_MODE || echo ""
$JSON_MODE || echo "╔══════════════════════════════════════════════════════════════╗"
$JSON_MODE || echo "║     🔍  Big Data Sentiment System – Health Check           ║"
$JSON_MODE || echo "╚══════════════════════════════════════════════════════════════╝"
$JSON_MODE || echo ""

# --- 1. Zookeeper ------------------------------------------------------------
# Only checkable when the host port is published (dev stack). The boot stack
# keeps ZK on the docker network only — use ZK_PORT=0 to skip that probe.
$JSON_MODE || echo -e "${YELLOW}━━━ Infrastructure ━━━${NC}"
if [[ "${ZK_PORT}" != "0" ]]; then
    check_tcp "Zookeeper"       "$KAFKA_HOST"     "$ZK_PORT"
fi

# --- 2. Kafka ----------------------------------------------------------------
check_tcp "Kafka Broker"    "$KAFKA_HOST"     "$KAFKA_PORT"

# --- 3. Hadoop HDFS ----------------------------------------------------------
$JSON_MODE || echo -e "${YELLOW}━━━ Storage ━━━${NC}"
check     "HDFS NameNode"   "http://${HDFS_HOST}:${HDFS_PORT}"

# --- 4. Elasticsearch --------------------------------------------------------
check     "Elasticsearch"   "http://${ES_HOST}:${ES_PORT}/_cluster/health"

# ES cluster status (green/yellow/red)
# Tolerate optional whitespace after `:` (some ES builds / proxies reformat).
ES_CLUSTER=$(curl -sf "${ES_CURL_AUTH[@]}" "http://${ES_HOST}:${ES_PORT}/_cluster/health" 2>/dev/null | grep -oE '"status"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | grep -oE '"[^"]*"$' | tr -d '"' || echo "unknown")
ES_CLUSTER="${ES_CLUSTER:-unknown}"
if [[ "$ES_CLUSTER" == "green" ]]; then
    ((++PASS))
    $JSON_MODE || echo -e "  ${GREEN}✅ ES Cluster Status: GREEN${NC}"
elif [[ "$ES_CLUSTER" == "yellow" ]]; then
    ((++WARN))
    $JSON_MODE || echo -e "  ${YELLOW}⚠️  ES Cluster Status: YELLOW${NC}"
else
    ((++FAIL))
    $JSON_MODE || echo -e "  ${RED}❌ ES Cluster Status: $ES_CLUSTER${NC}"
fi

# ES index check
ES_INDEX_COUNT=$(curl -sf "${ES_CURL_AUTH[@]}" "http://${ES_HOST}:${ES_PORT}/${ES_INDEX}/_count" 2>/dev/null | grep -o '"count":[0-9]*' | cut -d: -f2 || echo "0")
$JSON_MODE || echo -e "  📊 ES Documents (${ES_INDEX}): ${ES_INDEX_COUNT:-0}"

# --- 5. Spark ----------------------------------------------------------------
$JSON_MODE || echo -e "${YELLOW}━━━ Processing ━━━${NC}"
check     "Spark Master"    "http://${SPARK_MASTER}:${SPARK_PORT}"

# --- 7. Docker containers (if docker is available) ---------------------------
if command -v docker &>/dev/null; then
    $JSON_MODE || echo -e "${YELLOW}━━━ Docker Containers ━━━${NC}"
    for svc in zookeeper kafka namenode datanode spark-master spark-worker elasticsearch; do
        # `docker inspect` prints a stray newline to stdout for missing
        # containers before exiting non-zero — strip it so the fallback
        # value is the only content (otherwise we render "(\nnot_found)").
        STATUS=$(docker inspect -f '{{.State.Status}}' "$svc" 2>/dev/null | tr -d '\n') || STATUS="not_found"
        HEALTH=$(docker inspect -f '{{.State.Health.Status}}' "$svc" 2>/dev/null | tr -d '\n') || HEALTH="none"
        STATUS="${STATUS:-not_found}"
        HEALTH="${HEALTH:-none}"

        if [[ "$STATUS" == "running" ]]; then
            ((++PASS))
            if [[ "$HEALTH" == "healthy" ]]; then
                $JSON_MODE || echo -e "  ${GREEN}✅ $svc${NC}  (running, healthy)"
            else
                ((++WARN))
                $JSON_MODE || echo -e "  ${YELLOW}⚠️  $svc${NC}  (running, no healthcheck)"
            fi
        else
            ((++FAIL))
            $JSON_MODE || echo -e "  ${RED}❌ $svc${NC}  ($STATUS)"
        fi
    done
fi

# --- Summary -----------------------------------------------------------------
$JSON_MODE || echo ""
$JSON_MODE || echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
$JSON_MODE || echo -e "  Total: $((PASS + FAIL + WARN))  |  ${GREEN}Pass: $PASS${NC}  |  ${RED}Fail: $FAIL${NC}  |  ${YELLOW}Warn: $WARN${NC}"
$JSON_MODE || echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if [[ $FAIL -gt 0 ]]; then
    $JSON_MODE || echo -e "  ${RED}❌ Some services are DOWN${NC}"
    exit 1
elif [[ $WARN -gt 0 ]]; then
    $JSON_MODE || echo -e "  ${YELLOW}⚠️  All services running, some warnings${NC}"
    exit 0
else
    $JSON_MODE || echo -e "  ${GREEN}✅ All services healthy!${NC}"
    exit 0
fi
