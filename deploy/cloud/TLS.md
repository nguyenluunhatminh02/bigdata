# TLS + Dashboard Auth — Cloud VM

How to expose the cloud stack safely: TLS termination (Caddy + Let's Encrypt)
and application-layer auth for the dashboard.

## TLS with Caddy (Let's Encrypt)

Caddy automatically provisions + renews Let's Encrypt certificates. Just set a
real domain in `deploy/cloud/Caddyfile`:

```
dashboard.example.com {
	reverse_proxy dashboard:8008
}
```

Then:
```bash
docker compose -f docker-compose.cloud.yml up -d caddy
```
Caddy obtains a cert on first request and renews automatically. No manual
certbot needed.

If you only have a VM IP (no domain), Caddy can't get a public cert — options:
- Use a free domain (nip.io / sslip.io): `dashboard.203-0-113-5.nip.io`
- Or bind HTTP on 80 and accept plaintext (not recommended for prod).

## Dashboard auth (bearer token)

Set in `.env`:

```bash
DASHBOARD_AUTH=on
DASHBOARD_TOKEN=<long-random-string>   # e.g. openssl rand -hex 32
```

Behavior:
- REST `/api/*` returns **401** without `Authorization: Bearer <token>`.
- WebSocket handshake **rejects** clients without the token (close 4401).
- Frontend must attach the token. The React app reads it from the URL hash
  (`#token=...`) or a login prompt — see frontend wiring in Phase 6.

Dev default `DASHBOARD_AUTH=off` keeps local testing frictionless.

## Grafana

```bash
GRAFANA_USER=admin
GRAFANA_PASSWORD=<strong-password>
```
Anonymous access is disabled (`GF_AUTH_ANONYMOUS_ENABLED=false`).

## Elasticsearch auth

```bash
ES_AUTH=true
ELASTIC_PASSWORD=<strong-password>   # sets built-in 'elastic' user
ES_USERNAME=elastic
ES_PASSWORD=<same-password>
```
All clients (spark writer, dashboard, alerting, kibana) read these env vars and
send HTTP Basic auth. Keep 9200 internal-only (do not expose publicly).

## Secret hygiene

- `.env` is gitignored; chmod 600 on the VM.
- Never put real creds in compose files or git.
- CI runs `gitleaks` on every PR to block leaked secrets.
