"""
Streamlit Real-Time Sentiment Dashboard

Thin wrapper that imports the canonical implementation from src/dashboard/.
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from dashboard.streamlit_app import (
    st, pd, px, Elasticsearch, datetime, timedelta, timezone,
    ES_HOST, ES_INDEX, TIME_OPTIONS, COLORS, EMOJI,
    _make_es, fetch_data, render,
)

if __name__ == "__main__":
    df = fetch_data()
    render(df)
    if True:
        import time as _time
        _time.sleep(5)
        st.rerun()
