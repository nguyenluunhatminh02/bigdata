/** Comment docs carry a long epoch-millis (see _time_range_query) — keep the
 *  raw float here so components can render absolute/relative time without
 *  parsing the ISO `timestamp` string twice. Optional: pre-Phase-41 data. */
export interface RawTimestamp {
  /** Epoch millis as stored by ES/spark. */
  ms: number;
}

export interface Stats {
  total: number;
  positive: number;
  negative: number;
  neutral: number;
  avg_score: number;
  timestamp: string;
  /**
   * Per-source sentiment breakdown (Phase 39). `total` is the source's doc
   * count in the selected range; the label keys are optional because a
   * source may have zero comments of that label (sub-aggregation omits
   * empty buckets).
   */
  subreddits?: Record<string, { total: number; POSITIVE?: number; NEGATIVE?: number; NEUTRAL?: number }>;
}

export interface Comment {
  author: string;
  body: string;
  sentiment_label: SentimentLabel;
  sentiment_score: number;
  /** ISO-8601 string (WS broadcast / analyze-backed docs). */
  timestamp: string;
  /** Long epoch-millis (ES field). Setters exchange into `timestamp` when
   *  present; kept optional for older docs / crawler writes. */
  created_utc?: number;
  /** Raw numeric epoch-millis when the doc only carried `created_utc`. */
  raw_ts?: number;
  subreddit?: string;
  /** Reddit nesting depth (0 = top-level). Optional — YouTube ingest has none. */
  depth?: number;
  /** Author-provided score (Reddit upvotes). Optional. */
  score?: number;
  /** Source thread/URL when the comment came from an analyzer run. */
  source?: string;
}

export type SentimentLabel = 'POSITIVE' | 'NEGATIVE' | 'NEUTRAL';

export type AnomalyType = 'negative_spike' | 'positive_surge';

export interface Anomaly {
  type: AnomalyType;
  zscore: number;
  neg_ratio: number;
  message: string;
  timestamp: string;
}

export interface WSMessage {
  stats: Stats;
  comments: Comment[];
  anomaly: Anomaly | null;
  /** Full corpus comment count (windowed push is `comments`). */
  total?: number;
  /** Server-side wall clock (ISO) — lets the client render relative times
   *  without importing the stats block. */
  timestamp?: string;
}

export interface DetailedStats extends Stats {
  positive_pct: number;
  negative_pct: number;
  neutral_pct: number;
}

export interface TrendPoint {
  timestamp: string;
  avg_score: number;
  positive_count: number;
  negative_count: number;
  neutral_count: number;
}

export type TimeRange = '1m' | '5m' | '15m' | '1h' | '24h' | '7d' | 'all';

export const TIME_RANGE_LABELS: Record<TimeRange, string> = {
  '1m': '1 phút',
  '5m': '5 phút',
  '15m': '15 phút',
  '1h': '1 giờ',
  '24h': '24 giờ',
  '7d': '7 ngày',
  'all': 'Tất cả',
};