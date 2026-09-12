/**
 * Dashboard auth bootstrap.
 *
 * With DASHBOARD_AUTH=on the dashboard REST API and WebSocket are gated
 * behind a bearer token that is intentionally NEVER shipped to the browser.
 * The HTML page itself stays open (the reverse proxy / loopback binding is
 * the real gate); the SPA instead asks the same-origin server for a
 * per-process random "bootstrap" credential via /api/token, and sends that
 * on every REST + WS request.
 *
 * Where the server is rebuilt/restarted mid-session its bootstrap token
 * changes; the page then retries /api/token — now requiring the REAL
 * DASHBOARD_TOKEN as a query parameter — and reconnects. That token is only
 * ever present in the deployed configuration (server side), never embedded
 * in the bundle.
 */

let bootstrapToken = '';
/**
 * Real server token, when the runtime exposes it (tests / embedders).
 *
 * NOTE — in the shipped deployments this constant is never set: VITE_DASHBOARD_TOKEN
 * has no value anywhere in the repo (.env, compose, Dockerfile, CI), so the
 * ?token= query branch below is dead code by construction. The real
 * DASHBOARD_TOKEN stays server-side only. If you ever populate this for a
 * deployment, the ?token= query-string transport is the ONLY place a real
 * secret could leak into URLs/logs — prefer a POST body or header instead.
 */
const serverToken: string =
  (import.meta.env.VITE_DASHBOARD_TOKEN as string | undefined) ?? '';

/**
 * Fetch the bootstrap token from the server.
 * @returns a usable Authorization header value ('Bearer <rng>'), or null if
 *          the server has no live bootstrap to issue (auth off / fail-closed).
 */
export async function initAuth(): Promise<string | null> {
  const suffix = serverToken
    ? `/api/token?token=${encodeURIComponent(serverToken)}`
    : '/api/token';
  try {
    const res = await fetch(suffix);
    if (!res.ok) return null;
    const json = (await res.json()) as { data?: { token?: string } };
    const token = json.data?.token ?? '';
    bootstrapToken = token;
    return `Bearer ${token}`;
  } catch {
    return null;
  }
}

export function getToken(): string {
  return bootstrapToken;
}

/** fetch() that always carries the bootstrap bearer. */
export function apiFetch(
  input: string | URL | Request,
  init?: RequestInit
): Promise<Response> {
  const headers = new Headers(init?.headers);
  if (bootstrapToken) headers.set('Authorization', `Bearer ${bootstrapToken}`);
  return fetch(input, { ...init, headers });
}