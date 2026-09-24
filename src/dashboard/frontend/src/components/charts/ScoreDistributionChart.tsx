import { useMemo } from 'react';

interface ScoreDistributionChartProps {
  /** Raw score-count buckets from /api/scores. */
  data: Array<{ key: string; count: number }>;
  /** Optional empty-state message when the corpus has zero analyzed docs. */
  emptyHint?: string;
}

/**
 * Horizontal score-band distribution. Sorted by band lower bound, with a
 * tooltip per bar. Reveals a plain "no data" state that is distinct from
 * the live "waiting for data" spinner other charts show.
 */
export default function ScoreDistributionChart({ data, emptyHint }: ScoreDistributionChartProps) {
  const source = useMemo(() => data ?? [], [data]);
  const max = Math.max(1, ...source.map((d) => d.count));

  if (source.length === 0) {
    return (
      <div className="chart-card score-chart">
        <h3>Điểm trung bình theo nhóm</h3>
        <div className="empty-hint">{emptyHint || 'Chưa có dữ liệu'}</div>
      </div>
    );
  }

  return (
    <div className="chart-card score-chart">
      <h3>Điểm trung bình theo nhóm</h3>
      <div className="bar-list" role="img" aria-label="Phân bố điểm trung bình theo nhóm">
        {source.map((d) => (
          <div key={d.key} className="score-bar-row">
            <span className="score-bar-label mono">{d.key}</span>
            <div className="score-bar-track" title={`${d.key}: ${d.count}`}>
              <div className="score-bar-fill" style={{ width: `${(d.count / max) * 100}%` }} />
            </div>
            <span className="score-bar-count mono">{d.count}</span>
          </div>
        ))}
      </div>
    </div>
  );
}