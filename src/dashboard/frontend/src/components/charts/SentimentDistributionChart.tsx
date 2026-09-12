import { Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts';
import type { CSSProperties } from 'react';
import { tokens } from '../../theme/tokens';
import ChartCard, { tooltipStyle } from './ChartCard';
import type { Stats } from '../../types';

interface SentimentDistributionChartProps {
  stats: Stats;
}

/**
 * Donut with the total in the center — the only donut that earns its keep:
 * exactly 3 segments where the total is the point being made.
 */
export default function SentimentDistributionChart({ stats }: SentimentDistributionChartProps) {
  const c = tokens.colors;
  const total = stats.positive + stats.negative + stats.neutral;

  const rows = [
    { name: 'Positive', value: stats.positive, fill: c.sentiment.positive },
    { name: 'Neutral', value: stats.neutral, fill: c.sentiment.neutral },
    { name: 'Negative', value: stats.negative, fill: c.sentiment.negative },
  ];

  return (
    <ChartCard title="Sentiment Distribution" subtitle="Tỷ lệ cảm xúc trên tổng mentions">
      <div className="chart-wrapper" style={{ height: tokens.layout.chartHeight, position: 'relative' }}>
        {total === 0 ? (
          <div
            style={{
              height: '100%',
              display: 'grid',
              placeItems: 'center',
              color: c.text.muted,
              fontSize: tokens.font.size.body,
            }}
          >
            Waiting for data...
          </div>
        ) : (
          <>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={rows}
                  dataKey="value"
                  nameKey="name"
                  innerRadius="62%"
                  outerRadius="84%"
                  paddingAngle={2}
                  cornerRadius={6}
                  stroke="none"
                  isAnimationActive={false}
                >
                  {rows.map((row, i) => (
                    <Cell key={i} fill={row.fill} />
                  ))}
                </Pie>
                <Tooltip
                  contentStyle={tooltipStyle as CSSProperties}
                  formatter={(value: number | string, name: string) => {
                    const v = Number(value);
                    return [`${((v / total) * 100).toFixed(1)}% · ${v.toLocaleString()}`, name];
                  }}
                />
                <Legend
                  verticalAlign="bottom"
                  iconType="circle"
                  iconSize={8}
                  wrapperStyle={{ fontSize: tokens.font.size.legend, color: c.text.secondary }}
                />
              </PieChart>
            </ResponsiveContainer>

            {/* Center total — the point of the donut */}
            <div
              style={{
                position: 'absolute',
                inset: 0,
                display: 'grid',
                placeItems: 'center',
                pointerEvents: 'none',
                // Slightly above the geometric center so the legend below doesn't collide
                paddingBottom: 28,
              }}
            >
              <div style={{ textAlign: 'center' }}>
                <div
                  style={{
                    fontSize: tokens.font.size.kpiValue,
                    fontWeight: tokens.font.weight.kpiValue,
                    fontVariantNumeric: tokens.font.numericVariant as 'tabular-nums',
                    color: c.text.ink,
                    lineHeight: 1.1,
                  }}
                >
                  {total.toLocaleString()}
                </div>
                <div style={{ fontSize: tokens.font.size.caption, color: c.text.muted, marginTop: 2 }}>
                  total mentions
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </ChartCard>
  );
}