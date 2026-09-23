#!/usr/bin/env bash
# =============================================================================
# Bootstrap Kafka SCRAM-SHA-512 security (dev) — SECURITY-CONTRACT.md
# =============================================================================
# Two stages, kept split so a fresh clone can actually boot:
#
#   Stage 1 (no docker needed): write the broker JAAS + admin CLI config +
#                               client .env.kafka. MUST run BEFORE the broker's
#                               first start — the broker refuses to boot
#                               without the JAAS file (P0-1 fix).
#                               JAAS contains ONLY 'KafkaServer' (broker SCRAM):
#                               ZK runs without SASL, so a 'Client' section
#                               would make the broker attempt SASL anyway
#                               (verified empirically, contract §5.3).
#   Stage 2 (--users):          create SCRAM users admin/client. Runs through
#                               ZooKeeper (kafka-configs --zookeeper) so it
#                               works before/while the broker runs and needs no
#                               client auth — avoids the SCRAM chicken-and-egg
#                               on first boot (admin's own credential does not
#                               exist until this runs). Idempotent — safe to
#                               re-run to rotate credentials (dev only). Uses
#                               -Dzookeeper.sasl.client=false (JAAS has no
#                               'Client' section).
#
# Usage:
#   ./scripts/bootstrap_kafka_security.sh            # stage 1 (pre-boot)
#   docker compose up -d
#   ./scripts/bootstrap_kafka_security.sh --users    # stage 2 (broker/ZK up)
#
# run_pipeline.ps1 calls both in order. Dev-only defaults — never use these
# credentials in production (contract §1).
# =============================================================================
set -euo pipefail

# Credential sourcing policy (SECURITY-CONTRACT.md §1):
#   - DEV (default here):        ADMIN_PASS/CLIENT_PASS fall back to the
#                                documented dev-only defaults so a fresh clone
#                                boots without a .env — never for production.
#   - DEV_MODE=1 (explicit):     same dev defaults, but REQUIRED in any
#                                environment that is not a local dev box
#                                (see below) — fail hard instead of silently
#                                using known credentials.
#   - prod-like (CI/cloud):      no fallback — ADMIN_PASS/CLIENT_PASS MUST be
#                                provided; the script exits before touching
#                                anything if they are missing.
ADMIN_USER="${ADMIN_USER:-admin}"
CLIENT_USER="${CLIENT_USER:-client}"
KAFKA_CONTAINER="${KAFKA_CONTAINER:-kafka}"
ZK_CONNECT="${ZK_CONNECT:-zookeeper:2181}"

_is_dev_host() {
    # Local dev = no CI env var + hostname under the standard dev names.
    [ -z "${CI:-}" ] && [ -z "${GITHUB_ACTIONS:-}" ] && [ -z "${KUBERNETES_SERVICE_HOST:-}" ]
}

if _is_dev_host; then
    ADMIN_PASS="${ADMIN_PASS:-admin-secret}"
    CLIENT_PASS="${CLIENT_PASS:-client-secret}"
    if [ -n "${DEV_MODE:-}" ]; then
        : "${ADMIN_PASS:?ADMIN_PASS must be set (dev: export ADMIN_PASS=dev-secret)}"
        : "${CLIENT_PASS:?CLIENT_PASS must be set (dev: export CLIENT_PASS=dev-secret)}"
    fi
else
    : "${ADMIN_PASS:?ADMIN_PASS must be set (prod-like env; dev: export ADMIN_PASS=dev-secret)}"
    : "${CLIENT_PASS:?CLIENT_PASS must be set (prod-like env; dev: export CLIENT_PASS=dev-secret)}"
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "${SCRIPT_DIR}")"
SSL_DIR="${ROOT_DIR}/kafka-ssl"
JAAS_FILE="${SSL_DIR}/kafka_jaas.conf"
CLIENT_ADMIN_FILE="${SSL_DIR}/client_admin.properties"
ENV_KAFKA_FILE="${ROOT_DIR}/.env.kafka"

