import { useState } from 'react';
import { tokens } from '../theme/tokens';
import type { Anomaly } from '../types';
import ChartCard from './charts/ChartCard';

interface AnomalyAlertsProps {
  alerts: Anomaly[];
}

const MAX_VISIBLE = 5;

/**
 * Anomaly chips: icon + message + trigger values + time. Color is a supporting
 * mark only — the icon+text carry meaning so it's never color-alone.
 */
export default function AnomalyAlerts({ alerts }: AnomalyAlertsProps) {
  const c = tokens.colors;
  const [cleared, setCleared] = useState(false);
  const visible = cleared ? [] : alerts.slice(0, MAX_VISIBLE);

  return (
    <ChartCard
      title="Anomaly Alerts"
      subtitle={visible.length === 0 ? 'Chưa có bất thường' : 'Bất thường gần nhất'}
    >
      <div
        className="chart-wrapper"
        role="status"
        aria-live="polite"
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          minHeight: 40,
          alignItems: 'flex-start',
        }}
      >
        {visible.length === 0 ? (
          <div style={{ color: c.text.muted, fontSize: tokens.font.size.body }}>No anomalies detected</div>
        ) : (
          visible.map((a, i) => (
            <div
              key={`${a.timestamp}-${i}`}
              className="alert-chip"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 8,
                background: 'rgba(250,77,86,0.12)',
                border: `1px solid ${c.accents.anomaly}`,
                borderRadius: 8,
                padding: '4px 10px',
                fontSize: tokens.font.size.body,
                color: c.text.ink,
              }}
            >
              <span style={{ color: c.accents.anomaly, fontSize: tokens.font.size.body }} aria-hidden>
                ⚠
              </span>
              <strong style={{ fontWeight: 600 }}>{a.message}</strong>
              <span style={{ fontSize: tokens.font.size.caption, color: c.text.muted }}>
                z={a.zscore.toFixed(2)} · {a.timestamp.slice(11, 19)}
              </span>
            </div>
          ))
        )}

        {cleared === false && alerts.length > 0 && (
          <button
            onClick={() => setCleared(true)}
            className="alert-clear"
            style={{
              background: 'transparent',
              border: 'none',
              color: c.text.muted,
              fontSize: tokens.font.size.caption,
              cursor: 'pointer',
              textDecoration: 'underline',
              padding: 0,
            }}
          >
            Xoá
          </button>
        )}
      </div>
    </ChartCard>
  );
}