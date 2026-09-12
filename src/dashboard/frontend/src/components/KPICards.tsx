import { tokens } from '../theme/tokens';
import type { Stats } from '../types';

interface KPICardsProps {
  stats: Stats;
}

/**
 * KPI stat cards. Values are 28px/700 tabular-nums so digits line up; positive &
 * negative show their share of the total instead of raw counts (counts live in
 * the donut). Anomaly accent is a mark only, never a series color.
 */
export default function KPICards({ stats }: KPICardsProps) {
  const t = tokens; const c = t.colors;
  const n: React.CSSProperties = {
    fontSize: t.font.size.kpiValue,
    fontWeight: t.font.weight.kpiValue,
    fontVariantNumeric: t.font.numericVariant as 'tabular-nums',
    color: c.text.ink,
  };
  const label: React.CSSProperties = {
    fontSize: t.font.size.body,
    color: c.text.muted,
    marginTop: 4,
    textTransform: 'uppercase',
    letterSpacing: 1,
  };
  const card: React.CSSProperties = {
    background: c.surface.panel,
    border: `1px solid ${c.surface.cardBorder}`,
    borderRadius: t.layout.cardRadius,
    padding: t.layout.cardPadding,
    textAlign: 'center' as const,
  };

  const total = stats.total;
  const pct = (v: number) => (total > 0 ? `${((v / total) * 100).toFixed(1)}%` : '—');

  return (
    <div className="kpi-row">
      <div className="kpi-card" style={card}>
        <div style={{ ...label, fontSize: t.font.size.caption }}>Total</div>
        <div style={n}>{total > 0 ? total.toLocaleString() : '—'}</div>
      </div>
      <div className="kpi-card" style={card}>
        <div style={label}>Positive</div>
        <div style={{ ...n, color: c.sentiment.positive }}>{total > 0 ? stats.positive.toLocaleString() : '—'}</div>
        <div style={{ fontSize: t.font.size.body, color: c.sentiment.positive, marginTop: 2 }}>{pct(stats.positive)}</div>
      </div>
      <div className="kpi-card" style={card}>
        <div style={label}>Negative</div>
        <div style={{ ...n, color: c.sentiment.negative }}>{total > 0 ? stats.negative.toLocaleString() : '—'}</div>
        <div style={{ fontSize: t.font.size.body, color: c.sentiment.negative, marginTop: 2 }}>{pct(stats.negative)}</div>
      </div>
      <div className="kpi-card" style={card}>
        <div style={label}>Neutral</div>
        <div style={{ ...n, color: c.sentiment.neutral }}>{total > 0 ? stats.neutral.toLocaleString() : '—'}</div>
        <div style={{ fontSize: t.font.size.body, color: c.sentiment.neutral, marginTop: 2 }}>{pct(stats.neutral)}</div>
      </div>
      <div className="kpi-card" style={card}>
        <div style={label}>Avg Score</div>
        <div style={n}>{total > 0 ? stats.avg_score.toFixed(2) : '—'}</div>
        <div style={{ fontSize: t.font.size.caption, color: c.text.muted, marginTop: 2 }}>
          range −1 … +1
        </div>
      </div>
    </div>
  );
}
