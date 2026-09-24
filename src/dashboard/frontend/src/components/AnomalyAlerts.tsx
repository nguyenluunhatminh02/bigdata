import { useState, useCallback } from 'react';
import type { Anomaly } from '../types';
import ChartCard from './charts/ChartCard';

interface AnomalyAlertsProps {
  alerts: Anomaly[];
}

const MAX_VISIBLE = 5;

/**
 * Anomaly readout — flat rows: small danger dot + message + z/time mono.
 * No colored pill borders; color is a supporting mark only.
 * Dismissal is per-list-poll, not permanent (F4): a dismissed alert stays
 * hidden only until the underlying deviation clears.
 */
export default function AnomalyAlerts({ alerts }: AnomalyAlertsProps) {
  const [cleared, setCleared] = useState(false);
  const visible = cleared ? [] : alerts.slice(0, MAX_VISIBLE);

  const dismiss = useCallback(() => setCleared(true), []);

  return (
    <ChartCard title="Anomaly Alerts" subtitle={visible.length === 0 ? 'Chưa có bất thường' : 'Bất thường gần nhất'}>
      <div className="chart-wrapper anomaly-list" role="status" aria-live="polite">
        {visible.length === 0 ? (
          <div className="empty-state">No anomalies detected</div>
        ) : (
          visible.map((a, i) => (
            <div key={`${a.message}-${a.type}-${i}`} className="alert-chip">
              <span className="chip-dot" aria-hidden />
              <strong>{a.message}</strong>
              <span className="chip-meta mono">
                z={a.zscore.toFixed(2)} · {a.timestamp.slice(11, 19)}
              </span>
            </div>
          ))
        )}

        {cleared === false && alerts.length > 0 && (
          <button onClick={dismiss} className="alert-clear" type="button">
            Xoá
          </button>
        )}
      </div>
    </ChartCard>
  );
}
