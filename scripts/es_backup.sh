#!/bin/bash
# =============================================================================
# Elasticsearch Snapshot & Restore Backup
# =============================================================================
# Creates daily snapshots of the sentiment index to a shared Docker volume.
# Usage:
#   bash scripts/es_backup.sh                  # Create snapshot
#   bash scripts/es_backup.sh --list           # List snapshots
#   bash scripts/es_backup.sh --restore NAME   # Restore snapshot
#   bash scripts/es_backup.sh --delete NAME    # Delete snapshot
# =============================================================================

set -euo pipefail

ES_HOST="${ES_HOST:-localhost}"
ES_PORT="${ES_PORT:-9200}"
ES_URL="http://${ES_HOST}:${ES_PORT}"
ES_INDEX="${ES_INDEX:-reddit_sentiment_index}"
SNAPSHOT_REPO="${SNAPSHOT_REPO:-sentiment_backup}"
SNAPSHOT_NAME="snapshot_$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${BACKUP_DIR:-/usr/share/elasticsearch/data/snapshots}"

# ES auth (compose defaults ES_AUTH=true — without credentials every curl
# 401s and snapshots fail on a healthy stack).
ES_USERNAME="${ES_USERNAME:-}"
ES_PASSWORD="${ES_PASSWORD:-}"
ES_CURL_AUTH=()
if [[ -n "$ES_USERNAME" ]]; then
    ES_CURL_AUTH=(--user "${ES_USERNAME}:${ES_PASSWORD}")
fi

# --- Colors ------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo ""
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║     💾  Elasticsearch Snapshot Backup                      ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""

# --- Check Elasticsearch is running ---
if ! curl -sf "${ES_CURL_AUTH[@]}" "${ES_URL}/_cluster/health" >/dev/null 2>&1; then
    echo -e "${RED}❌ Elasticsearch is not reachable at ${ES_URL}${NC}"
    exit 1
fi

# --- Functions ----------------------------------------------------------------
setup_repository() {
    echo -e "${BLUE}📁 Setting up snapshot repository...${NC}"

    curl -sf "${ES_CURL_AUTH[@]}" -X PUT "${ES_URL}/_snapshot/${SNAPSHOT_REPO}" \
        -H 'Content-Type: application/json' \
        -d "{
            \"type\": \"fs\",
            \"settings\": {
                \"location\": \"${BACKUP_DIR}\",
                \"compress\": true,
                \"max_snapshot_bytes_per_sec\": \"50mb\",
                \"max_restore_bytes_per_sec\": \"50mb\"
            }
        }" >/dev/null 2>&1 || true

    echo -e "${GREEN}✅ Repository '${SNAPSHOT_REPO}' ready${NC}"
}

create_snapshot() {
    echo -e "${BLUE}📸 Creating snapshot: ${SNAPSHOT_NAME}${NC}"
    echo "   Index: ${ES_INDEX}"

    RESPONSE=$(curl -sf "${ES_CURL_AUTH[@]}" -X PUT "${ES_URL}/_snapshot/${SNAPSHOT_REPO}/${SNAPSHOT_NAME}?wait_for_completion=true" \
        -H 'Content-Type: application/json' \
        -d "{
            \"indices\": \"${ES_INDEX}\",
            \"ignore_unavailable\": true,
            \"include_global_state\": false,
            \"metadata\": {
                \"description\": \"Automated backup of sentiment index\"
            }
        }" 2>&1)

    STATE=$(echo "$RESPONSE" | grep -o '"state":"[^"]*"' | cut -d'"' -f4 || echo "unknown")

    if [[ "$STATE" == "SUCCESS" ]]; then
        SNAPSHOT_SIZE=$(echo "$RESPONSE" | grep -o '"total_size_in_bytes":[0-9]*' | cut -d: -f2 || echo "0")
        DOCS=$(echo "$RESPONSE" | grep -o '"total":[0-9]*' | head -1 | cut -d: -f2 || echo "0")
        echo -e "${GREEN}✅ Snapshot created successfully!${NC}"
        echo "   Name:     ${SNAPSHOT_NAME}"
        echo "   State:    ${STATE}"
        echo "   Size:     $(numfmt --to=iec "${SNAPSHOT_SIZE:-0}" 2>/dev/null || echo "${SNAPSHOT_SIZE:-0} bytes")"
        echo "   Documents: ${DOCS:-0}"
    else
        echo -e "${RED}❌ Snapshot failed! State: ${STATE}${NC}"
        echo "$RESPONSE" | head -5
        exit 1
    fi
}

