import { useState } from 'react';
import type { Comment } from '../types';

interface CommentsFeedProps {
  comments: Comment[];
  total: number;
}

/**
 * Full-comment wall: all analyzed comments (not just the WS window).
 * Renders the complete list, with a "load all" toggle once past 30 rows.
 */
export default function CommentsFeed({ comments, total }: CommentsFeedProps) {
  const [expanded, setExpanded] = useState(false);
  const shown = expanded ? comments : comments.slice(0, 30);

  if (comments.length === 0) {
    return (
      <div className="comments-card feed-card">
        <h3>
          All Comments <span className="comment-count">({total || 0})</span>
        </h3>
        <div className="feed-body">
          <div className="empty-state">Waiting for data...</div>
        </div>
      </div>
    );
  }

  return (
    <div className="comments-card feed-card">
      <h3>
        All Comments{' '}
        <span className="comment-count">
          ({comments.length}
          {total > comments.length ? ` / ${total}` : ''})
        </span>
      </h3>
      <div className="feed-body">
        {shown.map((c, i) => {
          const body =
            (c.body || '').length > 90 ? c.body.slice(0, 90) + '...' : c.body || '';
          const tag =
            c.sentiment_label === 'POSITIVE'
              ? 'pos'
              : c.sentiment_label === 'NEGATIVE'
                ? 'neg'
                : 'neu';
          const depth = c.depth ?? 0;
          return (
            <div
              key={i}
              className={`comment-item${depth > 0 ? ' comment-item--child' : ''}`}
              style={{ ['--depth' as string]: Math.min(depth, 8) }}
            >
              <span className={`tag ${tag}`}>{c.sentiment_label}</span>
              {typeof c.score === 'number' && (
                <span className="comment-score mono" title="Điểm Reddit">
                  {c.score > 0 ? `+${c.score}` : c.score}
                </span>
              )}
              <span className="author">{c.author || '?'}</span>
              {typeof c.source === 'string' && c.source.startsWith('http') && (
                <a
                  className="comment-source"
                  href={c.source}
                  target="_blank"
                  rel="noreferrer"
                  title={c.source}
                >
                  ↗
                </a>
              )}
              <span className="text">{body}</span>
            </div>
          );
        })}
      </div>
      {comments.length > 30 && (
        <button
          className="feed-toggle"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          type="button"
        >
          {expanded ? 'Thu gọn' : `Xem tất cả ${comments.length}`}
        </button>
      )}
    </div>
  );
}
