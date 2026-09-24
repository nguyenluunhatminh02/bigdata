import type { Comment, SentimentLabel } from '../types';

interface CommentsTableProps {
  comments: Comment[];
  title?: string;
  variant?: 'preview' | 'search' | 'full';
}

const TAG_CLASS: Record<SentimentLabel, string> = {
  POSITIVE: 'pos',
  NEGATIVE: 'neg',
  NEUTRAL: 'neu',
};

const MAX_TEXT = 70;

export default function CommentsTable({
  comments,
  title = 'Latest Comments',
  variant = 'preview',
}: CommentsTableProps) {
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
      {comments.map((c, i) => {
        const depth = c.depth ?? 0;
        const body =
          variant === 'preview' && (c.body || '').length > MAX_TEXT
            ? c.body.slice(0, MAX_TEXT) + '...'
            : c.body || '';
        return (
          <div
            key={i}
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
            <span className={variant === 'preview' ? 'text' : 'text text-full'}>
              {body}
            </span>
          </div>
        );
      })}
    </div>
  );
}