list_snapshots() {
    echo -e "${BLUE}📋 Listing snapshots in '${SNAPSHOT_REPO}'...${NC}"
    echo ""

    RESPONSE=$(curl -sf "${ES_CURL_AUTH[@]}" "${ES_URL}/_snapshot/${SNAPSHOT_REPO}/_all" 2>/dev/null)

    if echo "$RESPONSE" | grep -q '"snapshots":\[\]'; then
        echo "   No snapshots found."
        return
    fi

    echo "$RESPONSE" | python3 -c "
import sys, json
data = json.load(sys.stdin)
snapshots = data.get('snapshots', [])
print(f'   {'Name':<30} {'State':<12} {'Started':<25} {'Docs':<10}')
print('   ' + '─' * 80)
for s in snapshots:
    name = s.get('snapshot', 'N/A')
    state = s.get('state', 'N/A')
    start = s.get('start_time', 'N/A')[:19]
    indices = s.get('indices', [])
    total_shards = s.get('total_shards', 0)
    print(f'   {name:<30} {state:<12} {start:<25} shards={total_shards}')
" 2>/dev/null || echo "$RESPONSE" | head -20
}

restore_snapshot() {
    local snapshot="$1"
    echo -e "${BLUE}🔄 Restoring snapshot: ${snapshot}${NC}"

    # Close index first
    curl -sf "${ES_CURL_AUTH[@]}" -X POST "${ES_URL}/${ES_INDEX}/_close" 2>/dev/null || true

    RESPONSE=$(curl -sf "${ES_CURL_AUTH[@]}" -X POST "${ES_URL}/_snapshot/${SNAPSHOT_REPO}/${snapshot}/_restore?wait_for_completion=true" \
        -H 'Content-Type: application/json' \
        -d "{
            \"indices\": \"${ES_INDEX}\",
            \"ignore_unavailable\": true,
            \"include_global_state\": false
        }" 2>&1)

    echo "$RESPONSE" | head -5

    # Reopen index
    curl -sf "${ES_CURL_AUTH[@]}" -X POST "${ES_URL}/${ES_INDEX}/_open" 2>/dev/null || true

    echo -e "${GREEN}✅ Restore complete${NC}"
}

delete_snapshot() {
    local snapshot="$1"
    echo -e "${RED}🗑️  Deleting snapshot: ${snapshot}${NC}"

    curl -sf "${ES_CURL_AUTH[@]}" -X DELETE "${ES_URL}/_snapshot/${SNAPSHOT_REPO}/${snapshot}" >/dev/null 2>&1

    echo -e "${GREEN}✅ Snapshot deleted${NC}"
}

show_stats() {
    echo -e "${BLUE}📊 Index Statistics:${NC}"
    curl -sf "${ES_CURL_AUTH[@]}" "${ES_URL}/${ES_INDEX}/_stats" 2>/dev/null | python3 -c "
import sys, json
data = json.load(sys.stdin)
prim = data['_all']['primaries']
print(f'   Documents:   {prim[\"docs\"][\"count\"]:,}')
print(f'   Size:        {prim[\"store\"][\"size_in_bytes\"] / 1024 / 1024:.2f} MB')
print(f'   Index Rate:  {prim[\"indexing\"][\"index_total\"]:,} total')
print(f'   Search Rate: {prim[\"search\"][\"query_total\"]:,} total')
" 2>/dev/null
}

# --- Main Logic ---------------------------------------------------------------
case "${1:-}" in
    --list|-l)
        list_snapshots
        ;;
    --restore|-r)
        [[ -z "${2:-}" ]] && { echo "Usage: $0 --restore <snapshot_name>"; exit 1; }
        restore_snapshot "$2"
        ;;
    --delete|-d)
        [[ -z "${2:-}" ]] && { echo "Usage: $0 --delete <snapshot_name>"; exit 1; }
        delete_snapshot "$2"
        ;;
    --stats|-s)
        show_stats
        ;;
    *)
        setup_repository
        show_stats
        echo ""
        create_snapshot
        echo ""
        list_snapshots
        ;;
esac

echo ""
echo -e "${GREEN}Done! 🎉${NC}"
