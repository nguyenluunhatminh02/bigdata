import { useState, useCallback } from 'react';
import { apiFetch } from '../auth';

interface AnalyzeComment {
  text: string;
  label: string;
  score: number;
  lang?: string;
}

interface AnalyzeResult {
  video?: { id?: string; url?: string; fetched?: number } | null;
  analyzed: number;
  total: number;
  summary?: { positive: number; negative: number; neutral: number };
  error?: string;
  comments?: AnalyzeComment[];
}

/**
 * Source-analyzer bar: paste a YouTube link or raw text → POST /api/analyze →
 * dashboard refreshes. Reddit is DISABLED (2026-09-24): Reddit blocks this
 * host's IP for .json and serves a captcha to browsers; no Reddit API key is
 * configured (REDDIT_CLIENT_ID/SECRET commented in .env). A reddit URL pasted
 * in is rejected in the UI before hitting the analyzer.
 */
const COUNT_OPTIONS = [300, 500, 1000];

const analyzeUrl = import.meta.env.VITE_NLP_API_URL || '/api/analyze';
// Disabled source — kept in one place so re-enabling = one flag + placeholder.
const REDDIT_DISABLED = true;

export function YouTubeAnalyzer() {
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AnalyzeResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [maxComments, setMaxComments] = useState<number>(300);
  // F12: last ~10 runs kept so the breakdown survives a re-analyze.
  const [history, setHistory] = useState<AnalyzeResult[]>([]);
  const [showBreakdown, setShowBreakdown] = useState(false);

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
      setHistory((prev) => [json, ...prev].slice(0, 10));
      setShowBreakdown(false);
    } catch (e) {
      setErr((e as Error).message || 'Network error');
    } finally {
      setLoading(false);
    }
  }, []);

  const isUrl = /youtu\.?be|youtube\.com|^https?:\/\//i.test(input.trim());
  const isRedditUrl = /reddit\.com/i.test(input.trim());
  const redditBlocked = REDDIT_DISABLED && isRedditUrl;

  const submit = useCallback(() => {
    if (!input.trim()) return;
    if (redditBlocked) {
      // Reddit is disabled server-side too (IP-blocked, no API key) — the
      // analyzer would only return the 502 honest error. Reject here with a
      // clear message instead of a confusing "Analysis failed".
      setErr('Reddit hiện bị tắt: host này bị Reddit chặn (.json 403) và chưa có REDDIT_CLIENT_ID/SECRET. Chỉ hỗ trợ YouTube.');
      return;
    }
    const base = isUrl ? { url: input.trim() } : { text: input.trim() };
    analyze({ ...base, max_comments: maxComments });
  }, [analyze, input, isUrl, redditBlocked, maxComments]);

  const labelClass = (label: string) =>
    label === 'POSITIVE' ? 'sum-pos' : label === 'NEGATIVE' ? 'sum-neg' : 'sum-neu';

  return (
    <div className={`yt-analyzer ${err ? 'yt-error' : ''}`} aria-label="Trình phân tích nguồn">
      <div className="yt-row">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && input.trim() && submit()}
          placeholder="https://www.youtube.com/… → Enter (hoặc dán text để phân tích)"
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

      {err && <div className="yt-error-msg" role="alert">{err}</div>}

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
          {Array.isArray(result.comments) && result.comments.length > 0 && (
            <button
              type="button"
              className="yt-breakdown-toggle"
              onClick={() => setShowBreakdown((v) => !v)}
              aria-expanded={showBreakdown}
            >
              {showBreakdown ? 'Ẩn chi tiết' : 'Chi tiết từng comment'}
            </button>
          )}
        </div>
      )}

      {!err && showBreakdown && result?.comments && result.comments.length > 0 && (
        <ul className="yt-breakdown" aria-label="Chi tiết từng comment">
          {result.comments.slice(0, 500).map((cm, i) => (
            <li key={`${cm.label}-${i}`} className="yt-breakdown-item">
              <span className={`tag ${labelClass(cm.label)}`}>{cm.label}</span>
              <span className="yt-breakdown-score mono">{cm.score.toFixed(2)}</span>
              <span className="yt-breakdown-text">{cm.text}</span>
            </li>
          ))}
        </ul>
      )}

      {history.length > 1 && (
        <details className="yt-history" open={false}>
          <summary>Lịch sử phân tích ({history.length})</summary>
          <ul>
            {history.map((h, i) => (
              <li key={i} className="yt-history-item">
                <span className="yt-summary">
                  <span className="sum-pos">{h.summary?.positive ?? 0} pos</span>
                  {' · '}
                  <span className="sum-neu">{h.summary?.neutral ?? 0} neu</span>
                  {' · '}
                  <span className="sum-neg">{h.summary?.negative ?? 0} neg</span>
                </span>
                <span className="yt-count">— {h.analyzed} comments phân tích</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
