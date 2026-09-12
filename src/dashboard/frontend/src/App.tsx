import {
  useState,
  useMemo,
  useCallback,
  useEffect,
  useRef,
  useReducer,
} from 'react';
import { useWebSocket } from './hooks/useWebSocket';
import { useChat } from './hooks/useChat';
import Header from './components/Header';
import KPICards from './components/KPICards';
import SentimentTrendChart from './components/charts/SentimentTrendChart';
import SentimentDistributionChart from './components/charts/SentimentDistributionChart';
import ScoreDistributionChart from './components/charts/ScoreDistributionChart';
import SubredditChart from './components/charts/SubredditChart';
import AnomalyAlerts from './components/AnomalyAlerts';
import CommentsTable from './components/CommentsTable';
import CommentsFeed from './components/CommentsFeed';
import ChatBot from './components/ChatBot';
import { YouTubeAnalyzer } from './components/YouTubeAnalyzer';
import type { TimeRange, Anomaly, TrendPoint, Stats, Comment } from './types';

const WS_URL = `ws://${window.location.hostname}:8008`;
const MAX_TREND = 60;

async function fetchTrend(range: TimeRange): Promise<TrendPoint[]> {
  try {
    const res = await fetch(`/api/trend?range=${range}`);
    const json = await res.json();
    return (json.data || []).map((d: Record<string, unknown>) => ({
      timestamp: d.timestamp as string,
      avg_score: d.avg_score as number,
      positive_count: d.positive as number,
      negative_count: d.negative as number,
      neutral_count: d.neutral as number,
    }));
  } catch {
    return [];
  }
}

/**
 * Full-comment feed state. Historical comments are immutable, so we accumulate
 * (prepend) WS-scoped new comments and merge REST results keyed by body text —
 * no duplicates when the same comment arrives via WS then a later REST load.
 */
export type FeedAction =
  | { type: 'ws'; comments: Comment[] }
  | { type: 'rest'; comments: Comment[] };

function feedReducer(state: Comment[], action: FeedAction): Comment[] {
  if (action.type === 'ws') {
    if (action.comments.length === 0) return state;
    const seen = new Set<string>();
    for (const c of state) seen.add(c.body);
    const fresh = action.comments.filter((c) => !seen.has(c.body));
    return fresh.length ? [...fresh, ...state] : state;
  }
  if (action.type === 'rest') {
    return action.comments; // REST is the authoritative full list
  }
  return state;
}

function commentsQuery(range: TimeRange): string {
  // 1500 covers the max ingest (1000) + any WS-scoped extras with headroom.
  const params = new URLSearchParams({ limit: '1500', range });
  return `/api/comments?${params}`;
}

async function fetchScores(range: TimeRange, keyword: string): Promise<Array<{key: string; count: number}>> {
  try {
    const params = new URLSearchParams({ range });
    if (keyword) params.set('q', keyword);
    const res = await fetch(`/api/scores?${params}`);
    const json = await res.json();
    return json.data || [];
  } catch {
    return [];
  }
}

