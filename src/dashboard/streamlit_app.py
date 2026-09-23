"""
Streamlit Real-Time Sentiment Dashboard

Queries Elasticsearch for the latest sentiment-analysed comments and
renders interactive KPI cards, charts, and a data table.

Usage:
    streamlit run src/dashboard/streamlit_app.py
    # Opens at http://localhost:8501
"""

from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.express as px
import streamlit as st
from elasticsearch import Elasticsearch

# =============================================================================
# PAGE CONFIG
# =============================================================================
st.set_page_config(
    page_title="Sentiment Dashboard",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# =============================================================================
# ELASTICSEARCH CONNECTION
# =============================================================================
ES_HOST  = st.sidebar.text_input("Elasticsearch", "http://localhost:9200")
ES_INDEX = st.sidebar.text_input("Index", "reddit_sentiment_index")


@st.cache_resource
def _make_es(host: str):
    try:
        es = Elasticsearch(host, timeout=10, request_timeout=10)
        if es.ping():
            return es
    except Exception:
        pass
    return None


es = _make_es(ES_HOST)
if es is None:
    st.error(
        f"❌  Cannot reach Elasticsearch at `{ES_HOST}`. "
        "Start the stack: `docker compose up -d`"
    )
    st.stop()

# =============================================================================
# SIDEBAR FILTERS
# =============================================================================
st.sidebar.header("🔍 Filters")

TIME_OPTIONS = {
    "Last 5 min":  timedelta(minutes=5),
    "Last 15 min": timedelta(minutes=15),
    "Last 1 hour": timedelta(hours=1),
    "Last 24 h":   timedelta(hours=24),
    "All time":    None,
}
time_label  = st.sidebar.selectbox("Time range", list(TIME_OPTIONS.keys()), index=2)
time_delta  = TIME_OPTIONS[time_label]

sentiment_opts = ["POSITIVE", "NEGATIVE", "NEUTRAL"]
sentiment_filter = st.sidebar.multiselect("Sentiments", sentiment_opts, default=sentiment_opts)

num_records  = st.sidebar.slider("Max records", 100, 2000, 500, 100)
auto_refresh = st.sidebar.toggle("Auto-refresh (5 s)", value=True)

# =============================================================================
# DATA FETCH
# =============================================================================
def fetch_data() -> pd.DataFrame:
    must: list[dict] = []
    if time_delta is not None:
        must.append({
            "range": {
                "timestamp": {
                    "gte": (datetime.now(timezone.utc) - time_delta).isoformat(),
                    "lte": "now",
                }
            }
        })
    if len(sentiment_filter) < 3:
        must.append({"terms": {"sentiment_label.keyword": sentiment_filter}})

    query = {"bool": {"must": must}} if must else {"match_all": {}}

    try:
        res = es.search(
            index=ES_INDEX,
            query=query,
            sort=[{"timestamp": {"order": "desc"}}],
            size=num_records,
        )
    except Exception as exc:
        st.warning(f"ES query failed: {exc}")
        return pd.DataFrame()

    hits = res["hits"]["hits"]
    if not hits:
        return pd.DataFrame()

    df = pd.DataFrame([h["_source"] for h in hits])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df

# =============================================================================
# RENDER
# =============================================================================
COLORS = {"POSITIVE": "#2ecc71", "NEGATIVE": "#e74c3c", "NEUTRAL": "#95a5a6"}
EMOJI  = {"POSITIVE": "🟢", "NEGATIVE": "🔴", "NEUTRAL": "⚪"}


def render(df: pd.DataFrame) -> None:
    st.title("📊 Real-Time Sentiment Dashboard")
    st.caption("Pipeline: Reddit/Simulator → Kafka → Spark → Elasticsearch")

    if df.empty:
        st.info(
            "📭  No data yet. Start the pipeline:\n\n"
            "```bash\n"
            "# Terminal 1 – data source\n"
            "python src/producers/simulated_producer.py\n\n"
            "# Terminal 2 – Spark processor\n"
            "spark-submit --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0,"
            "org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 src/processing/spark_processor.py\n"
            "```"
        )
        return

    # KPI row
    total = len(df)
    counts = df["sentiment_label"].value_counts()
    pos = counts.get("POSITIVE", 0)
    neg = counts.get("NEGATIVE", 0)
    neu = counts.get("NEUTRAL", 0)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("📝 Total", f"{total:,}")
    k2.metric("🟢 Positive", f"{pos:,}", f"{pos / total * 100:.1f}%")
    k3.metric("🔴 Negative", f"{neg:,}", f"-{neg / total * 100:.1f}%", delta_color="inverse")
    k4.metric("⚪ Neutral", f"{neu:,}", f"{neu / total * 100:.1f}%")

    st.divider()

    # Charts row 1
    c1, c2 = st.columns(2)

    with c1:
        st.subheader("Sentiment Distribution")
        pie = px.pie(df, names="sentiment_label", color="sentiment_label",
                     color_discrete_map=COLORS, hole=0.4)
        pie.update_traces(textposition="inside", textinfo="percent+label")
        st.plotly_chart(pie, use_container_width=True)

    with c2:
        st.subheader("Sentiment Trend")
        trend = (
            df.set_index("timestamp")
            .resample("30s")["sentiment_score"]
            .mean()
            .dropna()
            .reset_index()
        )
        if not trend.empty:
            line = px.line(trend, x="timestamp", y="sentiment_score", markers=True)
            line.add_hline(y=0, line_dash="dash", line_color="gray", annotation_text="Neutral")
            line.add_hline(y=0.05, line_dash="dot", line_color="green")
            line.add_hline(y=-0.05, line_dash="dot", line_color="red")
            line.update_layout(xaxis_title="Time", yaxis_title="Avg Score", yaxis_range=[-1.05, 1.05])
            st.plotly_chart(line, use_container_width=True)
        else:
            st.info("Not enough time span for trend")

    st.divider()

    # Charts row 2
    c3, c4 = st.columns(2)

    with c3:
        st.subheader("By Source")
        src = df.groupby(["subreddit", "sentiment_label"]).size().reset_index(name="n")
        if not src.empty:
            bar = px.bar(src, x="subreddit", y="n", color="sentiment_label",
                         color_discrete_map=COLORS, barmode="stack")
            st.plotly_chart(bar, use_container_width=True)

    with c4:
        st.subheader("Score Distribution")
        hist = px.histogram(df, x="sentiment_score", nbins=30,
                            color="sentiment_label", color_discrete_map=COLORS)
        hist.add_vline(x=0, line_dash="dash", line_color="gray")
        hist.update_layout(xaxis_title="Compound Score", yaxis_title="Count")
        st.plotly_chart(hist, use_container_width=True)

    st.divider()

    # Data table
    st.subheader("Recent Comments")
    display = df.copy()
    display["timestamp"] = display["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
    display["sentiment"] = display["sentiment_label"].map(EMOJI).fillna("❓")

    cols = [c for c in ["timestamp", "author", "body", "sentiment", "sentiment_score"] if c in display.columns]
    st.dataframe(display[cols].head(20), use_container_width=True, height=400)

    st.caption(
        f"Last refresh: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  ·  "
        f"{total:,} records  ·  {time_label}"
    )

# =============================================================================
# RUN
# =============================================================================
df = fetch_data()
render(df)

if auto_refresh:
    import time as _time
    _time.sleep(5)
    st.rerun()
