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

  const total = comments.length;
  // Show everything passed in — "Latest" carries the most recent WS window
  // (50) and 'search'/'full' the whole list; no hard cap hides comments.
  const shown = comments;

  return (
    <div className="comments-card">
      <h3>
        {title}{' '}
        <span className="comment-count" role="text">
          {shown.length}
          {variant === 'preview' && total > shown.length ? ` / ${total}` : ''}
        </span>
      </h3>
      {shown.map((c, i) => {
        const body =
          variant === 'preview' && (c.body || '').length > 70
            ? c.body.slice(0, 70) + '...'
            : c.body || '';
        return (
          <div key={i} className="comment-item">
            <span className={`tag ${TAG_CLASS[c.sentiment_label]}`}>
              {c.sentiment_label}
            </span>
            <span className="author">{c.author || '?'}</span>
            <span className={variant === 'preview' ? 'text' : 'text text-full'}>
              {body}
            </span>
          </div>
        );
      })}
    </div>
  );
}