export default function App() {
  const wsHook = useWebSocket(WS_URL);
  const { data, isConnected, sendMessage: wsSend, onMessage: wsOnMessage } = wsHook;
  const chat = useChat();
  const [timeRange, setTimeRange] = useState<TimeRange>('1h');
  const [sentimentFilter, setSentimentFilter] = useState<string[]>([
    'POSITIVE',
    'NEGATIVE',
    'NEUTRAL',
  ]);
  const [alerts, setAlerts] = useState<Anomaly[]>([]);
  const [trendHistory, setTrendHistory] = useState<TrendPoint[]>([]);
  const [searchKeyword, setSearchKeyword] = useState('');
  const [searchResults, setSearchResults] = useState<{stats: Stats; comments: Comment[]} | null>(null);
  const [scores, setScores] = useState<Array<{key: string; count: number}>>([]);
  const [totalComments, setTotalComments] = useState<number>(0);
  const [feed, dispatchFeed] = useReducer(feedReducer, []);
  const prevAnomalyRef = useRef<string>('');
  // Full-comment feed is re-fetched whenever the corpus grows (see the two
  // effects below keyed on totalComments) so newly analyzed comments always
  // show up in "All Comments", not just a one-time snapshot at mount.
  const lastLoadedTotalRef = useRef<number>(-1);

  // Wire chat message listener to WebSocket
  useEffect(() => {
    wsOnMessage(chat.processIncoming);
  }, [wsOnMessage, chat.processIncoming]);

  useEffect(() => {
    fetchTrend(timeRange).then(setTrendHistory);
    fetchScores(timeRange, searchKeyword).then(setScores);
  }, [timeRange, searchKeyword]);

  // Full-corpus comment count (from the WS payload — the 'total' field).
  useEffect(() => {
    if (data?.total !== undefined) setTotalComments(data.total);
  }, [data?.total]);

  // Load the full comment feed each time the corpus grows: all comments
  // (latest first) via REST, NOT limited to the small WS window. Only fetch
  // when the total actually changed since the last load, so the 2s WS ticks
  // don't hammer the API for no reason.
  useEffect(() => {
    if (totalComments === lastLoadedTotalRef.current) return;
    lastLoadedTotalRef.current = totalComments;
    fetch(commentsQuery(timeRange))
      .then((res) => res.json().catch(() => null))
      .then((json) => {
        if (json?.data) dispatchFeed({ type: 'rest', comments: json.data });
      })
      .catch(() => {});
  }, [totalComments, timeRange]);

  // Merge WS-scoped comments into the feed (dedup keyed by body).
  useEffect(() => {
    if (data?.comments?.length) {
      dispatchFeed({ type: 'ws', comments: data.comments });
    }
  }, [data?.comments]);

  const handleSearch = useCallback(async (keyword: string) => {
    setSearchKeyword(keyword);
    if (!keyword.trim()) {
      setSearchResults(null);
      return;
    }
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(keyword)}&range=all`);
      if (res.ok) {
        const json = await res.json();
        setSearchResults(json);
      }
    } catch {
      // ignore
    }
  }, []);

  const lastUpdate = useMemo(() => {
    if (!data?.stats?.timestamp) return null;
    const d = new Date(data.stats.timestamp);
    return d.toLocaleTimeString();
  }, [data?.stats?.timestamp]);

  const liveTrendPoint = useMemo(() => {
    if (!data?.stats || data.stats.total === 0) return null;
    const { positive, negative, neutral } = data.stats;
    return {
      timestamp: new Date().toISOString(),
      avg_score: data.stats.avg_score,
      positive_count: positive,
      negative_count: negative,
      neutral_count: neutral,
    };
  }, [data?.stats]);

  useEffect(() => {
    if (!liveTrendPoint) return;
    setTrendHistory((prev) => {
      const combined = [...prev, liveTrendPoint];
      return combined.length > MAX_TREND
        ? combined.slice(combined.length - MAX_TREND)
        : combined;
    });
  }, [liveTrendPoint]);

  const trendChartData = useMemo(() => {
    return trendHistory.map((p) => {
      const total = p.positive_count + p.negative_count + p.neutral_count;
      return {
        time: new Date(p.timestamp).toLocaleTimeString(),
        positive: total > 0 ? Math.round((p.positive_count / total) * 1000) / 10 : 0,
        negative: total > 0 ? Math.round((p.negative_count / total) * 1000) / 10 : 0,
        neutral: total > 0 ? Math.round((p.neutral_count / total) * 1000) / 10 : 0,
      };
    });
  }, [trendHistory]);

  const handleTimeRangeChange = useCallback((range: TimeRange) => {
    setTimeRange(range);
  }, []);

  const handleSentimentFilterChange = useCallback((labels: string[]) => {
    setSentimentFilter(labels);
  }, []);

  if (data?.anomaly) {
    const key = `${data.anomaly.timestamp}-${data.anomaly.type}`;
    if (key !== prevAnomalyRef.current) {
      prevAnomalyRef.current = key;
      setAlerts((prev) => [data.anomaly!, ...prev].slice(0, 50));
    }
  }

  const displayStats = searchResults ? searchResults.stats : data?.stats;
  const displayComments = useMemo(() => {
    const source = searchResults ? searchResults.comments : (data?.comments || []);
    return source.filter((c) => sentimentFilter.includes(c.sentiment_label));
  }, [data?.comments, sentimentFilter, searchResults]);

  if (!data) {
    return (
      <>
        <YouTubeAnalyzer />
        <Header
          isConnected={isConnected}
          lastUpdate={null}
          timeRange={timeRange}
          onTimeRangeChange={handleTimeRangeChange}
          sentimentFilter={sentimentFilter}
          onSentimentFilterChange={handleSentimentFilterChange}
          searchKeyword={searchKeyword}
          onSearch={handleSearch}
        />
        <div className="waiting">
          <div className="spinner" />
          <div>Đang kết nối...</div>
        </div>
        <ChatBot
          messages={chat.messages}
          isOpen={chat.isOpen}
          onToggle={() => chat.setIsOpen(!chat.isOpen)}
          onSend={chat.sendMessage}
          sendToServer={(text) => wsSend(JSON.stringify({ type: 'chat', message: text }))}
          onClear={chat.clearMessages}
          isProcessing={chat.isProcessing}
        />
      </>
    );
  }

  return (
    <>
      <YouTubeAnalyzer />
      <Header
        isConnected={isConnected}
        lastUpdate={lastUpdate}
        timeRange={timeRange}
        onTimeRangeChange={handleTimeRangeChange}
        sentimentFilter={sentimentFilter}
        onSentimentFilterChange={handleSentimentFilterChange}
        searchKeyword={searchKeyword}
        onSearch={handleSearch}
      />
      <div className="dashboard">
        {displayStats && <KPICards stats={displayStats} />}

        <div className="charts-row">
          <SentimentTrendChart data={trendChartData} />
          {displayStats && <SentimentDistributionChart stats={displayStats} />}
          <ScoreDistributionChart data={scores} />
        </div>

        <div className="charts-row">
          <SubredditChart comments={data?.comments || []} />
        </div>

        <div className="bottom-row">
          <AnomalyAlerts alerts={alerts} />
          <CommentsTable comments={displayComments} />
        </div>

        <CommentsFeed comments={feed} total={totalComments} />
      </div>
      <ChatBot
        messages={chat.messages}
        isOpen={chat.isOpen}
        onToggle={() => chat.setIsOpen(!chat.isOpen)}
        onSend={chat.sendMessage}
        sendToServer={(text) => wsSend(JSON.stringify({ type: 'chat', message: text }))}
        onClear={chat.clearMessages}
        isProcessing={chat.isProcessing}
      />
    </>
  );
}
