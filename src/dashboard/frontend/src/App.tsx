import {
  useState,
  useMemo,
  useCallback,
  useEffect,
  useRef,
  useReducer,
} from 'react';
import { useWebSocket } from './hooks/useWebSocket';
import { apiFetch } from './auth';
import Header from './components/Header';
import KPICards from './components/KPICards';
import SentimentTrendChart from './components/charts/SentimentTrendChart';
import SentimentDistributionChart from './components/charts/SentimentDistributionChart';
import ScoreDistributionChart from './components/charts/ScoreDistributionChart';
import SubredditChart from './components/charts/SubredditChart';
import AnomalyAlerts from './components/AnomalyAlerts';
import CommentsTable from './components/CommentsTable';
import CommentsFeed from './components/CommentsFeed';
import CrawlBar from './components/CrawlBar';
import CrawlToast from './components/CrawlToast';
import { YouTubeAnalyzer } from './components/YouTubeAnalyzer';
import type { TimeRange, Anomaly, TrendPoint, Stats, Comment } from './types';

const MAX_TREND = 60;

async function fetchTrend(range: TimeRange): Promise<TrendPoint[]> {
  try {
    const res = await apiFetch(`/api/trend?range=${range}`);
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
  // Server caps /api/comments limit at 500 (see realtime_server get_comments
  // route: "limit must be 1..500"). Request the cap — the corpus can outgrow
  // it (max ingest 1000 + WS extras); 500 is the most a single fetch returns.
  const params = new URLSearchParams({ limit: '500', range });
  return `/api/comments?${params}`;
}

async function fetchScores(range: TimeRange, keyword: string): Promise<Array<{key: string; count: number}>> {
  try {
    const params = new URLSearchParams({ range });
    if (keyword) params.set('q', keyword);
    const res = await apiFetch(`/api/scores?${params}`);
    const json = await res.json();
    return json.data || [];
  } catch {
    return [];
  }
}

async function fetchStats(range: TimeRange): Promise<Stats | null> {
  // Range-aware KPI snapshot. The WS broadcast only carries last-minute 1m
  // stats (poll_loop → get_stats() default) — the cards need the window the
  // user picked, same as trend/scores/comments.
  try {
    const res = await apiFetch(`/api/stats?range=${range}`);
    const json = await res.json();
    return json.data || null;
  } catch {
    return null;
  }
}

export default function App() {
  const wsHook = useWebSocket();
  const { data, isConnected, sendMessage: wsSend, onMessage: wsOnMessage } = wsHook;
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
  const [rangeStats, setRangeStats] = useState<Stats | null>(null);
  const [totalComments, setTotalComments] = useState<number>(0);
  const [feed, dispatchFeed] = useReducer(feedReducer, []);
  // Crawl state — replaces the chat state entirely.
  const [crawlMsg, setCrawlMsg] = useState<string | null>(null);
  const [crawlBusy, setCrawlBusy] = useState(false);
  const crawlInFlight = useRef(false);
  const prevAnomalyRef = useRef<string>('');
  // Full-comment feed is re-fetched whenever the corpus grows (see the two
  // effects below keyed on totalComments) so newly analyzed comments always
  // show up in "All Comments", not just a one-time snapshot at mount.
  const lastLoadedTotalRef = useRef<number>(-1);

  // Crawl WS listener: crawl_response = result/ack, crawl_update = async
  // background crawl finished. Borrow the same WS send path — no chat layer.
  useEffect(() => {
    return wsOnMessage((raw: string) => {
      let parsed: { type?: string; text?: string };
      try {
        parsed = JSON.parse(raw);
      } catch {
        return;
      }
      if (!parsed.type || !parsed.text) return;
      if (parsed.type === 'crawl_response' || parsed.type === 'crawl_update') {
        setCrawlMsg(parsed.text);
        if (parsed.type === 'crawl_response') {
          setCrawlBusy(false);
          crawlInFlight.current = false;
        }
      }
    });
  }, [wsOnMessage]);

  // REST endpoints require the bootstrap bearer, which is only set once the
  // WS handshake has called initAuth(). Gate the initial data loads on
  // isConnected so a fresh page never races the auth bootstrap and gets a
  // 401 storm (repro: production behind Cloudflare — REST fired before the
  // async /api/token completed, leaving charts stuck at "Waiting for data").
  useEffect(() => {
    if (!isConnected) return;
    // Trend + Score Distribution charts are range/keyword based and must also
    // refresh after an ingest grows the corpus, so key on totalComments too.
    fetchTrend(timeRange).then(setTrendHistory);
    fetchScores(timeRange, searchKeyword).then(setScores);
  }, [isConnected, timeRange, searchKeyword, totalComments]);

  // Range-aware KPI stats (see fetchStats). Refreshed on range change, every
  // re-connect, and whenever the corpus grows (a crawl/analyze batch landing
  // must update TOTAL etc. — otherwise the cards go stale right after ingest).
  useEffect(() => {
    if (!isConnected) return;
    fetchStats(timeRange).then(setRangeStats);
  }, [isConnected, timeRange, totalComments]);

  // Full-corpus comment count (from the WS payload — the 'total' field).
  useEffect(() => {
    if (data?.total !== undefined) setTotalComments(data.total);
  }, [data?.total]);

  // Load the full comment feed each time the corpus grows: all comments
  // (latest first) via REST, NOT limited to the small WS window. Only fetch
  // when the total actually changed since the last load, so the 2s WS ticks
  // don't hammer the API for no reason.
  useEffect(() => {
    // Same auth-bootstrap gate as the trend/scores load above: the REST
    // feed needs the bearer, which only exists after the WS handshake has
    // run initAuth(). Without the gate this effect fires on the very first
    // render (its ref starts at -1) and races the bootstrap → 401.
    if (!isConnected) return;
    if (totalComments === lastLoadedTotalRef.current) return;
    lastLoadedTotalRef.current = totalComments;
    const controller = new AbortController();
    apiFetch(commentsQuery(timeRange), { signal: controller.signal })
      .then((res) => res.json().catch(() => null))
      .then((json) => {
        if (json?.data) dispatchFeed({ type: 'rest', comments: json.data });
      })
      .catch(() => {});
    return () => controller.abort();
  }, [isConnected, totalComments, timeRange]);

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
      const res = await apiFetch(`/api/search?q=${encodeURIComponent(keyword)}&range=all`);
      if (res.ok) {
        const json = await res.json();
        setSearchResults(json);
      }
    } catch {
      // ignore
    }
  }, []);

  // Crawl send — the direct dashboard action that used to go through chat.
  const handleCrawl = useCallback((command: string) => {
    if (crawlInFlight.current) return;
    crawlInFlight.current = true;
    setCrawlBusy(true);
    setCrawlMsg(null);
    wsSend(JSON.stringify({ type: 'crawl', command }));
  }, [wsSend]);

  const handleClear = useCallback(async () => {
    if (crawlBusy) return; // de-dup: WS crawl + clear both mutate the corpus
    crawlInFlight.current = true;
    setCrawlBusy(true);
    setCrawlMsg(null);
    try {
      const res = await apiFetch('/api/clear', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        setCrawlMsg(`❌ Clear thất bại: ${json.error || `HTTP ${res.status}`}`);
        return;
      }
      setCrawlMsg(`✅ Đã xóa ${json.deleted ?? 0} comment khỏi index`);
      setTotalComments(0);
      setAlerts([]);
      setSearchResults(null);
      setSearchKeyword('');
      setScores([]);
      dispatchFeed({ type: 'rest', comments: [] });
    } catch (e) {
      setCrawlMsg(`❌ Clear thất bại: ${(e as Error).message || 'Network error'}`);
    } finally {
      crawlInFlight.current = false;
      setCrawlBusy(false);
    }
  }, [crawlBusy]);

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

  // New anomalies from the WS feed push alerts — side effect must live in
  // useEffect, not the render body (React rule: no setState during render).
  useEffect(() => {
    if (!data?.anomaly) return;
    const key = `${data.anomaly.timestamp}-${data.anomaly.type}`;
    if (key === prevAnomalyRef.current) return;
    prevAnomalyRef.current = key;
    setAlerts((prev) => [data.anomaly!, ...prev].slice(0, 50));
  }, [data?.anomaly]);

  // Precedence: active search results (keyword-filtered) → range-aware REST
  // stats (user's window) → live WS broadcast (last-minute, fallback while
  // the REST snapshot is loading).
  const displayStats = searchResults ? searchResults.stats : rangeStats ? rangeStats : data?.stats;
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
          crawlBar={<CrawlBar onSend={handleCrawl} isConnected={isConnected} busy={crawlBusy} />}
          onClear={handleClear}
          clearBusy={crawlBusy}
        />
        <div className="waiting">
          <div className="spinner" />
          <div>Đang kết nối...</div>
        </div>
        <CrawlToast message={crawlMsg} busy={crawlBusy} onDismiss={() => setCrawlMsg(null)} />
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
        crawlBar={<CrawlBar onSend={handleCrawl} isConnected={isConnected} busy={crawlBusy} />}
        onClear={handleClear}
        clearBusy={crawlBusy}
      />
      <div className="dashboard">
        {displayStats && <KPICards stats={displayStats} />}

        <div className="charts-row">
          <SentimentTrendChart data={trendChartData} />
          {displayStats && <SentimentDistributionChart stats={displayStats} />}
          <ScoreDistributionChart data={scores} />
        </div>

        <div className="charts-row">
          <SubredditChart comments={data?.comments || []} sources={displayStats?.subreddits} />
        </div>

        <div className="bottom-row">
          <AnomalyAlerts alerts={alerts} />
          <CommentsTable comments={displayComments} />
        </div>

        <CommentsFeed comments={feed} total={totalComments} />
      </div>
      <CrawlToast message={crawlMsg} busy={crawlBusy} onDismiss={() => setCrawlMsg(null)} />
    </>
  );
}