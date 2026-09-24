import type { Stats } from '../types';

interface KPICardsProps {
  stats: Stats;
  /** Previous poll's total for this range — renders Δ when it moved. */
  prevTotal?: number | null;
}

/**
 * Readout strip — five flat mono cells divided by hairlines.
 * No cards, no emoji, no gradients. Values are monospaced + tabular.
 * The TOTAL cell shows the delta vs the previous poll when it changed
 * (F18) — a live "this tick" cue next to the range-aware total.
 */
export default function KPICards({ stats, prevTotal }: KPICardsProps) {
  const total = stats.total;
  const delta =
    prevTotal === null || prevTotal === undefined ? null : total - prevTotal;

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
    sub:
      delta === null || delta === 0
        ? 'trong cửa sổ'
        : delta > 0
          ? `▲ +${delta} lần poll trước`
          : `▼ ${delta} lần poll trước`,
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