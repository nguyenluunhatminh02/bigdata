import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { CSSProperties } from 'react';
import { tokens } from '../../theme/tokens';
import ChartCard, { tooltipStyle } from './ChartCard';

interface TrendPoint {
  time: string;
  positive: number;
  negative: number;
  neutral: number;
}

interface SentimentTrendChartProps {
  data: TrendPoint[];
}

/** Series order = render order; each is its own % share (0–100), not stacked. */
const LINE_KEYS = [
  { key: 'positive', label: 'Positive' as const, color: '#2dd4a0' },
  { key: 'neutral', label: 'Neutral' as const, color: '#94a3b8' },
  { key: 'negative', label: 'Negative' as const, color: '#f87171' },
];

/**
 * Sentiment share over time as 3 overlaid smooth lines (0–100%).
 *
 * Previous version was a 100% stacked gradient area: when one sentiment
 * dominates, the mid/top bands (neutral, negative) collapse to ribbons and the
 * gradient fade blurred the boundaries — hard to read. Plain overlaid lines
 * keep the %-share story but each series reads independently. Animation off:
 * the ~2s WS feed re-renders constantly and would flicker if we re-animated.
 */
export default function SentimentTrendChart({ data }: SentimentTrendChartProps) {
  const c = tokens.colors;

  return (
    <ChartCard title="Sentiment Trend" subtitle="Phân bố % cảm xúc theo thời gian (60s)">
      <div className="chart-wrapper" style={{ height: tokens.layout.trendChartHeight }}>
        {data.length === 0 ? (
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
            <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              {/* Solid hairline grid, horizontal only — no chartjunk */}
              <CartesianGrid vertical={false} stroke={c.surface.gridline} />

              <XAxis
                dataKey="time"
                tickLine={false}
                axisLine={{ stroke: c.surface.gridline }}
                tick={{ fill: c.text.axisTick, fontSize: tokens.font.size.axisTick }}
                interval="preserveStartEnd"
                minTickGap={24}
              />
              <YAxis
                domain={[0, 100]}
                ticks={[0, 25, 50, 75, 100]}
                tickFormatter={(v: number) => `${v}%`}
                tickLine={false}
                axisLine={false}
                width={44}
                tick={{ fill: c.text.axisTick, fontSize: tokens.font.size.axisTick }}
              />

              <Tooltip
                contentStyle={tooltipStyle as CSSProperties}
                formatter={(value: number | string, name: string) => [
                  `${Number(value).toFixed(1)}%`,
                  name,
                ]}
                cursor={{ stroke: c.focus.ring, strokeWidth: 1, strokeDasharray: '4 4' }}
              />
              <Legend
                verticalAlign="top"
                align="right"
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: tokens.font.size.legend, color: c.text.secondary }}
              />

              {LINE_KEYS.map((l) => (
                <Line
                  key={l.key}
                  type="monotone"
                  dataKey={l.key}
                  name={l.label}
                  stroke={l.color}
                  strokeWidth={2.5}
                  dot={false}
                  activeDot={{ r: 3, strokeWidth: 0, fill: c.focus.ring }}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
    </ChartCard>
  );
}
