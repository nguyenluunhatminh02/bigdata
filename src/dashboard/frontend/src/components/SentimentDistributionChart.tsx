import { PieChart, Pie, Cell, ResponsiveContainer, Legend, Tooltip } from 'recharts';
import type { Stats } from '../types';

interface SentimentDistributionChartProps {
  stats: Stats;
}

const COLORS = ['#4ade80', '#f87171', '#94a3b8'];

export default function SentimentDistributionChart({ stats }: SentimentDistributionChartProps) {
  const data = [
    { name: 'Positive', value: stats.positive },
    { name: 'Negative', value: stats.negative },
    { name: 'Neutral', value: stats.neutral },
  ];

  const total = stats.positive + stats.negative + stats.neutral;

  if (total === 0) {
    return (
      <div className="chart-card">
        <h3>Sentiment Distribution</h3>
        <div className="chart-wrapper" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
          Waiting for data...
        </div>
      </div>
    );
  }

  return (
    <div className="chart-card">
      <h3>Sentiment Distribution</h3>
      <div className="chart-wrapper">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={data}
              cx="50%"
              cy="50%"
              innerRadius={60}
              outerRadius={90}
              paddingAngle={2}
              dataKey="value"
            >
              {data.map((_, index) => (
                <Cell key={index} fill={COLORS[index]} />
              ))}
            </Pie>
            <Tooltip
              contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }}
              formatter={(value: number) => `${value} (${((value / total) * 100).toFixed(1)}%)`}
            />
            <Legend wrapperStyle={{ color: '#94a3b8', fontSize: 12 }} />
          </PieChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
