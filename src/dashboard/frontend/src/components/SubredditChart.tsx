import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from 'recharts';
import type { Comment, SentimentLabel } from '../types';

const COLORS: Record<SentimentLabel, string> = {
  POSITIVE: '#4ade80',
  NEGATIVE: '#f87171',
  NEUTRAL: '#94a3b8',
};

interface SubredditChartProps {
  comments: Comment[];
}

export default function SubredditChart({ comments }: SubredditChartProps) {
  const subData: Record<string, Record<SentimentLabel, number>> = {};

  for (const c of comments) {
    const sub = c.subreddit || 'unknown';
    if (!subData[sub]) {
      subData[sub] = { POSITIVE: 0, NEGATIVE: 0, NEUTRAL: 0 };
    }
    subData[sub][c.sentiment_label]++;
  }

  const chartData = Object.entries(subData)
    .map(([sub, counts]) => ({
      subreddit: sub,
      ...counts,
    }))
    .sort((a, b) => {
      const totalA = a.POSITIVE + a.NEGATIVE + a.NEUTRAL;
      const totalB = b.POSITIVE + b.NEGATIVE + b.NEUTRAL;
      return totalB - totalA;
    });

  if (chartData.length === 0) {
    return (
      <div className="chart-card">
        <h3>Sentiment by Source</h3>
        <div className="chart-wrapper" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
          Waiting for data...
        </div>
      </div>
    );
  }

  return (
    <div className="chart-card">
      <h3>Sentiment by Source</h3>
      <div className="chart-wrapper">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey="subreddit" tick={{ fill: '#94a3b8', fontSize: 10 }} />
            <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} />
            <Tooltip
              contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }}
            />
            <Legend wrapperStyle={{ color: '#94a3b8', fontSize: 12 }} />
            <Bar dataKey="POSITIVE" stackId="a" fill={COLORS.POSITIVE} />
            <Bar dataKey="NEGATIVE" stackId="a" fill={COLORS.NEGATIVE} />
            <Bar dataKey="NEUTRAL" stackId="a" fill={COLORS.NEUTRAL} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
