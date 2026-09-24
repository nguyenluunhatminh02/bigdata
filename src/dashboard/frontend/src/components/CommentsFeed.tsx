import { useState, useCallback } from 'react';
import type { Comment } from '../types';

interface CommentsFeedProps {
  comments: Comment[];
  total: number;
  /** Distinct source options for the filter <select>. */
  sourceOptions: string[];
  sourceFilter: string;
  onSourceFilterChange: (source: string) => void;
  /** Paginated "Tải thêm" (F7) — the feed is no longer capped at 30. */
  onLoadMore: () => void;
  loadingMore: boolean;
  canLoadMore: boolean;
}

/** Stable per-row key — identity-based, not array index (F14). */
function rowKey(c: Comment): string {
  return `${c.author ?? ''}|${c.subreddit ?? ''}|${c.timestamp ?? ''}|${c.body.slice(0, 80)}`;
}

/** Show a relative or absolute time for the comment, whatever the doc has. */
function timeLabel(c: Comment): string {
  if (c.timestamp) {
    const d = new Date(c.timestamp);
    const valid = !Number.isNaN(d.getTime());
    if (valid) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  if (typeof c.raw_ts === 'number' || typeof c.created_utc === 'number') {
    const ms = (c.raw_ts ?? c.created_utc ?? 0) as number;
    if (ms > 0 && ms < 1e15) {
      const d = new Date(ms);
      if (!Number.isNaN(d.getTime())) {
        return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      }
    }
  }
  return '';
}

/**
 * Full-comment wall: all analyzed comments (not just the WS window).
 * Rendered with source/label filters from the header, a per-comment
 * timestamp + copy button, and paginated load-more.
 */
export default function CommentsFeed({
  comments,
  total,
  sourceOptions,
  sourceFilter,
  onSourceFilterChange,
  onLoadMore,
  loadingMore,
  canLoadMore,
}: CommentsFeedProps) {
  const [expanded, setExpanded] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const shown = expanded ? comments : comments.slice(0, 200);

  const copyText = useCallback(async (body: string, key: string) => {
    try {
      await navigator.clipboard.writeText(body);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((k) => (k === key ? null : k)), 1500);
    } catch {
      // Clipboard restricted (http / permissions) — ignore, button still shows.
    }
  }, []);

  if (comments.length === 0) {
    return (
      <section className="comments-card feed-card" aria-labelledby="feed-title">
        <h3 id="feed-title">
          Tất cả comment <span className="comment-count">({total || 0})</span>
        </h3>
        <div className="feed-body">
          <div className="empty-state">
            {sourceFilter === 'all' && total === 0
              ? 'Chưa có dữ liệu — chạy crawl để bắt đầu.'
              : 'Không có comment trong bộ lọc hiện tại'}
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="comments-card feed-card" aria-labelledby="feed-title">
      <div className="feed-head">
        <h3 id="feed-title">
          Tất cả comment{' '}
          <span className="comment-count">
            ({comments.length}
            {total > comments.length ? ` / ${total}` : ''})
          </span>
        </h3>
        {sourceOptions.length > 1 && (
          <label className="source-filter">
            Nguồn
            <select
              value={sourceFilter}
              onChange={(e) => onSourceFilterChange(e.target.value)}
              aria-label="Lọc theo nguồn"
            >
              <option value="all">Tất cả</option>
              {sourceOptions.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="feed-body" tabIndex={0} role="region" aria-label={`${comments.length} comment hiển thị`}>
        {shown.map((c) => {
          const key = rowKey(c);
          const body = (c.body || '').length > 90 ? c.body.slice(0, 90) + '...' : c.body || '';
          const tag =
            c.sentiment_label === 'POSITIVE'
              ? 'pos'
              : c.sentiment_label === 'NEGATIVE'
                ? 'neg'
                : 'neu';
          const depth = c.depth ?? 0;
          const source = c.source;
          const safeUrl =
            typeof source === 'string' &&
            /^https?:\/\//i.test(source)
              ? source.replace(/^http:\/\//i, 'https://')
              : null;
          return (
            <div
              key={key}
              className={`comment-item${depth > 0 ? ' comment-item--child' : ''}`}
              style={{ ['--depth' as string]: Math.min(depth, 8) }}
            >
              <span className={`tag ${tag}`}>{c.sentiment_label}</span>
              {typeof c.score === 'number' && (
                <span className="comment-score mono" title="Điểm Reddit">
                  {c.score > 0 ? `+${c.score}` : c.score}
                </span>
              )}
              <span className="author" aria-label={`người đăng ${c.author || 'không rõ'}`}>
                {c.author || '?'}
              </span>
              {safeUrl && (
                <a
                  className="comment-source"
                  href={safeUrl}
                  target="_blank"
                  rel="noreferrer"
                  title={source}
                  aria-label={`Mở bài viết gốc ${safeUrl}`}
                >
                  <span aria-hidden>↗</span>
                  <span className="sr-only">mở bài viết gốc</span>
                </a>
              )}
              {timeLabel(c) && (
                <span className="comment-time mono" title={c.timestamp || String(c.raw_ts ?? c.created_utc ?? '')}>
                  {timeLabel(c)}
                </span>
              )}
              <button
                type="button"
                className="copy-btn"
                onClick={() => copyText(c.body || '', key)}
                aria-label="Sao chép comment"
                title="Sao chép comment"
              >
                {copiedKey === key ? '✓' : '⧉'}
              </button>
              <span className="text">{body}</span>
            </div>
          );
        })}
        {comments.length > 200 && !expanded && (
          <button
            className="feed-toggle"
            onClick={() => setExpanded(true)}
            aria-expanded={false}
            type="button"
          >
            Hiển thị toàn bộ {comments.length} comment
          </button>
        )}
      </div>
      {canLoadMore && (
        <button className="feed-toggle" onClick={onLoadMore} disabled={loadingMore} type="button">
          {loadingMore ? 'Đang tải…' : `Tải thêm (đã hiện ${comments.length})`}
        </button>
      )}
    </section>
  );
}