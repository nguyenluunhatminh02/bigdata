import type { Comment, SentimentLabel } from '../types';

interface CommentsTableProps {
  comments: Comment[];
  title?: string;
}

const TAG_CLASS: Record<SentimentLabel, string> = {
  POSITIVE: 'pos',
  NEGATIVE: 'neg',
  NEUTRAL: 'neu',
};

const MAX_TEXT = 70;

/** Stable per-row key — identity-based, not array index (F14). */
function rowKey(c: Comment): string {
  return `${c.author ?? ''}|${c.subreddit ?? ''}|${c.timestamp ?? ''}|${c.body.slice(0, 80)}`;
}

export default function CommentsTable({ comments, title = 'Latest Comments' }: CommentsTableProps) {
  if (comments.length === 0) {
    return (
      <div className="comments-card">
        <h3>{title}</h3>
        <div className="empty-state">Waiting for data...</div>
      </div>
    );
  }

  return (
    <div className="comments-card">
      <h3>
        {title} <span className="comment-count">{comments.length}</span>
      </h3>
      {comments.map((c) => {
        const depth = c.depth ?? 0;
        const body = (c.body || '').length > MAX_TEXT ? c.body.slice(0, MAX_TEXT) + '...' : c.body || '';
        const source = c.source;
        const safeUrl =
          typeof source === 'string' && /^https?:\/\//i.test(source)
            ? source.replace(/^http:\/\//i, 'https://')
            : null;
        return (
          <div
            key={rowKey(c)}
            className={`comment-item${depth > 0 ? ' comment-item--child' : ''}`}
            style={{ ['--depth' as string]: Math.min(depth, 8) }}
          >
            <span className={`tag ${TAG_CLASS[c.sentiment_label]}`}>
              {c.sentiment_label}
            </span>
            {typeof c.score === 'number' && (
              <span className="comment-score mono" title="Điểm Reddit">
                {c.score > 0 ? `+${c.score}` : c.score}
              </span>
            )}
            <span className="author">{c.author || '?'}</span>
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
            <span className="text">{body}</span>
          </div>
        );
      })}
    </div>
  );
}