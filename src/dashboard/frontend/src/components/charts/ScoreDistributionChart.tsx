import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { CSSProperties } from 'react';
import { tokens } from '../../theme/tokens';
import ChartCard, { tooltipStyle } from './ChartCard';

export interface ScoreBucket {
  key: string;
  count: number;
}

interface ScoreDistributionChartProps {
  data: ScoreBucket[];
}

type RampKey = keyof typeof tokens.colors.scoreRamp;

/**
 * Score histogram. The /api/scores response is 4 fixed buckets with range keys;
 * colors come from a diverging ramp anchored at 0 (negative red, positive teal).
 * Unknown keys fall back to grey so the chart never breaks on a schema change.
 */
export default function ScoreDistributionChart({ data }: ScoreDistributionChartProps) {
  const c = tokens.colors;

  const chartData = data.map((d) => ({
    label: d.key,
    count: d.count,
    fill:
      d.key in c.scoreRamp ? c.scoreRamp[d.key as RampKey] : c.scoreFallback,
  }));

  return (
    <ChartCard title="Score Distribution" subtitle="Phân phối điểm sentiment (−1 … +1)">
      <div className="chart-wrapper" style={{ height: tokens.layout.chartHeight }}>
        {chartData.length === 0 ? (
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
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke={c.surface.gridline} />
              <XAxis
                dataKey="label"
                tickLine={false}
                axisLine={{ stroke: c.surface.gridline }}
                tick={{
                  fill: c.text.axisTick,
                  fontSize: tokens.font.size.axisTick,
                }}
                interval={0}
                tickMargin={8}
              />
              <YAxis
                tickFormatter={(v: number) =>
                  v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)
                }
                tickLine={false}
                axisLine={false}
                allowDecimals={false}
                width={40}
                tick={{ fill: c.text.axisTick, fontSize: tokens.font.size.axisTick }}
              />
              <Tooltip
                contentStyle={tooltipStyle as CSSProperties}
                formatter={(value: number | string) => [Number(value).toLocaleString(), 'comments']}
                cursor={{ fill: 'rgba(148,163,184,0.08)' }}
              />
              <Bar dataKey="count" radius={[6, 6, 0, 0]} maxBarSize={40} isAnimationActive={false}>
                {chartData.map((b, i) => (
                  <Cell key={b.label || i} fill={b.fill} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </ChartCard>
  );
}