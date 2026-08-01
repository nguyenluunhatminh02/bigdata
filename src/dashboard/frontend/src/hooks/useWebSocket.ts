import { useCallback, useEffect, useRef, useState } from 'react';
import type { WSMessage } from '../types';

const RECONNECT_DELAY = 2000;

interface UseWebSocketReturn {
  data: WSMessage | null;
  isConnected: boolean;
  error: string | null;
  sendMessage: (msg: string) => void;
  onMessage: (cb: (raw: string) => void) => void;
}

export function useWebSocket(url: string): UseWebSocketReturn {
  const [data, setData] = useState<WSMessage | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout>>();
  const onMessageCb = useRef<((raw: string) => void) | null>(null);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setIsConnected(true);
      setError(null);
    };

    ws.onmessage = (event) => {
      const raw = event.data as string;

      // Notify chat callback (if any)
      if (onMessageCb.current) {
        onMessageCb.current(raw);
      }

      // Try parsing as dashboard data (skip chat/control messages)
      try {
        const parsed = JSON.parse(raw);
        // Only set data for dashboard broadcast messages (no type field or stats field)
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
      reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY);
    };

    ws.onerror = () => {
      setError('WebSocket connection error');
      ws.close();
    };
  }, [url]);

  useEffect(() => {
    connect();
    return () => {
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
