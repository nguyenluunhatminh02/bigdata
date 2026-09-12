import { useCallback, useEffect, useRef, useState } from 'react';
import type { WSMessage } from '../types';
import { initAuth } from '../auth';

const RECONNECT_DELAY = 2000;

interface UseWebSocketReturn {
  data: WSMessage | null;
  isConnected: boolean;
  error: string | null;
  sendMessage: (msg: string) => void;
  onMessage: (cb: (raw: string) => void) => void;
}

/**
 * WebSocket that authenticates its handshake. The browser API cannot set
 * request headers, so the handshake goes through the same-origin bootstrap
 * (/api/token) and the token is re-requested whenever the server can't
 * authorize the connection (restart), then the socket reconnects.
 */
export function useWebSocket(url: string): UseWebSocketReturn {
  const [data, setData] = useState<WSMessage | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout>>();
  const onMessageCb = useRef<((raw: string) => void) | null>(null);
  const closed = useRef(false);

  const connect = useCallback(async () => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    // The server's /api/token bootstrap is required for the handshake.
    const auth = await initAuth();
    if (auth === null) {
      // Auth not ready (e.g. fail-closed deployment): retry later.
      setError('Authentication not available');
      reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY);
      return;
    }

    // The browser can't set ws:// headers, so the token rides the
    // Sec-WebSocket-Protocol handshake ("dashboard-auth.<rng>"). It never
    // appears in the URL, so it can't leak into access logs or browser
    // history. The server echoes the subprotocol back on success; a
    // connection without the negotiated subprotocol is refused at the
    // handshake (fail-closed when auth is on).
    const token = auth.replace('Bearer ', '');
    const ws = new WebSocket(url, [`dashboard-auth.${token}`]);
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
    };

    ws.onmessage = (event) => {
      const raw = event.data as string;
      if (onMessageCb.current) onMessageCb.current(raw);
      try {
        const parsed = JSON.parse(raw);
        // Only dashboard broadcast messages (no type field, or a stats field)
        // update the dashboard data; chat/control messages are handled by
        // the chat callback.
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
        reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY);
      }
    };

    ws.onerror = () => {
      setError('WebSocket connection error');
      ws.close();
    };
  }, [url]);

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
    onMessageCb.current = cb;
  }, []);

  const sendMessage = useCallback((msg: string) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(msg);
    }
  }, []);

  return { data, isConnected, error, sendMessage, onMessage };
}