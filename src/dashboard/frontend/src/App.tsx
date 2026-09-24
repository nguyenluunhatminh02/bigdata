import {
  useState,
  useMemo,
  useCallback,
  useEffect,
  useRef,
  useReducer,
} from 'react';
import { useWebSocket } from './hooks/useWebSocket';
import { apiFetch, getAuthEpoch } from './auth';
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

/** Hard cap on live (WS) points appended to the REST trend series. */
const MAX_LIVE_TREND = 60;
/** Hard cap on the REST trend series — beyond it the chart downsamples. */
const MAX_REST_TREND = 600;
/** Comments page size (server caps /api/comments limit at 500). */
const COMMENTS_PAGE = 500;

type CommentsResponse = { data?: Comment[]; total?: number };

/** Identity dedup key — body alone conflates identical comments. */
function commentKey(c: Comment): string {
  return `${c.author ?? ''}|${c.timestamp ?? ''}|${c.body}`;
}

async function fetchTrend(range: TimeRange, signal?: AbortSignal): Promise<TrendPoint[]> {
  const res = await apiFetch(`/api/trend?range=${range}`, { signal });
  if (!res.ok) throw new Error(`trend HTTP ${res.status}`);
  const json = await res.json();
  return (json.data || []).map((d: Record<string, unknown>) => ({
    timestamp: d.timestamp as string,
    avg_score: d.avg_score as number,
    positive_count: d.positive as number,
    negative_count: d.negative as number,
    neutral_count: d.neutral as number,
  }));
}

async function fetchScores(range: TimeRange, keyword: string, signal?: AbortSignal): Promise<Array<{key: string; count: number}>> {
  const params = new URLSearchParams({ range });
  if (keyword) params.set('q', keyword);
  const res = await apiFetch(`/api/scores?${params}`, { signal });
  if (!res.ok) throw new Error(`scores HTTP ${res.status}`);
  const json = await res.json();
  return json.data || [];
}

async function fetchStats(range: TimeRange, signal?: AbortSignal): Promise<Stats | null> {
  const res = await apiFetch(`/api/stats?range=${range}`, { signal });
  if (!res.ok) throw new Error(`stats HTTP ${res.status}`);
  const json = await res.json();
  return json.data || null;
}

/** Fetch one page of comments; total comes back alongside the rows. */
async function fetchCommentsPage(
  range: TimeRange,
  offset: number,
  signal?: AbortSignal,
): Promise<CommentsResponse> {
  const params = new URLSearchParams({ limit: String(COMMENTS_PAGE), offset: String(offset), range });
  const res = await apiFetch(`/api/comments?${params}`, { signal });
  if (!res.ok) throw new Error(`comments HTTP ${res.status}`);
  return (await res.json()) as CommentsResponse;
}

// ---------------------------------------------------------------------------
// Feed state — accumulated pages keyed by comment identity, replaced by a
// full REST reload (corpus grew / clear) or prepended by WS-scoped comments.
// ---------------------------------------------------------------------------
export type FeedAction =
  | { type: 'ws'; comments: Comment[] }
  | { type: 'replace'; comments: Comment[] }
  | { type: 'append'; comments: Comment[] };

