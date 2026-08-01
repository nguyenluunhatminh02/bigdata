import type { Stats } from '../types';

interface KPICardsProps {
  stats: Stats;
}

export default function KPICards({ stats }: KPICardsProps) {
  const pctPos = stats.total > 0 ? ((stats.positive / stats.total) * 100).toFixed(1) : '0.0';
  const pctNeg = stats.total > 0 ? ((stats.negative / stats.total) * 100).toFixed(1) : '0.0';
  const pctNeu = stats.total > 0 ? ((stats.neutral / stats.total) * 100).toFixed(1) : '0.0';

  return (
    <div className="kpi-row">
      <div className="kpi-card">
        <div className="value">{stats.total}</div>
        <div className="label">Total (1m)</div>
      </div>
      <div className="kpi-card">
        <div className="value" style={{ color: '#4ade80' }}>{stats.positive}</div>
        <div className="label">Positive</div>
        <div className="delta pos">{pctPos}%</div>
      </div>
      <div className="kpi-card">
        <div className="value" style={{ color: '#f87171' }}>{stats.negative}</div>
        <div className="label">Negative</div>
        <div className="delta neg">{pctNeg}%</div>
      </div>
      <div className="kpi-card">
        <div className="value" style={{ color: '#94a3b8' }}>{stats.neutral}</div>
        <div className="label">Neutral</div>
        <div className="delta neu">{pctNeu}%</div>
      </div>
      <div className="kpi-card">
        <div className="value">{stats.avg_score.toFixed(4)}</div>
        <div className="label">Avg Sentiment</div>
      </div>
    </div>
  );
}
