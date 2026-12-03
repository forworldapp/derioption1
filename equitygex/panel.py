"""One tab for the coin-linked stocks and ETFs: summary table, net GEX bars, per-ticker strike profile."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from equitygex.client import fetch_board, load_api_key
from equitygex import snapshot
from equitygex.summary import UNIVERSE

STRIKE_RANGE = 0.35  # strike profile shows strikes within +-35% of the price
GREEN, RED, GREY = "#48bb78", "#f56565", "#a0aec0"


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_board(key: str) -> list:
    return fetch_board(key)


def _gex(value) -> str:
    if value is None:
        return "—"
    return f"{value / 1e6:+,.2f}M"


def _price(value) -> str:
    if value is None:
        return "—"
    return f"${value:,.2f}"


def _layout(fig, title: str, height: int) -> None:
    fig.update_layout(title=title, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(color="white"), height=height, margin=dict(t=50, b=30),
                      legend=dict(orientation="h", y=-0.15))


def summary_frame(rows: list) -> pd.DataFrame:
    out = []
    for row in rows:
        bad = bool(row["error"])
        change = None if bad or row["prev_net_gex"] is None else row["net_gex"] - row["prev_net_gex"]
        pos = row["above_flip"]
        out.append({
            "구분": row["group"],
            "티커": row["ticker"],
            "기준일": row["as_of"] or "—",
            "가격": _price(row["spot"]),
            "순 GEX": "—" if bad else _gex(row["net_gex"]),
            "전일 대비": _gex(change) if change is not None else "—",
            "콜 감마": "—" if bad else _gex(row["call_gamma"]),
            "풋 감마": "—" if bad else _gex(row["put_gamma"]),
            "감마 플립": _price(row["flip"]),
            "가격 위치": "—" if pos is None else ("플립 위" if pos else "플립 아래"),
            "콜월": _price(row["call_wall"]),
            "풋월": _price(row["put_wall"]),
            "자석": _price(row["magnet"]),
            "레벨": row["levels_from"] or "—",
            "오류": row["error"],
        })
    return pd.DataFrame(out)


def _net_bars(live: list) -> go.Figure:
    fig = go.Figure(go.Bar(
        x=[row["ticker"] for row in live],
        y=[row["net_gex"] / 1e6 for row in live],
        marker_color=[GREEN if row["net_gex"] >= 0 else RED for row in live],
        text=[row["group"] for row in live],
        hovertemplate="%{x} (%{text})<br>순 GEX %{y:+,.2f}M<extra></extra>",
    ))
    _layout(fig, "순 GEX (콜 감마 + 풋 감마, 백만)", 340)
    fig.update_yaxes(title="M")
    return fig


def _strike_profile(row: dict) -> go.Figure:
    strikes = row["strikes"]
    spot = row["spot"]
    if spot:
        strikes = [s for s in strikes if abs(s["strike"] / spot - 1) <= STRIKE_RANGE]
    fig = go.Figure()
    fig.add_bar(x=[s["strike"] for s in strikes], y=[s["call_gex"] / 1e6 for s in strikes], name="콜 GEX",
                marker_color=GREEN, opacity=0.75)
    fig.add_bar(x=[s["strike"] for s in strikes], y=[s["put_gex"] / 1e6 for s in strikes], name="풋 GEX",
                marker_color=RED, opacity=0.75)
    fig.add_scatter(x=[s["strike"] for s in strikes], y=[s["net_gex"] / 1e6 for s in strikes], name="순 GEX",
                    mode="lines+markers", line=dict(color="white", width=1.5), marker=dict(size=4))
    for value, label, color in ((spot, "가격", "white"), (row["flip"], "플립", "#ed8936"),
                                (row["call_wall"], "콜월", GREEN), (row["put_wall"], "풋월", RED),
                                (row["magnet"], "자석", "#9f7aea")):
        if value:
            fig.add_vline(x=value, line=dict(color=color, dash="dash", width=1),
                          annotation=dict(text=f"{label} {value:,.2f}", font=dict(color=color, size=11)))
    _layout(fig, f"{row['ticker']} 행사가별 GEX (백만, 가격 ±{STRIKE_RANGE:.0%})", 420)
    fig.update_layout(barmode="relative")
    fig.update_xaxes(title="행사가")
    return fig


def _history(row: dict) -> go.Figure:
    hist = row["history"]
    fig = go.Figure()
    fig.add_scatter(x=[h["date"] for h in hist], y=[h["net_gex"] / 1e6 for h in hist], name="순 GEX",
                    mode="lines+markers", line=dict(color="white"))
    fig.add_scatter(x=[h["date"] for h in hist], y=[h["call_gamma"] / 1e6 for h in hist], name="콜 감마",
                    mode="lines", line=dict(color=GREEN, width=1))
    fig.add_scatter(x=[h["date"] for h in hist], y=[h["put_gamma"] / 1e6 for h in hist], name="풋 감마",
                    mode="lines", line=dict(color=RED, width=1))
    fig.add_hline(y=0, line=dict(color=GREY, dash="dot", width=1))
    _layout(fig, f"{row['ticker']} 일별 감마 (최근 1개월, 백만)", 300)
    return fig


def render_equity_gex() -> None:
    st.caption(
        "코인 관련 주식(COIN, MSTR, BMNR, HOOD)과 현물 ETF(IBIT, ETHA, BSOL)의 Unusual Whales 감마 노출입니다. "
        "마켓메이커가 콜을 사고 풋을 판다는 가정의 값이고, 미결제약정 기준이라 장 시작 때 하루 한 번 바뀝니다. "
        "데리빗 계산과 분리되어 있습니다. 단독 실행: streamlit run equitygex/app.py --server.port 8522"
    )
    key = load_api_key()
    if key:
        try:
            rows = _cached_board(key)
        except Exception as exc:
            st.error(f"Unusual Whales 조회에 실패했습니다: {exc}")
            return
    else:
        snap = snapshot.load()
        if snap is None:
            st.warning(
                "Unusual Whales API 키도, Claude가 받아 둔 스냅샷도 없어 숫자를 보여 주지 않습니다. UW_API_KEY를 "
                "환경변수나 C:/Users/camel/uw-flow/.env 에 한 줄로 넣거나(키는 채팅에 붙이지 마세요), Claude에게 "
                "'GEX 갱신해'라고 하면 스냅샷이 생깁니다."
            )
            st.dataframe(pd.DataFrame([{"구분": g, "티커": t, "GEX": "키 없음"} for g, t in UNIVERSE]),
                         use_container_width=True, hide_index=True)
            return
        rows = snapshot.board(snap)
        age = snapshot.age_hours(snap)
        ts = snapshot.fetched_at(snap)
        when = "시각 불명" if ts is None else f"{ts:%Y-%m-%d %H:%M} UTC, {age:.0f}시간 전"
        msg = (f"스냅샷 모드: API 키가 없어 Claude가 Unusual Whales 커넥터로 받아 둔 값을 보여 줍니다({when}). "
               "대시보드가 스스로 갱신하지 않습니다. 새 값은 Claude에게 'GEX 갱신해'라고 하세요. "
               "행사가별 그래프는 스냅샷에 없습니다.")
        if age is not None and age > snapshot.STALE_HOURS:
            st.warning(msg + f" {snapshot.STALE_HOURS}시간이 넘은 값입니다.")
        else:
            st.info(msg)

    st.dataframe(summary_frame(rows), use_container_width=True, hide_index=True)
    live = [row for row in rows if not row["error"]]
    if not live:
        return
    times = sorted({row["levels_time"][:16].replace("T", " ") for row in live if row["levels_time"]})
    st.caption(
        "순 GEX = 콜 감마 + 풋 감마(풋은 음수). 양수면 헤지가 움직임을 누르고, 음수면 키우는 쪽입니다. "
        "감마 플립·콜월·풋월·자석은 Unusual Whales gex-levels(미결제 기준)입니다. 콜월 = 가격 위에서 순 감마가 가장 큰 "
        "행사가(저항), 풋월 = 가격 아래에서 가장 큰 행사가(지지, 없으면 —), 자석 = 절댓값이 가장 큰 행사가. "
        "'레벨'이 계산이면 그 호출이 실패해 행사가 분포로 어림한 값입니다. 종목마다 규모가 달라 크기보다 부호와 "
        "가격·플립의 위치를 비교하세요." + (f" 레벨 계산 시각(UTC): {', '.join(times)}." if times else "")
    )
    st.plotly_chart(_net_bars(live), use_container_width=True)

    pick = st.radio("종목", [row["ticker"] for row in live], horizontal=True, key="equitygex_pick")
    row = next(r for r in live if r["ticker"] == pick)
    c = st.columns(5)
    c[0].metric("가격", _price(row["spot"]))
    c[1].metric("순 GEX", _gex(row["net_gex"]),
                None if row["prev_net_gex"] is None else _gex(row["net_gex"] - row["prev_net_gex"]))
    c[2].metric("감마 플립", _price(row["flip"]),
                None if row["above_flip"] is None else ("가격이 위" if row["above_flip"] else "가격이 아래"),
                delta_color="normal" if row["above_flip"] else "inverse")
    c[3].metric("콜월 / 풋월", f"{_price(row['call_wall'])} / {_price(row['put_wall'])}")
    c[4].metric("자석", _price(row["magnet"]))
    if row["strikes"]:
        st.plotly_chart(_strike_profile(row), use_container_width=True)
    if len(row["history"]) > 1:
        st.plotly_chart(_history(row), use_container_width=True)
    if row["nearby_flips"]:
        st.caption("가격 근처의 다른 0 감마 지점: " + ", ".join(_price(x) for x in row["nearby_flips"]))
