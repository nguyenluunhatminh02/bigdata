import { useState, useCallback } from 'react';

interface AnalyzeResult {
  video?: { id?: string; url?: string; fetched?: number } | null;
  analyzed: number;
  total: number;
  summary?: { positive: number; negative: number; neutral: number };
  error?: string;
  comments?: Array<{ text: string; label: string; score: number; lang?: string }>;
}

/**
 * Small demo component: paste a YouTube link (or any text) → POST /api/analyze
 * on the fake-ES analyzer port (cross-origin, CORS `*`) → dashboard refreshes
 * with the scored comments.
 */
const COUNT_OPTIONS = [300, 500, 1000];

export function YouTubeAnalyzer() {
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AnalyzeResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [maxComments, setMaxComments] = useState<number>(300);

  const analyze = useCallback(async (body: unknown) => {
    setLoading(true);
    setErr(null);
    setResult(null);
    try {
      const res = await fetch('http://localhost:9200/api/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const json: AnalyzeResult = await res.json().catch(() => ({}));
      if (!res.ok) {
        setErr(json.error || `HTTP ${res.status}`);
        return;
      }
      setResult(json);
    } catch (e) {
      setErr((e as Error).message || 'Network error');
    } finally {
      setLoading(false);
    }
  }, []);

  const isUrl = /youtu\.?be|youtube\.com|^https?:\/\//i.test(input.trim());

  const submit = useCallback(() => {
    if (!input.trim()) return;
    const base = isUrl ? { url: input.trim() } : { text: input.trim() };
    analyze({ ...base, max_comments: maxComments });
  }, [analyze, input, isUrl, maxComments]);

  return (
    <div className={`yt-analyzer ${err ? 'yt-error' : ''} ${result ? 'yt-has-result' : ''}`}>
      <div className="yt-row">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && input.trim() && submit()}
          placeholder="Paste YouTube link (hoặc đoạn text) → Enter để phân tích cảm xúc"
          aria-label="YouTube link or text"
        />
        <select
          className="yt-count-select"
          value={maxComments}
          onChange={(e) => setMaxComments(Number(e.target.value))}
          aria-label="Số comment tối đa"
          title="Số comment tối đa sẽ tải"
        >
          {COUNT_OPTIONS.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={loading || !input.trim()}
          onClick={submit}
        >
          {loading ? 'Đang phân tích…' : 'Phân tích'}
        </button>
      </div>
      {isUrl && input.trim() && (
        <div className="yt-hint">🔗 YouTube link — sẽ tải comment thật rồi chấm điểm</div>
      )}
      {err && <div className="yt-error-msg">⚠️ {err}</div>}
      {result && !err && (
        <div className="yt-result">
          {result.summary && (
            <span className="yt-summary">
              😊 {result.summary.positive} · 😐 {result.summary.neutral} · 😡 {result.summary.negative}
            </span>
          )}
          <span className="yt-count">({result.analyzed} comments → tổng {result.total})</span>
        </div>
      )}
    </div>
  );
}
