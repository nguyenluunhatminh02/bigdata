# Security Documentation

## API Key Management

### Environment Variables (`.env`)
All sensitive credentials are stored in a `.env` file at the project root, which is listed in `.gitignore` and must never be committed to version control.

**Required keys** (process exits if missing):
| Variable            | Used By              | Source                          |
|---------------------|----------------------|---------------------------------|
| `REDDIT_CLIENT_ID`  | Reddit Producer      | Reddit App API credentials      |
| `REDDIT_CLIENT_SECRET` | Reddit Producer   | Reddit App API credentials      |
| `YOUTUBE_API_KEY`   | YouTube Producer     | Google Cloud Console            |
| `NEWSAPI_KEY`       | NewsAPI Producer     | newsapi.org                     |

**Optional keys** (collectors skip gracefully):
| Variable            | Used By              | Source                          |
|---------------------|----------------------|---------------------------------|
| `ALERT_WEBHOOK_URL` | Alerting Service     | Slack / custom webhook endpoint |

### Key Validation
- `require_env()` in `src/producers/base_producer.py` validates mandatory keys at startup
- `_validate_api_key()` in `src/producers/data_bot.py` checks length and rejects placeholder values
- `realtime_server.py` validates `ES_URL` format using `urllib.parse.urlparse`

### Storage Guidelines
- Keys are ephemeral: loaded into process memory from environment variables only
- No key is written to log files (some URLs containing keys may appear in logs in debug scenarios -- review before sharing)
- Kubernetes deployments should use `Secret` resources via `envFrom[].secretRef`

## Network Security

### Docker Internal Network
- All services communicate over a dedicated bridge network (`bigdata_net`) defined in `docker-compose.yml`
- Only publicly exposed ports are mapped to the host: Kafka (9092), Elasticsearch (9200), Kibana (5601), Spark UI (8080), Prometheus (9090), Grafana (3000), Dashboard (8008), Sentiment API (8000)
- Internal service URLs use Docker service names (e.g., `http://elasticsearch:9200`, `kafka:29092`)

### TLS / Encryption
- Current deployment does not enable TLS for inter-service communication
- Elasticsearch `xpack.security` is **off by default** for local dev; enable via
  `ES_AUTH=true` + `ELASTIC_PASSWORD` in `.env` (Phase 6). When on, all clients
  (spark writer, dashboard, alerting, kibana) send HTTP Basic auth from
  `ES_USERNAME`/`ES_PASSWORD`.
- Kafka uses `PLAINTEXT` locally; the cloud path (Confluent Cloud) uses
  `SASL_SSL` + PLAIN credentials (Phase 5).

### Phase 6 Security Posture (production / cloud)

| Layer | Control | Config |
|---|---|---|
| Elasticsearch | xpack auth (off by default) | `ES_AUTH=true`, `ELASTIC_PASSWORD` |
| Dashboard REST+WS | Bearer token (401 / WS 4401) | `DASHBOARD_AUTH=on`, `DASHBOARD_TOKEN` |
| Grafana | admin password from env, anonymous off | `GRAFANA_PASSWORD` |
| Kafka (cloud) | SASL_SSL + PLAIN | `KAFKA_SECURITY_PROTOCOL/SASL_*` |
| TLS ingress | Caddy + Let's Encrypt | `deploy/cloud/Caddyfile`, `deploy/cloud/TLS.md` |
| Secrets | gitleaks in CI + `.env` gitignored | `.gitleaks.toml`, `ci.yml` |
| NLP service | bearer token when public (Phase 6) | same `DASHBOARD_TOKEN` gate |

### Production Recommendations
1. Switch Kafka listeners to `SASL_SSL` (cloud) or at minimum `SSL` (self-hosted)
2. Enable Elasticsearch security (`ES_AUTH=true` + strong `ELASTIC_PASSWORD`)
3. Place the dashboard behind Caddy with TLS termination + `DASHBOARD_AUTH=on`
4. Restrict host port mappings to only what is necessary; keep ES/Kafka internal-only
5. Never commit `.env`; run `gitleaks detect` before pushing (CI enforces)

## Data Encryption

### At Rest
- Elasticsearch data volumes are Docker-managed and not encrypted at the filesystem level
- HDFS data volumes follow the same model
- Consider using encrypted volumes for production deployments

### In Transit
- Inter-service traffic is currently unencrypted on the Docker bridge network
- For production: enable service mesh encryption (Istio/Linkerd) or configure application-level TLS

### Data Classification
| Data Type           | Sensitivity | Notes                                          |
|---------------------|-------------|-------------------------------------------------|
| Public tweets       | Low         | Sentiment140 dataset (Kaggle, public)          |
| Reddit comments     | Low         | Public Reddit API data                         |
| YouTube comments    | Low         | Public YouTube API data                        |
| News articles       | Low         | Public news API data                           |
| API keys            | High        | Must be protected (see API Key Management)     |

## Input Validation Patterns

All user-facing input validation follows a consistent pattern:

### API Key Validation
```python
def require_env(*names: str) -> dict[str, str]:
    """Check that *names* exist in os.environ; exit with a message on
    first missing variable."""
```

```python
def _validate_api_key(name: str, value: str) -> bool:
    """Validate that an API key is non-empty, of reasonable length,
    and not a placeholder value."""
```

