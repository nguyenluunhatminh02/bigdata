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
KAFKA_HOST="${KAFKA_HOST:-localhost}"
KAFKA_PORT="${KAFKA_PORT:-9092}"
ES_HOST="${ES_HOST:-localhost}"
ES_PORT="${ES_PORT:-9200}"
KIBANA_HOST="${KIBANA_HOST:-localhost}"
KIBANA_PORT="${KIBANA_PORT:-5601}"
SPARK_MASTER="${SPARK_MASTER:-localhost}"
SPARK_PORT="${SPARK_PORT:-8080}"
HDFS_HOST="${HDFS_HOST:-localhost}"
HDFS_PORT="${HDFS_PORT:-9870}"
TIMEOUT=5
JSON_MODE=false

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
    code=$(curl -sf -o /dev/null -w "%{http_code}" --max-time "$TIMEOUT" "$url" 2>/dev/null || echo "000")

    if [[ "$code" == "$expected_code" ]]; then
        ((PASS++))
        $JSON_MODE || echo -e "  ${GREEN}✅ $name${NC}  (HTTP $code)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"UP\",\"http_code\":$code}"
    else
        ((FAIL++))
        $JSON_MODE || echo -e "  ${RED}❌ $name${NC}  (HTTP $code, expected $expected_code)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"DOWN\",\"http_code\":$code}"
    fi
}

check_tcp() {
    local name="$1" host="$2" port="$3"
    if (echo > /dev/tcp/"$host"/"$port") 2>/dev/null; then
        ((PASS++))
        $JSON_MODE || echo -e "  ${GREEN}✅ $name${NC}  (TCP $host:$port)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"UP\",\"port\":$port}"
    else
        ((FAIL++))
        $JSON_MODE || echo -e "  ${RED}❌ $name${NC}  (TCP $host:$port unreachable)"
        $JSON_MODE && echo "{\"service\":\"$name\",\"status\":\"DOWN\",\"port\":$port}"
    fi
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
$JSON_MODE || echo -e "${YELLOW}━━━ Infrastructure ━━━${NC}"
check_tcp "Zookeeper"       "$KAFKA_HOST"     2181

# --- 2. Kafka ----------------------------------------------------------------
check_tcp "Kafka Broker"    "$KAFKA_HOST"     "$KAFKA_PORT"
check     "Kafka Health"    "http://${KAFKA_HOST}:${KAFKA_PORT}"

# --- 3. Hadoop HDFS ----------------------------------------------------------
$JSON_MODE || echo -e "${YELLOW}━━━ Storage ━━━${NC}"
check     "HDFS NameNode"   "http://${HDFS_HOST}:${HDFS_PORT}"

# --- 4. Elasticsearch --------------------------------------------------------
check     "Elasticsearch"   "http://${ES_HOST}:${ES_PORT}/_cluster/health"

# ES cluster status (green/yellow/red)
ES_CLUSTER=$(curl -sf "http://${ES_HOST}:${ES_PORT}/_cluster/health" 2>/dev/null | grep -o '"status":"[^"]*"' | cut -d'"' -f4 || echo "unknown")
if [[ "$ES_CLUSTER" == "green" ]]; then
    ((PASS++))
    $JSON_MODE || echo -e "  ${GREEN}✅ ES Cluster Status: GREEN${NC}"
elif [[ "$ES_CLUSTER" == "yellow" ]]; then
    ((WARN++))
    $JSON_MODE || echo -e "  ${YELLOW}⚠️  ES Cluster Status: YELLOW${NC}"
else
    ((FAIL++))
    $JSON_MODE || echo -e "  ${RED}❌ ES Cluster Status: $ES_CLUSTER${NC}"
fi

# ES index check
ES_INDEX_COUNT=$(curl -sf "http://${ES_HOST}:${ES_PORT}/reddit_sentiment_index/_count" 2>/dev/null | grep -o '"count":[0-9]*' | cut -d: -f2 || echo "0")
$JSON_MODE || echo -e "  📊 ES Documents: ${ES_INDEX_COUNT:-0}"

# --- 5. Kibana ---------------------------------------------------------------
check     "Kibana"          "http://${KIBANA_HOST}:${KIBANA_PORT}/api/status"

# --- 6. Spark ----------------------------------------------------------------
$JSON_MODE || echo -e "${YELLOW}━━━ Processing ━━━${NC}"
check     "Spark Master"    "http://${SPARK_MASTER}:${SPARK_PORT}"

# --- 7. Docker containers (if docker is available) ---------------------------
if command -v docker &>/dev/null; then
    $JSON_MODE || echo -e "${YELLOW}━━━ Docker Containers ━━━${NC}"
    for svc in zookeeper kafka namenode datanode spark-master spark-worker elasticsearch kibana; do
        STATUS=$(docker inspect -f '{{.State.Status}}' "$svc" 2>/dev/null || echo "not_found")
        HEALTH=$(docker inspect -f '{{.State.Health.Status}}' "$svc" 2>/dev/null || echo "none")

        if [[ "$STATUS" == "running" ]]; then
            ((PASS++))
            if [[ "$HEALTH" == "healthy" ]]; then
                $JSON_MODE || echo -e "  ${GREEN}✅ $svc${NC}  (running, healthy)"
            else
                ((WARN++))
                $JSON_MODE || echo -e "  ${YELLOW}⚠️  $svc${NC}  (running, no healthcheck)"
            fi
        else
            ((FAIL++))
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
