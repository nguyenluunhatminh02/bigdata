import { useState, useRef, useCallback, useEffect } from 'react';
import type { ReactNode } from 'react';
import type { TimeRange } from '../types';
import { TIME_RANGE_LABELS } from '../types';

interface HeaderProps {
  isConnected: boolean;
  lastUpdate: string | null;
  /** REST load timestamp — shown instead of the WS tick when fresher. */
  restLastUpdate?: string | null;
  timeRange: TimeRange;
  onTimeRangeChange: (range: TimeRange) => void;
  sentimentFilter: string[];
  onSentimentFilterChange: (labels: string[]) => void;
  searchKeyword: string;
  onSearch: (keyword: string) => void;
  crawlBar?: ReactNode;
  /** Xóa toàn bộ dữ liệu comment khỏi ES index. */
  onClear?: () => void;
  /** Đang có request Clear chạy (disable nút + confirm). */
  clearBusy?: boolean;
  /** Manual refresh of every range-aware REST dataset (F11). */
  onRefresh?: () => void;
}

const SEG_CLASS: Record<string, string> = {
  POSITIVE: 'on-pos',
  NEGATIVE: 'on-neg',
  NEUTRAL: 'on-neu',
};

export default function Header({
  isConnected,
  lastUpdate,
  restLastUpdate,
  timeRange,
  onTimeRangeChange,
  sentimentFilter,
  onSentimentFilterChange,
  searchKeyword,
  onSearch,
  crawlBar,
  onClear,
  clearBusy,
  onRefresh,
}: HeaderProps) {
  const [input, setInput] = useState(searchKeyword);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const [confirming, setConfirming] = useState(false);
  const confirmTimer = useRef<ReturnType<typeof setTimeout>>();

  // F10: when the search keyword is cleared or reset externally (Clear /
  // debounce cancel), the input must follow — otherwise the ✕ shows nothing.
  useEffect(() => {
    setInput(searchKeyword);
  }, [searchKeyword]);

  const handleChange = useCallback((value: string) => {
    setInput(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => onSearch(value), 400);
  }, [onSearch]);

  const handleClearSearch = useCallback(() => {
    setInput('');
    clearTimeout(timer.current);
    onSearch('');
  }, [onSearch]);

  const toggleSentiment = (label: string) => {
    if (sentimentFilter.includes(label)) {
      const next = sentimentFilter.filter((l) => l !== label);
      onSentimentFilterChange(next.length === 0 ? ['POSITIVE', 'NEGATIVE', 'NEUTRAL'] : next);
    } else {
      onSentimentFilterChange([...sentimentFilter, label]);
    }
  };

  const handleClearClick = () => {
    clearTimeout(confirmTimer.current);
    if (!confirming) {
      setConfirming(true);
      confirmTimer.current = setTimeout(() => setConfirming(false), 4000);
      return;
    }
    setConfirming(false);
    onClear?.();
  };

  return (
    <header className="header">
      <h1>
        Real-Time Sentiment <span className="mono">Monitor</span>
      </h1>
      <div className="controls">
        <div className="search-box">
          <input
            type="text"
            placeholder="Tìm kiếm keyword..."
            value={input}
            onChange={(e) => handleChange(e.target.value)}
            aria-label="Search keyword"
          />
          {input && (
            <button
              type="button"
              className="search-clear"
              onClick={handleClearSearch}
              aria-label="Xóa tìm kiếm"
              title="Xóa tìm kiếm"
            >
              ✕
            </button>
          )}
        </div>

        <div className="segment" role="group" aria-label="Lọc theo cảm xúc">
          {['POSITIVE', 'NEGATIVE', 'NEUTRAL'].map((label) => (
            <button
              key={label}
              type="button"
              onClick={() => toggleSentiment(label)}
              className={sentimentFilter.includes(label) ? SEG_CLASS[label] : undefined}
              aria-pressed={sentimentFilter.includes(label)}
            >
              {label}
            </button>
          ))}
        </div>

        <select value={timeRange} onChange={(e) => onTimeRangeChange(e.target.value as TimeRange)} aria-label="Khoảng thời gian">
          {Object.entries(TIME_RANGE_LABELS).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>

        <span className="conn readout">
          <span className={`dot ${isConnected ? 'live' : 'down'}`} aria-hidden />
          {isConnected ? 'LIVE' : 'LOOKING'}
        </span>

        <span className="last-update" role="status">
          {restLastUpdate
            ? `REST @ ${restLastUpdate}`
            : lastUpdate
              ? `last ${lastUpdate}`
              : '—'}
        </span>

        {onRefresh && (
          <button
            type="button"
            className="refresh-btn"
            onClick={onRefresh}
            aria-label="Làm mới dữ liệu"
            title="Tải lại dữ liệu REST"
          >
            ↻
          </button>
        )}

        {onClear && (
          <button
            type="button"
            className={`clear-btn ${confirming ? 'confirm' : ''}`}
            onClick={handleClearClick}
            disabled={clearBusy}
            aria-label="Xóa toàn bộ dữ liệu"
            title="Xóa toàn bộ comment khỏi index"
          >
            {clearBusy ? 'Đang xóa…' : confirming ? 'Chắc chắn?' : 'Clear'}
          </button>
        )}

        {crawlBar}
      </div>
    </header>
  );
}
