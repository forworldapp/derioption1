"""One board for the coin-linked stocks and ETFs."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from equitygex.client import fetch_board, load_api_key
from equitygex.summary import UNIVERSE


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_board(key: str) -> list:
    return fetch_board(key)


def _millions(value: float) -> str:
    return f"${value / 1e6:+.1f}M"


def _price(value) -> str:
    if not value:
        return "—"
    return f"${value:,.2f}"


def render_equity_gex() -> None:
    st.caption(
        "Unusual Whales greek-exposure 입니다. 장 시작 때 하루 단위로 갱신되고, "
        "마켓메이커가 콜을 사고 풋을 판다는 가정의 감마입니다. "
        "데리빗 계산과 분리되어 있습니다. 단독 실행은 "
        "streamlit run equitygex/app.py --server.port 8522 입니다."
    )
    key = load_api_key()
    if not key:
        st.warning(
            "Unusual Whales에 접속하지 못했습니다. UW_API_KEY가 환경변수와 "
            "C:/Users/camel/uw-flow/.env 양쪽에 없습니다. "
            "키는 채팅에 붙이지 말고 그 파일에만 넣어 주세요."
        )
        st.dataframe(
            pd.DataFrame([{"구분": group, "티커": ticker, "GEX": "키 없음"} for group, ticker in UNIVERSE]),
            use_container_width=True,
            hide_index=True,
        )
        return
    try:
        rows = _cached_board(key)
    except Exception as exc:
        st.error(f"Unusual Whales 조회에 실패했습니다: {exc}")
        return
    frame = pd.DataFrame([
        {
            "구분": row["group"],
            "티커": row["ticker"],
            "기준일": row["as_of"] or "—",
            "가격": _price(row["spot"]),
            "순 GEX": "—" if row["error"] else _millions(row["net_gex"]),
            "콜 감마": "—" if row["error"] else _millions(row["call_gamma"]),
            "풋 감마": "—" if row["error"] else _millions(row["put_gamma"]),
            "콜월": _price(row["call_wall"]),
            "풋월": _price(row["put_wall"]),
            "플립": _price(row["flip"]),
            "오류": row["error"],
        }
        for row in rows
    ])
    st.dataframe(frame, use_container_width=True, hide_index=True)
    live = [row for row in rows if not row["error"]]
    if not live:
        return
    fig = go.Figure(go.Bar(
        x=[row["ticker"] for row in live],
        y=[row["net_gex"] / 1e6 for row in live],
        marker_color=["#48bb78" if row["net_gex"] >= 0 else "#f56565" for row in live],
        text=[row["group"] for row in live],
        hovertemplate="%{x}<br>순 GEX $%{y:.1f}M<extra></extra>",
    ))
    fig.update_layout(
        title="순 GEX ($M)",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="white"),
        height=360,
        yaxis_title="$M",
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption("양수면 가격이 한 구간에 머물기 쉽고, 음수면 한쪽으로 가면 변동이 커지기 쉬운 추정입니다. 콜월은 콜 감마가 가장 큰 행사가, 풋월은 풋 감마가 가장 음수인 행사가입니다.")
