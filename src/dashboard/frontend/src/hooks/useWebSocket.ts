import { useCallback, useEffect, useRef, useState } from 'react';
import type { WSMessage } from '../types';
import { initAuth } from '../auth';

// Exponential reconnect backoff: 2s → 4s → 8s → … capped at 30s. Reset to the
// start on a successful open so a single blip recovers fast but a prolonged
// outage stops hammering the server.
const BASE_RECONNECT_MS = 2000;
const MAX_RECONNECT_MS = 30_000;

interface UseWebSocketReturn {
  data: WSMessage | null;
  isConnected: boolean;
  error: string | null;
  sendMessage: (msg: string) => void;
  /** Register a raw-frame listener. Multiple listeners compose — earlier
   *  versions allowed only one; crawl + data consumers both need the feed. */
  onMessage: (cb: (raw: string) => void) => () => void;
}

/**
 * WebSocket that authenticates its handshake. The browser API cannot set
 * request headers, so the handshake goes through the same-origin bootstrap
 * (/api/token) and the token is re-requested whenever the server can't
 * authorize the connection (restart), then the socket reconnects.
 */
export function useWebSocket(): UseWebSocketReturn {
  const [data, setData] = useState<WSMessage | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout>>();
  const onMessageCbs = useRef<Set<(raw: string) => void>>(new Set());
  const closed = useRef(false);
  const backoffRef = useRef<number>(BASE_RECONNECT_MS);

  const scheduleReconnect = useCallback(() => {
    const delay = backoffRef.current;
    backoffRef.current = Math.min(backoffRef.current * 2, MAX_RECONNECT_MS);
    reconnectTimer.current = setTimeout(connect, delay);
  }, []);

  const connect = useCallback(async () => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    // The server's /api/token bootstrap is required for the handshake.
    const auth = await initAuth();
    if (auth === null) {
      // Auth not ready (e.g. fail-closed deployment): retry later.
      setError('Authentication not available');
      scheduleReconnect();
      return;
    }

    // Same-origin WebSocket: default to the page's own host (INCLUDING its
    // port) so the connection flows through the reverse proxy that served the
    // page — Caddy locally (:8090) and in production (:443 wss) — instead of a
    // hardcoded dashboard port (:8008), which the proxy's CSP (`connect-src
    // 'self'`) blocks as cross-origin. VITE_WS_PORT overrides for split-hosting
    // setups (WS on a dedicated port, e.g. ws://api.example.com:8008).
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const wsHost = import.meta.env.VITE_WS_PORT
      ? `${window.location.hostname}:${import.meta.env.VITE_WS_PORT}`
      : window.location.host;
    const wsUrl = `${proto}://${wsHost}`;

    // The browser can't set ws:// headers, so the token rides the
    // Sec-WebSocket-Protocol handshake ("dashboard-auth.<rng>"). It never
    // appears in the URL, so it can't leak into access logs or browser
    // history. The server echoes the subprotocol back on success; a
    // connection without the negotiated subprotocol is refused at the
    // handshake (fail-closed when auth is on).
    const token = auth.replace('Bearer ', '');
    const ws = new WebSocket(wsUrl, [`dashboard-auth.${token}`]);
    wsRef.current = ws;

    ws.onopen = () => {
      // The RFC 6455 handshake reports the negotiated subprotocol; insist
      // on ours — a server that didn't echo it must not be trusted.
      if (ws.protocol !== `dashboard-auth.${token}`) {
        setError('WebSocket authentication failed');
        ws.close();
        return;
      }
      setIsConnected(true);
      setError(null);
      // Connected — reset the backoff so the next blip recovers fast.
      backoffRef.current = BASE_RECONNECT_MS;
    };

    ws.onmessage = (event) => {
      const raw = event.data as string;
      onMessageCbs.current.forEach((cb) => {
        try {
          cb(raw);
        } catch (e) {
          console.error('WebSocket listener error:', e);
        }
      });
      try {
        const parsed = JSON.parse(raw);
        // Only dashboard broadcast messages (no type field, or a stats field)
        // update the dashboard data; crawl/control messages are handled by
        // their own listeners.
        if (!parsed.type || parsed.stats) {
          setData(parsed as WSMessage);
        }
      } catch {
        console.error('Failed to parse WebSocket message');
      }
    };

    ws.onclose = () => {
      setIsConnected(false);
      wsRef.current = null;
      if (!closed.current) {
        scheduleReconnect();
      }
    };

    ws.onerror = () => {
      setError('WebSocket connection error');
      ws.close();
    };
  }, [scheduleReconnect]);

  useEffect(() => {
    closed.current = false;
    connect();
    return () => {
      closed.current = true;
      clearTimeout(reconnectTimer.current);
      wsRef.current?.close();
    };
  }, [connect]);

  const onMessage = useCallback((cb: (raw: string) => void) => {
    onMessageCbs.current.add(cb);
    return () => {
      onMessageCbs.current.delete(cb);
    };
  }, []);

  const sendMessage = useCallback((msg: string) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(msg);
    }
  }, []);

  return { data, isConnected, error, sendMessage, onMessage };
}