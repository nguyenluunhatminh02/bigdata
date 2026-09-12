"""
Tests for src/dashboard/streamlit_app.py.

The module runs a full Streamlit session at import time: `st.set_page_config`,
sidebar widgets, an Elasticsearch ping (`st.stop()` when unreachable), then
`fetch_data()` + `render(df)` at module level.

To test it we install a fake `streamlit` module (every attribute a MagicMock)
in sys.modules, plus a fake Elasticsearch, then import the module through
importlib. The fake `st` is removed afterwards so the real streamlit isn't
poisoned for the rest of the session.
"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pandas as pd
import pytest


def _magic_widget_mock():
    """MagicMock whose magic dunders resolve side-effect free, so code like
    `TIME_OPTIONS[st.sidebar.selectbox(...)]` and `len(sentiment_filter)`
    works with the mocked return values."""
    m = MagicMock()
    m.__getitem__.return_value = "Last 1 hour"
    m.__iter__.return_value = iter(["POSITIVE", "NEGATIVE", "NEUTRAL"])
    m.__len__.return_value = 3
    m.__bool__.return_value = True
    m.__float__.return_value = 0.0
    m.__int__.return_value = 0
    m.__index__.return_value = 0
    return m


def _install_env(monkeypatch, es_ping: bool):
    """Install fake streamlit + fake Elasticsearch for one test."""
    fake = MagicMock()
    fake.stop.side_effect = SystemExit  # st.stop() -> SystemExit(0)
    # @st.cache_resource must behave as a real decorator (identity), otherwise
    # _make_es becomes a MagicMock and `_make_es(host)` returns a mock ES.
    fake.cache_resource = lambda f: f
    # st.columns(4) must unpack into 4 column containers whose .metric()
    # proxies to st.metric (as real Streamlit containers do), so tests can
    # assert on fake.metric.
    def _make_columns(*a, **k):
        n = (list(a) + [0])[0] or 0
        cols = [MagicMock() for _ in range(min(n, 4))]
        for c in cols:
            c.metric = fake.metric
        return cols

    fake.columns = _make_columns
    fake.sidebar = _magic_widget_mock()
    fake.sidebar.text_input.return_value = "http://localhost:9200"
    fake.sidebar.selectbox.return_value = "Last 1 hour"
    fake.sidebar.multiselect.return_value = ["POSITIVE", "NEGATIVE", "NEUTRAL"]
    fake.sidebar.slider.return_value = 100
    fake.sidebar.toggle.return_value = False

    es = MagicMock()
    es.ping.return_value = es_ping
    # Default search response: no hits. (A bare MagicMock would iterate to
    # [] and produce a 0-column DataFrame, blowing up df["timestamp"].)
    es.search.return_value = {"hits": {"hits": []}}

    # streamlit_app does `from elasticsearch import Elasticsearch` AFTER it
    # was already loaded by an earlier test; patch the elasticsearch module
    # (not the streamlit_app attribute, which may not exist yet), so the
    # module's class binding points at our fake client.
    real_es_mod = sys.modules.get("elasticsearch")
    fake_es_pkg = MagicMock()
    fake_es_pkg.Elasticsearch = lambda *a, **k: es
    sys.modules["elasticsearch"] = fake_es_pkg

    # streamlit_app also does `import plotly.express as px`. Plotly is
    # installed in the venv; a fake avoids real chart-construction (which
    # validates columns and raises on our synthetic data).
    real_px = sys.modules.get("plotly.express")
    fake_px = MagicMock()
    fake_px.pie.return_value = MagicMock()
    fake_px.line.return_value = MagicMock()
    fake_px.bar.return_value = MagicMock()
    fake_px.histogram.return_value = MagicMock()
    sys.modules["plotly.express"] = fake_px

    sys.modules["streamlit"] = fake

    def _restore():
        sys.modules.pop("streamlit", None)
        if real_es_mod is not None:
            sys.modules["elasticsearch"] = real_es_mod
        else:
            sys.modules.pop("elasticsearch", None)
        if real_px is not None:
            sys.modules["plotly.express"] = real_px
        else:
            sys.modules.pop("plotly.express", None)

    return fake, es, _restore


@pytest.fixture
def fake_st_reachable(monkeypatch):
    fake, es, restore = _install_env(monkeypatch, es_ping=True)
    yield fake, es
    restore()


@pytest.fixture
def fake_st_unreachable(monkeypatch):
    fake, es, restore = _install_env(monkeypatch, es_ping=False)
    yield fake, es
    restore()


def _import_app():
    if "src.dashboard.streamlit_app" in sys.modules:
        del sys.modules["src.dashboard.streamlit_app"]
    import src.dashboard.streamlit_app as app
    return app


# =============================================================================
# fetch_data
# =============================================================================

class TestFetchData:
    def test_returns_empty_on_exception(self, fake_st_reachable):
        fake, es = fake_st_reachable
        es.search.side_effect = RuntimeError("cluster down")
        app = _import_app()
        app.es = es
        app.time_delta = None
        app.sentiment_filter = ["POSITIVE", "NEGATIVE", "NEUTRAL"]
        app.num_records = 100

        fake.warning.reset_mock()  # module-level fetch already warned once
        df = app.fetch_data()
        assert isinstance(df, pd.DataFrame)
        assert df.empty
        fake.warning.assert_called_once()

    def test_builds_hits_dataframe(self, fake_st_reachable):
        fake, es = fake_st_reachable
        es.search.return_value = {
            "hits": {"hits": [
                {"_source": {
                    "timestamp": "2026-09-03T10:00:00Z",
                    "sentiment_label": "POSITIVE",
                    "sentiment_score": 0.8,
                    "author": "alice",
                    "body": "great!",
                }},
                {"_source": {
                    "timestamp": "2026-09-03T11:00:00Z",
                    "sentiment_label": "NEGATIVE",
                    "sentiment_score": -0.5,
                    "author": "bob",
                    "body": "bad",
                }},
            ]},
        }
        app = _import_app()
        app.es = es
        app.ES_INDEX = "reddit_sentiment_index"
        app.time_delta = None
        app.sentiment_filter = ["POSITIVE", "NEGATIVE", "NEUTRAL"]
        app.num_records = 100

        df = app.fetch_data()
        assert len(df) == 2
        assert list(df["sentiment_label"]) == ["POSITIVE", "NEGATIVE"]
        # timestamp column converted to datetime with UTC tz
        assert str(df["timestamp"].dtype).startswith("datetime64")

    def test_no_hits_returns_empty(self, fake_st_reachable):
        fake, es = fake_st_reachable
        es.search.return_value = {"hits": {"hits": []}}
        app = _import_app()
        app.es = es
        app.time_delta = None
        app.sentiment_filter = ["POSITIVE", "NEGATIVE", "NEUTRAL"]
        app.num_records = 100

        assert app.fetch_data().empty


# =============================================================================
# render
# =============================================================================

class TestRender:
    def test_render_empty_shows_info(self, fake_st_reachable):
        fake, es = fake_st_reachable
        app = _import_app()
        fake.info.reset_mock()  # module-level import already showed empty info
        app.render(pd.DataFrame())

        fake.info.assert_called_once()
        fake.plotly_chart.assert_not_called()

    def test_render_data_builds_metrics(self, fake_st_reachable):
        fake, es = fake_st_reachable
        app = _import_app()

        df = pd.DataFrame({
            "timestamp": pd.to_datetime(
                ["2026-09-03T10:00:00Z", "2026-09-03T10:00:31Z", "2026-09-03T10:01:00Z"],
                utc=True,
            ),
            "sentiment_label": ["POSITIVE", "NEGATIVE", "NEUTRAL"],
            "sentiment_score": [0.8, -0.5, 0.1],
            "author": ["a", "b", "c"],
            "body": ["x", "y", "z"],
            "subreddit": ["r1", "r2", "r3"],
        })
        app.render(df)

        fake.metric.assert_called()
        titles = [c.args[0] for c in fake.metric.call_args_list]
        assert any("Total" in t for t in titles)
        assert any("Positive" in t for t in titles)
        assert any("Negative" in t for t in titles)
        assert any("Neutral" in t for t in titles)

        # 4 KPI cards + pie + trend line + bar + histogram = >= 4 charts
        assert fake.plotly_chart.call_count >= 4

    def test_render_includes_sentiment_col_in_table(self, fake_st_reachable):
        fake, es = fake_st_reachable
        app = _import_app()
        df = pd.DataFrame({
            "timestamp": pd.to_datetime(["2026-09-03T10:00:00Z"], utc=True),
            "sentiment_label": ["POSITIVE"],
            "sentiment_score": [0.8],
            "author": ["a"],
            "body": ["x"],
            "subreddit": ["r1"],  # render() groupby's on ["subreddit", ...]
        })
        app.render(df)
        captured = [c.args[0] for c in fake.dataframe.call_args_list]
        assert captured, "st.dataframe not called for the table"
        cols = list(captured[0].columns)
        assert "timestamp" in cols
        assert "sentiment" in cols  # emoji-mapped column
        assert "body" in cols


# =============================================================================
# module-level guards
# =============================================================================

class TestModuleGuards:
    def test_es_unreachable_calls_stop(self, fake_st_unreachable):
        """ES unreachable -> st.error + st.stop() (SystemExit), no df render."""
        fake, es = fake_st_unreachable
        with pytest.raises(SystemExit):
            _import_app()
        fake.error.assert_called_once()

    def test_es_ok_imports_and_renders(self, fake_st_reachable):
        """ES reachable -> module import proceeds; fetch_data/render run."""
        fake, es = fake_st_reachable
        es.search.return_value = {"hits": {"hits": []}}
        app = _import_app()
        # empty df -> st.info about no data
        fake.info.assert_called()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])