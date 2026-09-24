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
 * changes. apiFetch transparently retries a 401 once with a freshly fetched
 * token (Phase 41): the old credential is rejected, a new one is minted via
 * /api/token (the server may rotate the bootstrap periodically — F15), the
 * request is retried once. On reconnect the WS handshake already re-runs
 * initAuth() so both channels converge on the current server state.
 */

let bootstrapToken = '';
/**
 * Bumped whenever a 401 retry rotates the token. Consumers (App REST
 * effects) depend on it so a rotation triggers one refetch of every
 * range-aware dataset instead of leaving stale data on screen.
 */
let authEpoch = 0;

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
    if (token && token !== bootstrapToken) authEpoch += 1;
    bootstrapToken = token;
    return `Bearer ${token}`;
  } catch {
    return null;
  }
}

export function getToken(): string {
  return bootstrapToken;
}

/** Current auth rotation counter — subscribe to refetch after rotations. */
export function getAuthEpoch(): number {
  return authEpoch;
}

/**
 * fetch() that always carries the bootstrap bearer, transparently retrying a
 * 401 ONCE after re-fetching the token (server restart / periodic rotation).
 * The retry only happens when the response is a hard 401 — never on network
 * failure or other statuses, so a genuinely revoked deployment fails fast.
 */
export async function apiFetch(
  input: string | URL | Request,
  init?: RequestInit
): Promise<Response> {
  const headers = new Headers(init?.headers);
  if (bootstrapToken) headers.set('Authorization', `Bearer ${bootstrapToken}`);

  let res = await fetch(input, { ...init, headers });
  if (res.status !== 401) return res;

  // Server rejects the current credential — rotate and retry exactly once.
  const fresh = await initAuth();
  if (!fresh) return res; // auth unavailable (fail-closed) — surface the 401
  const retryHeaders = new Headers(init?.headers);
  retryHeaders.set('Authorization', fresh);
  res = await fetch(input, { ...init, headers: retryHeaders });
  return res;
}