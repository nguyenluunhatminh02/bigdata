import type { Stats } from '../types';

interface KPICardsProps {
  stats: Stats;
}

/**
 * Readout strip — five flat mono cells divided by hairlines.
 * No cards, no emoji, no gradients. Values are monospaced + tabular.
 */
export default function KPICards({ stats }: KPICardsProps) {
  const total = stats.total;

  const cells: Array<{
    label: string;
    value: string;
    cls: string;
    sub?: string;
  }> = [];

  cells.push({
    label: 'TOTAL',
    value: stats.total.toLocaleString(),
    cls: 'is-total',
    sub: 'mentions trong cửa sổ',
  });
  cells.push({
    label: 'POSITIVE',
    value: `${((stats.positive / (total || 1)) * 100).toFixed(1)}%`,
    cls: 'is-pos',
    sub: `${stats.positive.toLocaleString()} mentions`,
  });
  cells.push({
    label: 'NEGATIVE',
    value: `${((stats.negative / (total || 1)) * 100).toFixed(1)}%`,
    cls: 'is-neg',
    sub: `${stats.negative.toLocaleString()} mentions`,
  });
  cells.push({
    label: 'NEUTRAL',
    value: `${((stats.neutral / (total || 1)) * 100).toFixed(1)}%`,
    cls: 'is-neu',
    sub: `${stats.neutral.toLocaleString()} mentions`,
  });
  cells.push({
    label: 'AVG SCORE',
    value: stats.avg_score.toFixed(2),
    cls: 'is-avg',
    sub: 'range −1 … +1',
  });

  return (
    <div className="kpi-row readout" role="group" aria-label="Thống kê tổng quan">
      {cells.map(({ label, value, cls, sub }) => (
        <div key={label} className="readout-cell">
          <div className="readout-label">{label}</div>
          <div className={`readout-value ${cls}`}>{value}</div>
          {sub && <div className="readout-sub">{sub}</div>}
        </div>
      ))}
    </div>
  );
}
