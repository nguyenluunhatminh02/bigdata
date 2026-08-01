import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from 'recharts';

interface ScoreBucket {
  key: string;
  count: number;
}

interface ScoreDistributionChartProps {
  data: ScoreBucket[];
}

const LABELS: Record<string, string> = {
  very_neg: '-1.0 ~ -0.6',
  neg: '-0.6 ~ -0.2',
  slightly_neg: '-0.2 ~ -0.05',
  neutral: '-0.05 ~ 0.05',
  slightly_pos: '0.05 ~ 0.2',
  pos: '0.2 ~ 0.6',
  very_pos: '0.6 ~ 1.0',
};

const COLORS: Record<string, string> = {
  very_neg: '#7f1d1d',
  neg: '#f87171',
  slightly_neg: '#fca5a5',
  neutral: '#94a3b8',
  slightly_pos: '#86efac',
  pos: '#4ade80',
  very_pos: '#166534',
};

export default function ScoreDistributionChart({ data }: ScoreDistributionChartProps) {
  const chartData = data.map((d) => ({
    range: LABELS[d.key] || d.key,
    count: d.count,
    color: COLORS[d.key] || '#94a3b8',
  }));

  if (chartData.length === 0) {
    return (
      <div className="chart-card">
        <h3>Score Distribution</h3>
        <div className="chart-wrapper" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
          Waiting for data...
        </div>
      </div>
    );
  }

  return (
    <div className="chart-card">
      <h3>Score Distribution</h3>
      <div className="chart-wrapper">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey="range" tick={{ fill: '#94a3b8', fontSize: 9 }} tickMargin={4} />
            <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} />
            <Tooltip
              contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }}
            />
            <Bar dataKey="count" radius={[4, 4, 0, 0]}>
              {chartData.map((_, i) => (
                <Cell key={i} fill={chartData[i].color} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
