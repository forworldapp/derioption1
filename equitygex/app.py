"""Standalone Unusual Whales GEX board.

    streamlit run equitygex/app.py --server.port 8522
"""

import streamlit as st

from equitygex.panel import render_equity_gex

st.set_page_config(page_title="Equity ETF GEX", page_icon="📈", layout="wide")
st.title("코인 관련 주식·ETF GEX")
render_equity_gex()
