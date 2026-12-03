"""Standalone stablecoin peg app. Does not start the Deribit dashboard.

    streamlit run stablepeg/app.py --server.port 8521
"""

import streamlit as st

from stablepeg.panel import render_collateral, render_deviation

st.set_page_config(page_title="Stablecoin Peg", page_icon="🪙", layout="wide")
st.title("스테이블코인 패그")
st.caption("이 화면은 데리빗 옵션 대시보드와 코드가 분리되어 있습니다. 설정에서 탭만 끼우거나 뺍니다.")

deviation_tab, collateral_tab = st.tabs(["괴리율", "담보"])
with deviation_tab:
    render_deviation()
with collateral_tab:
    render_collateral()
