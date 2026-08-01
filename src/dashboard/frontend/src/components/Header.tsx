import { useState, useRef, useCallback } from 'react';
import type { TimeRange } from '../types';
import { TIME_RANGE_LABELS } from '../types';

interface HeaderProps {
  isConnected: boolean;
  lastUpdate: string | null;
  timeRange: TimeRange;
  onTimeRangeChange: (range: TimeRange) => void;
  sentimentFilter: string[];
  onSentimentFilterChange: (labels: string[]) => void;
  searchKeyword: string;
  onSearch: (keyword: string) => void;
}

export default function Header({
  isConnected,
  lastUpdate,
  timeRange,
  onTimeRangeChange,
  sentimentFilter,
  onSentimentFilterChange,
  searchKeyword,
  onSearch,
}: HeaderProps) {
  const [input, setInput] = useState(searchKeyword);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  const handleChange = useCallback((value: string) => {
    setInput(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => onSearch(value), 400);
  }, [onSearch]);

  const toggleSentiment = (label: string) => {
    if (sentimentFilter.includes(label)) {
      const next = sentimentFilter.filter((l) => l !== label);
      onSentimentFilterChange(next.length === 0 ? ['POSITIVE', 'NEGATIVE', 'NEUTRAL'] : next);
    } else {
      onSentimentFilterChange([...sentimentFilter, label]);
    }
  };

  return (
    <header className="header">
      <h1>Real-Time Sentiment Monitor</h1>
      <div className="controls">
        <input
          type="text"
          placeholder="Tìm kiếm keyword..."
          value={input}
          onChange={(e) => handleChange(e.target.value)}
          style={{
            background: '#1e293b',
            color: '#e2e8f0',
            border: '1px solid #334155',
            borderRadius: 8,
            padding: '8px 12px',
            fontSize: 13,
            outline: 'none',
            width: 200,
          }}
        />
        <div style={{ display: 'flex', gap: 6 }}>
          {['POSITIVE', 'NEGATIVE', 'NEUTRAL'].map((label) => (
            <button
              key={label}
              onClick={() => toggleSentiment(label)}
              style={{
                padding: '4px 10px',
                borderRadius: 6,
                border: `1px solid ${sentimentFilter.includes(label) ? '#60a5fa' : '#334155'}`,
                background: sentimentFilter.includes(label) ? '#1e3a5f' : 'transparent',
                color: sentimentFilter.includes(label) ? '#60a5fa' : '#94a3b8',
                cursor: 'pointer',
                fontSize: 12,
                fontWeight: 500,
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <select value={timeRange} onChange={(e) => onTimeRangeChange(e.target.value as TimeRange)}>
          {Object.entries(TIME_RANGE_LABELS).map(([key, label]) => (
            <option key={key} value={key}>{label}</option>
          ))}
        </select>
        <span className={`badge ${isConnected ? 'online' : 'offline'}`}>
          ● {isConnected ? 'Connected' : 'Disconnected'}
        </span>
        <span className="last-update">
          {lastUpdate ? `Last: ${lastUpdate}` : '—'}
        </span>
      </div>
    </header>
  );
}
