#!/bin/bash
# Security scan for the sentiment platform
set -euo pipefail

echo "=== Bandit Security Scan ==="
pip install bandit -q
bandit -r src/ -c .bandit.yml -f json -o bandit-report.json || true

echo "=== Gitleaks Scan ==="
gitleaks detect --source . --config .gitleaks.toml --no-git --verbose || true

echo "=== Pip Audit ==="
pip-audit || true

echo "=== Done ==="
