import { useState, useEffect } from 'react';

/**
 * Re-renders the component every `intervalMs`, exposing the current wall
 * clock. Used by the header readout to keep "last {t}" fresh between WS
 * ticks, and by comment rows to render relative timestamps without a chart
 * re-render storm (the WS never sends down 'now', only its own data ts).
 *
 * The interval is intentionally one second — the readout is cheap text.
 */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);

  return now;
}

/** Short HH:MM:SS — safe in SSRs/workers that may run without full ICU. */
export function formatTime(ts: number | string): string {
  const d = typeof ts === 'string' ? new Date(ts) : new Date(ts);
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}