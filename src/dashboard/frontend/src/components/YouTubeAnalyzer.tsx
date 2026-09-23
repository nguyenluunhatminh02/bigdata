import { useState, useCallback } from 'react';
import { apiFetch } from '../auth';

interface AnalyzeResult {
  video?: { id?: string; url?: string; fetched?: number } | null;
  analyzed: number;
  total: number;
  summary?: { positive: number; negative: number; neutral: number };
  error?: string;
  comments?: Array<{ text: string; label: string; score: number; lang?: string }>;
}

/**
 * Source-analyzer bar: paste a YouTube link, Reddit thread link, or raw text
 * → POST /api/analyze (fake-ES analyzer port, CORS `*`) → dashboard refreshes.
 * Reddit branch lives server-side in demo_fake_es.py.
 */
const COUNT_OPTIONS = [300, 500, 1000];

const analyzeUrl = import.meta.env.VITE_NLP_API_URL || '/api/analyze';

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
      const res = await apiFetch(analyzeUrl, {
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

  const isUrl = /youtu\.?be|youtube\.com|reddit\.com|^https?:\/\//i.test(input.trim());

  const submit = useCallback(() => {
    if (!input.trim()) return;
    const base = isUrl ? { url: input.trim() } : { text: input.trim() };
    analyze({ ...base, max_comments: maxComments });
  }, [analyze, input, isUrl, maxComments]);

  return (
    <div className={`yt-analyzer ${err ? 'yt-error' : ''}`}>
      <div className="yt-row">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && input.trim() && submit()}
          placeholder="https://www.youtube.com/… hoặc https://www.reddit.com/r/…/comments/… → Enter"
          aria-label="Source link or text"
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
        <button type="button" disabled={loading || !input.trim()} onClick={submit}>
          {loading ? 'Analyzing…' : 'Phân tích'}
        </button>
      </div>

      {err && <div className="yt-error-msg">{err}</div>}

      {result && !err && (
        <div className="yt-result">
          {result.summary && (
            <span className="yt-summary">
              <span className="sum-pos">{result.summary.positive} pos</span>
              {' · '}
              <span className="sum-neu">{result.summary.neutral} neu</span>
              {' · '}
              <span className="sum-neg">{result.summary.negative} neg</span>
            </span>
          )}
          <span className="yt-count">
            {result.analyzed} comments → tổng {result.total}
            {result.video?.fetched ? ` (fetched ${result.video.fetched})` : ''}
          </span>
        </div>
      )}
    </div>
  );
}
