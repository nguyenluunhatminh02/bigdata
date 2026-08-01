import type { Anomaly } from '../types';

interface AnomalyAlertsProps {
  alerts: Anomaly[];
}

export default function AnomalyAlerts({ alerts }: AnomalyAlertsProps) {
  return (
    <div className="alerts-card">
      <h3>Anomaly Alerts</h3>
      {alerts.length === 0 ? (
        <div className="empty-state">No anomalies detected</div>
      ) : (
        alerts.map((a, i) => (
          <div key={i} className={`alert-item ${a.type}`}>
            <strong>{a.message}</strong>
            <span className="alert-time">
              ratio={a.neg_ratio.toFixed(3)}, z={a.zscore.toFixed(2)}
              {' @ '}
              {a.timestamp.slice(11, 19)}
            </span>
          </div>
        ))
      )}
    </div>
  );
}
