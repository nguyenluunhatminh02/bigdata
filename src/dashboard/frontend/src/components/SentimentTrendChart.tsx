import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';

interface TrendPoint {
  time: string;
  positive: number;
  negative: number;
  neutral: number;
}

interface SentimentTrendChartProps {
  data: TrendPoint[];
}

export default function SentimentTrendChart({ data }: SentimentTrendChartProps) {
  if (data.length === 0) {
    return (
      <div className="chart-card">
        <h3>Sentiment Trend (last 60s)</h3>
        <div className="chart-wrapper" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b' }}>
          Waiting for data...
        </div>
      </div>
    );
  }

  return (
    <div className="chart-card">
      <h3>Sentiment Trend (last 60s)</h3>
      <div className="chart-wrapper">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey="time" hide />
            <YAxis domain={[0, 100]} tick={{ fill: '#94a3b8', fontSize: 11 }} />
            <Tooltip
              contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 8, color: '#e2e8f0' }}
            />
            <Legend wrapperStyle={{ color: '#94a3b8', fontSize: 12 }} />
            <Line
              type="monotone"
              dataKey="positive"
              stroke="#4ade80"
              strokeWidth={2}
              dot={false}
              fill="rgba(74,222,128,0.1)"
            />
            <Line
              type="monotone"
              dataKey="negative"
              stroke="#f87171"
              strokeWidth={2}
              dot={false}
              fill="rgba(248,113,113,0.1)"
            />
            <Line
              type="monotone"
              dataKey="neutral"
              stroke="#94a3b8"
              strokeWidth={2}
              dot={false}
              fill="rgba(148,163,184,0.1)"
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