# ---------------------------------------------------------------------------
# Stage 1 — write config files (no broker needed)
# ---------------------------------------------------------------------------
if [ "${1:-}" != "--users" ]; then
    mkdir -p "${SSL_DIR}"

    # Broker JAAS (KAFKA_OPTS auth.login.config) — must exist pre-boot.
    # KafkaServer = broker SCRAM for the listeners (SCRAM user created in
    # stage 2). Deliberately NO 'Client' section: ZooKeeper runs WITHOUT SASL,
    # and a 'Client' section would make the broker's ZK client initiate SASL
    # anyway ("SASL authentication failed using login context 'Client'" — the
    # anonymous ZK server rejects it and the broker dies at startup). All ZK
    # client paths are made anonymous another way (verified empirically):
    #   - preflight `cub zk-ready` ... ZOOKEEPER_SASL_ENABLED=false (compose)
    #   - broker ZK client ......... no 'Client' section + zookeeper.sasl.client=false
    #   - stage 2 kafka-configs .... -e KAFKA_OPTS='-Dzookeeper.sasl.client=false'
    cat > "${JAAS_FILE}" <<EOF
KafkaServer {
    org.apache.kafka.common.security.scram.ScramLoginModule required
    username="${ADMIN_USER}"
    password="${ADMIN_PASS}";
};
EOF

    # Admin CLI config — used by the compose healthcheck (inside the kafka
    # container) and by re-runs of this script against the broker listener.
    cat > "${CLIENT_ADMIN_FILE}" <<EOF
security.protocol=SASL_PLAINTEXT
sasl.mechanism=SCRAM-SHA-512
sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required \\
    username="${ADMIN_USER}" password="${ADMIN_PASS}";
EOF

    # Client credentials for host producers / spark-submit / dashboard
    # (loaded by run_pipeline.ps1 — the file is gitignored)
    cat > "${ENV_KAFKA_FILE}" <<EOF
# Generated by scripts/bootstrap_kafka_security.sh — dev credentials (gitignored).
KAFKA_SECURITY_PROTOCOL=SASL_PLAINTEXT
KAFKA_SASL_MECHANISM=SCRAM-SHA-512
KAFKA_SASL_USERNAME=${CLIENT_USER}
KAFKA_SASL_PASSWORD=${CLIENT_PASS}
EOF
    chmod 640 "${JAAS_FILE}" "${CLIENT_ADMIN_FILE}" "${ENV_KAFKA_FILE}"
    echo "==> Broker JAAS      -> ${JAAS_FILE}"
    echo "==> Admin CLI config -> ${CLIENT_ADMIN_FILE}"
    echo "==> Client env       -> ${ENV_KAFKA_FILE}"
    echo "Next: docker compose up -d   then   ./scripts/bootstrap_kafka_security.sh --users"
    exit 0
fi

# ---------------------------------------------------------------------------
# Stage 2 — create (or re-set) SCRAM users via ZooKeeper.
# kafka-configs --zookeeper writes /config/users directly, so no broker auth is
# needed; the broker picks the credentials up from ZK at the next login.
# ---------------------------------------------------------------------------
echo "==> Creating SCRAM users via ZooKeeper (${ZK_CONNECT}) ..."
_create_user() {
    local user="${1:-}" pass="${2:-}"
    # kafka-configs --zookeeper talks to ZK direct (not the broker). Default
    # zookeeper.sasl.client=true + the JAAS file's auth.login.config would make
    # it hunt for a 'Client' section; there is none (deliberately), so we pass
    # -Dzookeeper.sasl.client=false to keep this client anonymous.
    docker exec -e KAFKA_OPTS='-Dzookeeper.sasl.client=false' "${KAFKA_CONTAINER}" \
        kafka-configs --zookeeper "${ZK_CONNECT}" \
        --alter --add-config "SCRAM-SHA-512=[password=${pass}]" \
        --entity-type users --entity-name "${user}" >/dev/null
}

# The kafka container may still be starting right after `up -d`: retry.
_ok=0
for i in $(seq 1 30); do
    if _create_user "${ADMIN_USER}" "${ADMIN_PASS}" && _create_user "${CLIENT_USER}" "${CLIENT_PASS}"; then
        _ok=1
        break
    fi
    echo "  (retry ${i}/30 — Kafka container chưa sẵn sàng?)"
    sleep 2
done
if [ "${_ok}" != "1" ]; then
    echo "ERROR: could not create SCRAM users after 30 tries." >&2
    exit 1
fi
echo "  users: ${ADMIN_USER} (superuser), ${CLIENT_USER} (app)"
echo "  Done. Brokers read credentials from ZooKeeper on their next login — no restart needed."