function feedReducer(state: Comment[], action: FeedAction): Comment[] {
  if (action.type === 'ws') {
    if (action.comments.length === 0) return state;
    const seen = new Set(state.map(commentKey));
    const fresh = action.comments.filter((c) => !seen.has(commentKey(c)));
    return fresh.length ? [...fresh, ...state] : state;
  }
  if (action.type === 'replace') {
    return action.comments;
  }
  if (action.type === 'append') {
    const seen = new Set(state.map(commentKey));
    const fresh = action.comments.filter((c) => !seen.has(commentKey(c)));
    return fresh.length ? [...state, ...fresh] : state;
  }
  return state;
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
  // Feed pagination + corpus-growth refetch (poisoned-ref fix: the ref is
  // only advanced on success so a failed fetch re-runs on the next change).
  const [feedLoading, setFeedLoading] = useState(false);
  const [feedCanLoadMore, setFeedCanLoadMore] = useState(false);
  const lastFeedTotalRef = useRef<number>(-1);
  const feedAbortRef = useRef<AbortController | null>(null);
  // REST health (F1): one banner for every failed background fetch, cleared
  // on success; refresh tick (F11) re-runs all range-aware REST loads.
  const [restError, setRestError] = useState<string | null>(null);
  const [restLastUpdate, setRestLastUpdate] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [sourceFilter, setSourceFilter] = useState<string>('all');
  // Crawl state — replaces the chat state entirely.
  const [crawlMsg, setCrawlMsg] = useState<string | null>(null);
  const [crawlBusy, setCrawlBusy] = useState(false);
  const crawlInFlight = useRef(false);
  const crawlAckTimer = useRef<ReturnType<typeof setTimeout>>();
  const prevAnomalyRef = useRef<Record<string, boolean>>({});
  const searchSeqRef = useRef(0);
  // Live-point accumulation (F2): REST buckets are kept whole; only the
  // live appendix is capped, and duplicate idle ticks are skipped.
  const livePointRef = useRef<TrendPoint[]>([]);
  const lastLiveCountsRef = useRef<string>('');
  // KPI delta (F18): previous total per range.
  const prevRangeTotalRef = useRef<number | null>(null);

  const setRestErrorOnce = useCallback((label: string, err: unknown) => {
    const msg = err instanceof Error ? err.message : String(err);
    setRestError((prev) => prev ?? `${label}: ${msg}`);
  }, []);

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
          clearTimeout(crawlAckTimer.current);
        }
      }
    });
  }, [wsOnMessage]);

  // F3: if the socket drops before the crawl ack arrives, busy/in-flight
  // would stay true forever and disable every future crawl/clear. Reset on
  // disconnect AND after a 30s ack timeout.
  useEffect(() => {
    if (!isConnected) {
      crawlInFlight.current = false;
      setCrawlBusy(false);
      clearTimeout(crawlAckTimer.current);
    }
  }, [isConnected]);

  const handleCrawlSend = useCallback(() => {
    // Caller (CrawlBar) already guards busy; keep the ref for the ack path.
    crawlInFlight.current = true;
    setCrawlBusy(true);
    setCrawlMsg(null);
    clearTimeout(crawlAckTimer.current);
    crawlAckTimer.current = setTimeout(() => {
      crawlInFlight.current = false;
      setCrawlBusy(false);
    }, 30_000);
  }, []);

  const handleCrawl = useCallback((command: string) => {
    if (crawlInFlight.current) return;
    handleCrawlSend();
    wsSend(JSON.stringify({ type: 'crawl', command }));
  }, [handleCrawlSend, wsSend]);

  // F1/F5/F9/F11: trend + scores refetch on range/search/corpus growth,
  // auth rotation, manual refresh. All failures surface in the banner.
  useEffect(() => {
    if (!isConnected) return;
    const controller = new AbortController();
    fetchTrend(timeRange, controller.signal)
      .then((points) => {
        setTrendHistory(points);
        setRestLastUpdate(new Date().toLocaleTimeString());
        setRestError(null);
      })
      .catch((e) => {
        if ((e as Error).name === 'AbortError') return;
        setRestErrorOnce('trend', e);
      });
    fetchScores(timeRange, searchKeyword, controller.signal)
      .then((s) => {
        setScores(s);
        setRestError(null);
      })
      .catch((e) => {
        if ((e as Error).name === 'AbortError') return;
        setRestErrorOnce('scores', e);
      });
    return () => controller.abort();
  }, [isConnected, timeRange, searchKeyword, totalComments, getAuthEpoch(), refreshTick, setRestErrorOnce]);

  // Range-aware KPI stats.
  useEffect(() => {
    if (!isConnected) return;
    const controller = new AbortController();
    fetchStats(timeRange, controller.signal)
      .then((stats) => {
        if (!stats) return;
        setRangeStats(stats);
        if (prevRangeTotalRef.current !== null) {
          // delta handled inside KPICards via prevTotal prop
        }
        prevRangeTotalRef.current = stats.total;
        setRestLastUpdate(new Date().toLocaleTimeString());
        setRestError(null);
      })
      .catch((e) => {
        if ((e as Error).name === 'AbortError') return;
        setRestErrorOnce('stats', e);
      });
    return () => controller.abort();
  }, [isConnected, timeRange, totalComments, getAuthEpoch(), refreshTick, setRestErrorOnce]);

  // Full-corpus comment count (from the WS payload — the 'total' field).
  useEffect(() => {
    if (data?.total !== undefined) setTotalComments(data.total);
  }, [data?.total]);

  // Load the full comment feed each time the corpus grows (F7): range-aware,
  // paginated. The ref is only advanced on success so a failure re-runs.
  useEffect(() => {
    if (!isConnected) return;
    if (totalComments === lastFeedTotalRef.current && !searchResults) return;
    lastFeedTotalRef.current = totalComments;
    setFeedLoading(true);
    feedAbortRef.current?.abort();
    const controller = new AbortController();
    feedAbortRef.current = controller;
    fetchCommentsPage(timeRange, 0, controller.signal)
      .then((json) => {
        if (controller.signal.aborted) return;
        const rows = json.data || [];
        dispatchFeed({ type: 'replace', comments: rows });
        if (typeof json.total === 'number') {
          // REST total wins over the WS corpus count when the range is active;
          // ws `total` stays the feed-footer fallback until REST answers.
          if (json.total !== totalComments) setTotalComments(json.total);
        }
        setFeedCanLoadMore((json.total ?? rows.length) > rows.length);
        setFeedLoading(false);
        setRestLastUpdate(new Date().toLocaleTimeString());
        setRestError(null);
      })
      .catch((e) => {
        if ((e as Error).name === 'AbortError') return;
        setFeedLoading(false);
        setFeedCanLoadMore(false);
        setRestErrorOnce('comments', e);
      });
    return () => controller.abort();
  }, [isConnected, totalComments, timeRange, getAuthEpoch(), refreshTick, searchResults, setRestErrorOnce]);

  // F7: explicit "Tải thêm" — fetch the next page and append.
  const loadMoreComments = useCallback(async () => {
    if (!isConnected || feedLoading || !feedCanLoadMore) return;
    setFeedLoading(true);
    try {
      const json = await fetchCommentsPage(timeRange, feed.length);
      dispatchFeed({ type: 'append', comments: json.data || [] });
      setFeedCanLoadMore((json.total ?? (feed.length + (json.data || []).length)) > feed.length + (json.data || []).length);
      setRestError(null);
    } catch (e) {
      setRestErrorOnce('comments', e);
    } finally {
      setFeedLoading(false);
    }
  }, [isConnected, feedLoading, feedCanLoadMore, timeRange, feed.length, setRestErrorOnce]);

  // Merge WS-scoped comments into the feed (dedup keyed by identity).
  useEffect(() => {
    if (data?.comments?.length) {
      dispatchFeed({ type: 'ws', comments: data.comments });
    }
  }, [data?.comments]);

  // F9: search honors the active range and refetches when the range changes.
  const handleSearch = useCallback(async (keyword: string) => {
    setSearchKeyword(keyword);
    const seq = ++searchSeqRef.current;
    if (!keyword.trim()) {
      setSearchResults(null);
      return;
    }
    try {
      const res = await apiFetch(
        `/api/search?q=${encodeURIComponent(keyword)}&range=${timeRange}`,
      );
      if (res.ok) {
        // F5: only the newest keyword's response may land.
        if (seq !== searchSeqRef.current) return;
        const json = await res.json();
        setSearchResults(json);
        setRestError(null);
      } else {
        setRestErrorOnce('search', new Error(`search HTTP ${res.status}`));
      }
    } catch (e) {
      if (seq !== searchSeqRef.current) return;
      setRestErrorOnce('search', e);
    }
  }, [timeRange, setRestErrorOnce]);

  useEffect(() => {
    if (searchKeyword.trim()) handleSearch(searchKeyword);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [timeRange]);

  // F3 + F10: Clear — direct REST call, resets every corpus-derived state.
  const handleClear = useCallback(async () => {
    if (crawlBusy) return; // de-dup: WS crawl + clear both mutate the corpus
    setCrawlBusy(true);
    setCrawlMsg(null);
    clearTimeout(crawlAckTimer.current);
    crawlAckTimer.current = setTimeout(() => setCrawlBusy(false), 30_000);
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
      dispatchFeed({ type: 'replace', comments: [] });
    } catch (e) {
      setCrawlMsg(`❌ Clear thất bại: ${(e as Error).message || 'Network error'}`);
    } finally {
      clearTimeout(crawlAckTimer.current);
      setCrawlBusy(false);
    }
  }, [crawlBusy]);

  const handleRefresh = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  const lastUpdate = useMemo(() => {
    if (!data?.stats?.timestamp && !data?.timestamp) return null;
    const d = new Date(data.stats?.timestamp || data.timestamp || '');
    return d.toLocaleTimeString();
  }, [data?.stats?.timestamp, data?.timestamp]);

  // F2: live point only when the counts actually changed; the REST series is
  // kept whole (MAX_REST_TREND) and only the live appendix is capped.
  const liveTrendPoint = useMemo(() => {
    if (!data?.stats || data.stats.total === 0) return null;
    const { positive, negative, neutral } = data.stats;
    const sig = `${positive}|${negative}|${neutral}`;
    if (sig === lastLiveCountsRef.current) return null; // idle tick — skip
    lastLiveCountsRef.current = sig;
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
    livePointRef.current = [...livePointRef.current, liveTrendPoint].slice(-MAX_LIVE_TREND);
  }, [liveTrendPoint]);

  const trendChartData = useMemo(() => {
    const combined = [...trendHistory, ...livePointRef.current];
    if (combined.length > MAX_REST_TREND) {
      // Downsample roughly evenly so the chart stays legible at 24h/7d.
      const step = combined.length / MAX_REST_TREND;
      const sampled: TrendPoint[] = [];
      for (let i = 0; i < MAX_REST_TREND; i++) {
        sampled.push(combined[Math.min(Math.floor(i * step), combined.length - 1)]);
      }
      return sampled.map((p) => {
        const total = p.positive_count + p.negative_count + p.neutral_count;
        return {
          time: new Date(p.timestamp).toLocaleTimeString(),
          positive: total > 0 ? Math.round((p.positive_count / total) * 1000) / 10 : 0,
          negative: total > 0 ? Math.round((p.negative_count / total) * 1000) / 10 : 0,
          neutral: total > 0 ? Math.round((p.neutral_count / total) * 1000) / 10 : 0,
        };
      });
    }
    return combined.map((p) => {
      const total = p.positive_count + p.negative_count + p.neutral_count;
      return {
        time: new Date(p.timestamp).toLocaleTimeString(),
        positive: total > 0 ? Math.round((p.positive_count / total) * 1000) / 10 : 0,
        negative: total > 0 ? Math.round((p.negative_count / total) * 1000) / 10 : 0,
        neutral: total > 0 ? Math.round((p.neutral_count / total) * 1000) / 10 : 0,
      };
    });
  }, [trendHistory, livePointRef.current]);

  const handleTimeRangeChange = useCallback((range: TimeRange) => {
    setTimeRange(range);
  }, []);

  const handleSentimentFilterChange = useCallback((labels: string[]) => {
    setSentimentFilter(labels);
  }, []);

  // F4: anomalies dedup on stable content (message+type), NOT the per-poll
  // timestamp — one spike no longer spams 50 copies.
  useEffect(() => {
    if (!data?.anomaly) return;
    const key = `${data.anomaly.message}|${data.anomaly.type}`;
    if (prevAnomalyRef.current[key]) return;
    prevAnomalyRef.current[key] = true;
    setAlerts((prev) => [data.anomaly!, ...prev].slice(0, 50));
  }, [data?.anomaly]);

  // F8: header sentiment filter ALSO applies to the full feed (not just the
  // live window); source filter applies to the feed + latest table.
  const filteredFeed = useMemo(() => {
    if (sentimentFilter.length === 3 && sourceFilter === 'all') return feed;
    return feed.filter(
      (c) =>
        sentimentFilter.includes(c.sentiment_label) &&
        (sourceFilter === 'all' || (c.subreddit || 'unknown') === sourceFilter),
    );
  }, [feed, sentimentFilter, sourceFilter]);

  const sourceOptions = useMemo(() => {
    const set = new Set<string>();
    for (const c of feed) set.add(c.subreddit || 'unknown');
    return [...set].sort((a, b) => (a === 'unknown' ? 1 : b === 'unknown' ? -1 : a.localeCompare(b)));
  }, [feed]);

  // F14: memoize the live-window table on comments identity + filter.
  const displayStats = searchResults ? searchResults.stats : rangeStats ? rangeStats : data?.stats;
  const displayComments = useMemo(() => {
    const source = searchResults ? searchResults.comments : (data?.comments || []);
    return source.filter((c) => sentimentFilter.includes(c.sentiment_label));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.comments, sentimentFilter, searchResults]);

  // F1: dismissible REST error banner.
  const dismissRestError = useCallback(() => setRestError(null), []);

  const toastDismiss = useCallback(() => setCrawlMsg(null), []);
  const kpiPrevTotal = prevRangeTotalRef.current;

  if (!data) {
    return (
      <>
        <a className="skip-link" href="#main">Bỏ qua điều hướng</a>
        <YouTubeAnalyzer />
        <Header
          isConnected={isConnected}
          lastUpdate={null}
          restLastUpdate={restLastUpdate}
          timeRange={timeRange}
          onTimeRangeChange={handleTimeRangeChange}
          sentimentFilter={sentimentFilter}
          onSentimentFilterChange={handleSentimentFilterChange}
          searchKeyword={searchKeyword}
          onSearch={handleSearch}
          crawlBar={<CrawlBar onSend={handleCrawl} isConnected={isConnected} busy={crawlBusy} />}
          onClear={handleClear}
          clearBusy={crawlBusy}
          onRefresh={handleRefresh}
        />
        <div className="waiting" role="status" aria-live="polite">
          <div className="spinner" />
          <div>Đang kết nối...</div>
        </div>
        <CrawlToast message={crawlMsg} busy={crawlBusy} onDismiss={toastDismiss} />
      </>
    );
  }

  return (
    <>
      <a className="skip-link" href="#main">Bỏ qua điều hướng</a>
      <YouTubeAnalyzer />
      <Header
        isConnected={isConnected}
        lastUpdate={lastUpdate}
        restLastUpdate={restLastUpdate}
        timeRange={timeRange}
        onTimeRangeChange={handleTimeRangeChange}
        sentimentFilter={sentimentFilter}
        onSentimentFilterChange={handleSentimentFilterChange}
        searchKeyword={searchKeyword}
        onSearch={handleSearch}
        crawlBar={<CrawlBar onSend={handleCrawl} isConnected={isConnected} busy={crawlBusy} />}
        onClear={handleClear}
        clearBusy={crawlBusy}
        onRefresh={handleRefresh}
      />
      {restError && (
        <div className="error-banner" role="alert">
          <span>⚠️ {restError} — đang hiển thị dữ liệu cũ.</span>
          <button type="button" onClick={dismissRestError} aria-label="Đóng cảnh báo lỗi">
            ✕
          </button>
        </div>
      )}
      <main id="main" className="dashboard">
        {displayStats && <KPICards stats={displayStats} prevTotal={kpiPrevTotal} />}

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

        <CommentsFeed
          comments={filteredFeed}
          total={totalComments}
          sourceOptions={sourceOptions}
          sourceFilter={sourceFilter}
          onSourceFilterChange={setSourceFilter}
          onLoadMore={loadMoreComments}
          loadingMore={feedLoading}
          canLoadMore={feedCanLoadMore}
        />
      </main>
      <CrawlToast message={crawlMsg} busy={crawlBusy} onDismiss={toastDismiss} />
    </>
  );
}