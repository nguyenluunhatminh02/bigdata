import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useMemo } from 'react';
import type { CSSProperties } from 'react';
import { tokens } from '../../theme/tokens';
import ChartCard, { tooltipStyle } from './ChartCard';
import type { Comment, SentimentLabel } from '../../types';

type SourceBreakdown = { total: number; POSITIVE?: number; NEGATIVE?: number; NEUTRAL?: number };

interface SubredditChartProps {
  comments: Comment[];
  /**
   * Range-aware per-source sentiment map (Phase 39). When present, drives the
   * chart from the /api/stats aggregation (full corpus over the selected
   * window — youtube + hackernews + crawl_*), falling back to the comments
   * slice only when stats haven't loaded yet.
   */
  sources?: Record<string, SourceBreakdown>;
}

const SENTIMENT_KEYS: SentimentLabel[] = ['POSITIVE', 'NEGATIVE', 'NEUTRAL'];

/**
 * Stacked bar of sentiment per source (subreddit). Shows the same 3 sentiment
 * colors as everywhere else so the dashboard is one system.
 */
export default function SubredditChart({ comments, sources }: SubredditChartProps) {
  const c = tokens.colors;

  const labelColor: Record<SentimentLabel, string> = {
    POSITIVE: c.sentiment.positive,
    NEGATIVE: c.sentiment.negative,
    NEUTRAL: c.sentiment.neutral,
  };

  // F10/F14: prefer the range-aware per-source aggregate when present and
  // memoize the fallback derivation so a WS tick doesn't re-aggregate the
  // whole comment window every second.
  const chartData = useMemo(
    () =>
      (sources
        ? Object.entries(sources).map(([subreddit, s]) => ({
            subreddit,
            POSITIVE: s.POSITIVE ?? 0,
            NEGATIVE: s.NEGATIVE ?? 0,
            NEUTRAL: s.NEUTRAL ?? 0,
          }))
        : (() => {
            const subData: Record<string, Record<SentimentLabel, number>> = {};
            for (const cm of comments) {
              const sub = cm.subreddit || 'unknown';
              if (!subData[sub]) {
                subData[sub] = { POSITIVE: 0, NEGATIVE: 0, NEUTRAL: 0 };
              }
              subData[sub][cm.sentiment_label] = (subData[sub][cm.sentiment_label] || 0) + 1;
            }
            return Object.entries(subData).map(([subreddit, counts]) => ({ subreddit, ...counts }));
          })())
        .sort(
          (a, b) =>
            b.POSITIVE + b.NEGATIVE + b.NEUTRAL - (a.POSITIVE + a.NEGATIVE + a.NEUTRAL),
        ),
    [sources, comments],
  );

  return (
    <ChartCard title="Sentiment by Source" subtitle="Cảm xúc theo từng nguồn dữ liệu">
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
                dataKey="subreddit"
                tickLine={false}
                axisLine={{ stroke: c.surface.gridline }}
                tick={{ fill: c.text.axisTick, fontSize: tokens.font.size.axisTick }}
                interval={0}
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
                cursor={{ fill: 'rgba(148,163,184,0.08)' }}
              />
              <Legend
                verticalAlign="bottom"
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: tokens.font.size.legend, color: c.text.secondary }}
              />
              {SENTIMENT_KEYS.map((key) => (
                <Bar
                  key={key}
                  dataKey={key}
                  stackId="a"
                  fill={labelColor[key]}
                  maxBarSize={40}
                  radius={key === 'NEUTRAL' ? [6, 6, 0, 0] : [0, 0, 0, 0]}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </ChartCard>
  );
}