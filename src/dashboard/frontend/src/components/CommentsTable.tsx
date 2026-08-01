import type { Comment, SentimentLabel } from '../types';

interface CommentsTableProps {
  comments: Comment[];
}

const TAG_CLASS: Record<SentimentLabel, string> = {
  POSITIVE: 'pos',
  NEGATIVE: 'neg',
  NEUTRAL: 'neu',
};

export default function CommentsTable({ comments }: CommentsTableProps) {
  if (comments.length === 0) {
    return (
      <div className="comments-card">
        <h3>Latest Comments</h3>
        <div className="empty-state">Waiting for data...</div>
      </div>
    );
  }

  return (
    <div className="comments-card">
      <h3>Latest Comments</h3>
      {comments.slice(0, 15).map((c, i) => {
        const body = (c.body || '').length > 70
          ? c.body.slice(0, 70) + '...'
          : c.body || '';
        return (
          <div key={i} className="comment-item">
            <span className={`tag ${TAG_CLASS[c.sentiment_label]}`}>
              {c.sentiment_label}
            </span>
            <span className="author">{c.author || '?'}</span>
            <span className="text">{body}</span>
          </div>
        );
      })}
    </div>
  );
}
