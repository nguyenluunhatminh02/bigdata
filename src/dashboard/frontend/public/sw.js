/**
 * Sentiment Dashboard — Service Worker
 *
 * Cache strategy: Cache-first for static assets, network-first for API calls.
 * Falls back to offline page when the network is unavailable.
 *
 * Version: 2.0.0
 * Updated: 2026-09-24
 *
 * Cache-busting (Phase 38 fix): the cache name carries a deploy stamp. Every
 * frontend rebuild writes a new stamp here, browsers install the new SW,
 * activate() drops the old named cache, and clients pick up the new hashed
 * bundle + fresh API data on their next load. Previously the name was a
 * static "-v1" that never changed, so a deploy left every already-visited
 * browser serving the OLD bundle and stale cached API responses forever.
 * Keep the stamp unique per deploy — bump it together with the build.
 */

const CACHE_PREFIX = 'sentiment-dashboard';
const CACHE_DEPLOY = 'v2-20260924c'; // ← bump on every frontend deploy
const CACHE_NAME = `${CACHE_PREFIX}-${CACHE_DEPLOY}`;
const STATIC_ASSETS = [
  '/manifest.json',
  '/icons/icon-192.svg',
  '/icons/icon-512.svg',
];

// ── Install: pre-cache static shell ─────────────────────────────────────────
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(STATIC_ASSETS);
    })
  );
  self.skipWaiting();
});

// ── Activate: drop caches from older deploys ────────────────────────────────
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k.startsWith(CACHE_PREFIX) && k !== CACHE_NAME)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

// ── Fetch: serve from cache, fall back to network ───────────────────────────
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // API calls → network-first (fresh data)
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          return response;
        })
        .catch(() => caches.match(request))
    );
    return;
  }

  // Navigations → network-first (the shell changes per deploy); only fall
  // back to the cached shell when offline. Never cache the HTML itself —
  // index.html references the hashed bundle, and caching it froze deploys.
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .catch(() => caches.match('/'))
    );
    return;
  }

  // Static assets (hashed build files) → cache-first
  event.respondWith(
    caches.match(request).then((cached) => {
      return cached
        || fetch(request).then((response) => {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          return response;
        })
        .catch(() => new Response('Offline', { status: 503 }));
    })
  );
});