### URL Validation
```python
_parsed = parse.urlparse(_raw_es_url)
if not _parsed.scheme or not _parsed.netloc:
    logger.warning("ES_URL '%s' does not look like a valid URL -- using default", _raw_es_url)
```

### Elasticsearch Query Sanitization
- Range keys are validated against a whitelist (`{'1m', '5m', '15m', '1h', '24h', 'all'}`)
- User-provided keywords are passed as Elasticsearch `match` queries (analyzed, not raw)
- Limit values are parsed as integers with sensible defaults

## Dependency Vulnerability Management

### Automated Scanning
The project includes `docker/security-scan.sh` which runs:
1. **Bandit**: Static analysis for Python security issues in `src/`
2. **Gitleaks**: Secrets scanning across the workspace
3. **pip-audit**: Checks installed Python packages for known CVEs

### Running the Scan
```bash
bash docker/security-scan.sh
```

### Dependency Updates
- `requirements.txt` pins major versions but allows minor/patch updates
- Review dependencies periodically for CVEs
- Use `pip-audit --fix` to automatically upgrade vulnerable packages

### CI/CD Integration (Recommended)
Add the security scan to your CI pipeline:
```yaml
# Example GitHub Actions step
- name: Security scan
  run: bash docker/security-scan.sh
- name: Upload Bandit report
  uses: actions/upload-artifact@v4
  with:
    name: bandit-report
    path: bandit-report.json
```

## Secrets Detection

### Gitleaks Configuration
The `.gitleaks.toml` at the project root defines:
- Allowlisted patterns for test/example values
- Allowlisted paths for `.env.example`, `tests/`, and `README.md`

### Running Locally
```bash
gitleaks detect --source . --config .gitleaks.toml --no-git --verbose
```

### Pre-commit Hook (Recommended)
Install a pre-commit hook that runs gitleaks before each commit:
```bash
# .git/hooks/pre-commit
gitleaks detect --source . --config .gitleaks.toml --no-git --verbose
```

## Docker Image Hardening

### Current Practices
- **Non-root user**: The dashboard Dockerfile creates and runs as a non-root user (`dashboard`, uid 1000)
- **Minimal base images**: Uses `python:3.10-slim` to reduce attack surface
- **Health checks**: All services have Docker health checks defined
- **Resource limits**: CPU and memory limits are set on all containers

### Recommended Improvements
1. Sign Docker images using Docker Content Trust (Notary)
2. Use specific image digests instead of tags for immutable deployments
3. Run regular image vulnerability scans (Trivy, Snyk, or Docker Scout)
4. Remove shell access from production containers (multi-stage builds with `distroless` final stage)

## Kubernetes Security

### Current Configuration
- All workloads run in a dedicated `sentiment-platform` namespace
- Resource requests and limits are defined on all pods
- Liveness and readiness probes are configured for all services

### Pod Security Standards
For production Kubernetes deployments, apply the following:

**Network Policies** (restrict pod-to-pod communication):
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all
  namespace: sentiment-platform
spec:
  podSelector: {}
  policyTypes:
  - Ingress
  - Egress
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-internal
  namespace: sentiment-platform
spec:
  podSelector: {}
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: sentiment-platform
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: sentiment-platform
  policyTypes:
  - Ingress
  - Egress
```

**Secrets Management**:
```yaml
apiVersion: v1
kind: Secret
metadata:
  name: api-credentials
  namespace: sentiment-platform
type: Opaque
stringData:
  REDDIT_CLIENT_ID: "<base64-encoded>"
  REDDIT_CLIENT_SECRET: "<base64-encoded>"
  YOUTUBE_API_KEY: "<base64-encoded>"
  NEWSAPI_KEY: "<base64-encoded>"
```

### Pod Security Admission
Apply Pod Security Standards to the namespace:
```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: sentiment-platform
  labels:
    pod-security.kubernetes.io/enforce: restricted
```

### Service Mesh (Future)
Consider implementing Istio or Linkerd for:
- mTLS between all services
- Fine-grained access policies
- Traffic encryption
- Observability with security context

## Incident Response

### If a Secret Is Committed
1. **Immediately rotate the compromised credential** at the source (Google Cloud, Reddit, NewsAPI)
2. Remove the secret from git history using `git filter-branch` or `BFG Repo-Cleaner`
3. Notify all team members who have access to the repository
4. Run gitleaks on the full git history to identify any other exposure
5. Update `.gitleaks.toml` if the pattern was not caught

### If a Container Is Compromised
1. Isolate the node/container from the network
2. Collect forensic data (logs, filesystem state)
3. Rebuild the container from a known-good image
4. Audit service logs for data exfiltration
5. Rotate all credentials the container had access to

## Security Checklist

- [ ] `.env` added to `.gitignore` and never committed
- [ ] All API keys loaded via environment variables (not hardcoded)
- [ ] `require_env()` used for mandatory credentials
- [ ] Input validation for URL parameters and API keys
- [ ] Gitleaks scanning configured (`.gitleaks.toml`)
- [ ] Bandit scanning configured (`.bandit.yml`)
- [ ] Non-root user in Docker containers
- [ ] Resource limits set on all containers
- [ ] Health checks configured for all services
- [ ] Kubernetes secrets for production deployments
- [ ] Network policies restricting pod communication
- [ ] Regular dependency audits (`pip-audit`)
- [ ] TLS/SSL configured for production environments
