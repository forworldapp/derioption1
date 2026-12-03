"""One tab for the coin-linked stocks and ETFs: summary table, dollar GEX bars, per-ticker detail.

Unusual Whales gamma values are shares per $1 move; everything compared across tickers here is converted to
dollars hedged per 1% move (summary.dollar_1pct). Regime = sign of net gamma (not the flip).
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from equitygex import snapshot
from equitygex.client import fetch_board, load_api_key
from equitygex.summary import FAR, UNIVERSE, dollar_1pct

STRIKE_RANGE = 0.35  # strike profile shows strikes within +-35% of the price
GREEN, RED, GREY = "#48bb78", "#f56565", "#a0aec0"


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_board(key: str) -> list:
    return fetch_board(key)


def _usd(value) -> str:
    if value is None:
        return "—"
    return f"{'+' if value >= 0 else '-'}${abs(value) / 1e6:,.2f}M"


def _shares(value) -> str:
    if value is None:
        return "—"
    return f"{value:+,.0f}주"


def _price(value) -> str:
    if value is None:
        return "—"
    return f"${value:,.2f}"


def _level(value, dist) -> str:
    if value is None:
        return "—"
    if dist is None:
        return _price(value)
    far = " (멂)" if abs(dist) > FAR else ""
    return f"{_price(value)} ({dist:+.0%}){far}"


def _regime(row) -> str:
    return {"양": "양 감마 · 완화", "음": "음 감마 · 확대"}.get(row["regime"], "—")


def _near(row) -> str:
    near = row["near_expiry"]
    if not near:
        return "—"
    share = "" if near.get("share") is None else f" · {near['share']:.0%}"
    dte = "" if near.get("dte") is None else f" ({near['dte']:.0f}일)"
    return f"{near['expiry'][5:]}{dte}{share}"


def _after(row) -> str:
    near = row["near_expiry"]
    if not near or near.get("after_regime") is None:
        return "—"
    flip = " ⚠ 바뀜" if row["regime"] and near["after_regime"] != row["regime"] else ""
    return f"{near['after_regime']} {_usd(near.get('after_usd'))}{flip}"


def _layout(fig, title: str, height: int) -> None:
    fig.update_layout(title=title, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(color="white"), height=height, margin=dict(t=50, b=30),
                      legend=dict(orientation="h", y=-0.15))


def summary_frame(rows: list) -> pd.DataFrame:
    out = []
    for row in rows:
        bad = bool(row["error"])
        out.append({
            "구분": row["group"],
            "티커": row["ticker"],
            "기준일": row["as_of"] or "—",
            "가격": _price(row["spot"]),
            "감마 상태": "—" if bad else _regime(row),
            "순 GEX ($/1%)": "—" if bad else _usd(row["net_usd"]),
            "전일 대비": "—" if bad else _usd(row["change_usd"]),
            "1% 헤지 (주)": "—" if bad else _shares(row["hedge_shares"]),
            "최근 만기 · 비중": "—" if bad else _near(row),
            "만기 지나면": "—" if bad else _after(row),
            "감마 플립": _level(row["flip"], row["flip_dist"]),
            "콜월": _level(row["call_wall"], row["call_wall_dist"]),
            "풋월": _level(row["put_wall"], row["put_wall_dist"]),
            "자석": _price(row["magnet"]),
            "레벨": row["levels_from"] or "—",
            "오류": row["error"],
        })
    return pd.DataFrame(out)


def _net_bars(live: list) -> go.Figure:
    rows = [r for r in live if r["net_usd"] is not None]
    fig = go.Figure(go.Bar(
        x=[r["ticker"] for r in rows],
        y=[r["net_usd"] / 1e6 for r in rows],
        marker_color=[GREEN if r["net_usd"] >= 0 else RED for r in rows],
        text=[r["group"] for r in rows],
        hovertemplate="%{x} (%{text})<br>순 GEX %{y:+,.2f}M$ / 1%<extra></extra>",
    ))
    _layout(fig, "순 GEX — 1% 움직일 때 딜러가 헤지할 금액 (백만 달러)", 340)
    fig.update_yaxes(title="M$ / 1%")
    return fig


def _strike_profile(row: dict) -> go.Figure:
    spot = row["spot"]
    strikes = [s for s in row["strikes"] if abs(s["strike"] / spot - 1) <= STRIKE_RANGE]
    conv = lambda v: dollar_1pct(v, spot) / 1e6  # noqa: E731
    fig = go.Figure()
    fig.add_bar(x=[s["strike"] for s in strikes], y=[conv(s["call_gex"]) for s in strikes], name="콜",
                marker_color=GREEN, opacity=0.75)
    fig.add_bar(x=[s["strike"] for s in strikes], y=[conv(s["put_gex"]) for s in strikes], name="풋",
                marker_color=RED, opacity=0.75)
    fig.add_scatter(x=[s["strike"] for s in strikes], y=[conv(s["net_gex"]) for s in strikes], name="순",
                    mode="lines+markers", line=dict(color="white", width=1.5), marker=dict(size=4))
    for value, label, color in ((spot, "가격", "white"), (row["flip"], "플립", "#ed8936"),
                                (row["call_wall"], "콜월", GREEN), (row["put_wall"], "풋월", RED),
                                (row["magnet"], "자석", "#9f7aea")):
        if value and abs(value / spot - 1) <= STRIKE_RANGE:
            fig.add_vline(x=value, line=dict(color=color, dash="dash", width=1),
                          annotation=dict(text=f"{label} {value:,.2f}", font=dict(color=color, size=11)))
    _layout(fig, f"{row['ticker']} 행사가별 GEX (M$ / 1%, 가격 ±{STRIKE_RANGE:.0%})", 420)
    fig.update_layout(barmode="relative")
    fig.update_xaxes(title="행사가")
    return fig


def _history(row: dict) -> go.Figure:
    hist, spot = row["history"], row["spot"]
    fig = go.Figure()
    for key, name, line in (("net_gex", "순", dict(color="white")), ("call_gamma", "콜", dict(color=GREEN, width=1)),
                            ("put_gamma", "풋", dict(color=RED, width=1))):
        fig.add_scatter(x=[h["date"] for h in hist], y=[dollar_1pct(h[key], spot) / 1e6 for h in hist], name=name,
                        mode="lines+markers" if key == "net_gex" else "lines", line=line)
    fig.add_hline(y=0, line=dict(color=GREY, dash="dot", width=1))
    _layout(fig, f"{row['ticker']} 일별 GEX (M$ / 1%, 현재가로 환산)", 300)
    return fig


def render_equity_gex() -> None:
    st.caption(
        "코인 관련 주식(COIN, MSTR, BMNR, HOOD)과 현물 ETF(IBIT, ETHA, BSOL)의 Unusual Whales 감마 노출입니다. "
        "마켓메이커가 콜을 사고 풋을 판다는 가정이고, 미결제약정 기준이라 장 시작 때 하루 한 번 바뀝니다. "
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
        "순 GEX = 1% 움직일 때 딜러가 헤지로 사고팔 주식의 달러 금액(콜 감마 + 풋 감마, 풋은 음수). Unusual Whales 원값은 "
        "'1달러당 주식 수'라 가격이 다른 종목끼리 비교할 수 없어 달러로 바꿨습니다. 1% 헤지(주) = 같은 양을 주식 수로. "
        "감마 상태는 순 GEX의 부호입니다: 양이면 헤지가 움직임을 누르고(완화), 음이면 키웁니다(확대). 감마 플립은 가격에서 "
        "가장 가까운 0 감마 지점일 뿐 상태 판단에는 쓰지 않습니다(Unusual Whales 권고). 괄호 안은 가격에서의 거리이고, "
        f"{FAR:.0%}보다 멀면 '멂'으로 표시합니다(풋월 $5처럼 의미가 약한 값). 최근 만기 비중 = 가장 가까운 만기가 전체 "
        "감마에서 차지하는 몫(오늘 만기는 제외)이고, '만기 지나면'은 그 만기를 뺀 순 GEX입니다. ⚠ 바뀜이면 그 만기가 지난 뒤 감마 상태가 뒤집힐 수 있습니다(스냅샷에서는 비중을 하루 전체 값과 견줘 어림)."
        + (f" 레벨 계산 시각(UTC): {', '.join(times)}." if times else "")
    )
    if any(r["net_usd"] is None for r in live):
        st.caption("가격을 받지 못한 종목은 달러로 바꿀 수 없어 막대에서 빠집니다.")
    st.plotly_chart(_net_bars(live), use_container_width=True)

    pick = st.radio("종목", [row["ticker"] for row in live], horizontal=True, key="equitygex_pick")
    row = next(r for r in live if r["ticker"] == pick)
    c = st.columns(5)
    c[0].metric("가격", _price(row["spot"]))
    c[1].metric("순 GEX ($/1%)", _usd(row["net_usd"]), None if row["change_usd"] is None else _usd(row["change_usd"]))
    c[2].metric("감마 상태", _regime(row), _shares(row["hedge_shares"]) + " / 1%", delta_color="off")
    c[3].metric("감마 플립", _level(row["flip"], row["flip_dist"]))
    c[4].metric("최근 만기 · 비중", _near(row), None if _after(row) == "—" else "지나면 " + _after(row), delta_color="off")
    c = st.columns(3)
    c[0].metric("콜월", _level(row["call_wall"], row["call_wall_dist"]))
    c[1].metric("풋월", _level(row["put_wall"], row["put_wall_dist"]))
    c[2].metric("자석", _price(row["magnet"]))
    if row["strikes"] and row["spot"]:
        st.plotly_chart(_strike_profile(row), use_container_width=True)
    if len(row["history"]) > 1 and row["spot"]:
        st.plotly_chart(_history(row), use_container_width=True)
    if row["nearby_flips"]:
        st.caption("가격 근처의 0 감마 지점(가까운 순): " + ", ".join(_price(x) for x in row["nearby_flips"])
                   + ". 몇 달러 안에 몰려 있으면 하나의 플립이 결정적이지 않다는 뜻입니다.")
