"""Streamlit panels. Import this from another app, or run stablepeg.app."""

from datetime import datetime

import pandas as pd
import streamlit as st

from stablepeg.analyze import broken, build_rows
from stablepeg.fetch import fetch_protocol_tvl, fetch_stablecoins, fetch_usd_to_foreign

BROKEN_THRESHOLD = 0.01
MIN_SUPPLY_USD = 1_000_000


@st.cache_data(ttl=600, show_spinner=False)
def load_rows() -> list:
    coins = fetch_stablecoins()
    fx = fetch_usd_to_foreign()
    tvl = fetch_protocol_tvl()
    return build_rows(coins, fx, tvl, min_circulating_usd=MIN_SUPPLY_USD)


def _pct(value: float) -> str:
    return f"{value * 100:+.2f}%"


def _usd(value: float) -> str:
    if value >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    return f"${value:,.0f}"


def _frame(rows: list, include_collateral: bool) -> pd.DataFrame:
    records = []
    for row in rows:
        item = {
            "코인": row["symbol"],
            "이름": row["name"],
            "괴리": _pct(row["deviation"]),
            "가격": f"${row['price_usd']:.4f}",
            "패그": f"${row['target_usd']:.4f}",
            "유통량": _usd(row["supply_usd"]),
            "방식": row["mechanism"],
        }
        if include_collateral:
            ratio = row["collateral_ratio"]
            item["담보"] = row["collateral_label"]
            item["TVL/유통"] = f"{ratio:.2f}x" if ratio is not None else "—"
            item["설명"] = row["collateral_note"]
        records.append(item)
    return pd.DataFrame(records)


def _load():
    try:
        rows = load_rows()
        error = None
    except Exception as exc:
        rows = []
        error = exc
    return rows, error


def render_deviation() -> None:
    st.caption(
        "DefiLlama 가격과 Frankfurter 환율입니다. 데리빗 시세와 API 키를 쓰지 않습니다. "
        "유통량 $1M 이상, 고정 패그만 봅니다. 변동 패그(RAI 같은 peggedVAR)는 뺍니다. "
        "단독 실행은 streamlit run stablepeg/app.py --server.port 8521 입니다."
    )
    rows, error = _load()
    if error:
        st.error(f"스테이블 시세를 가져오지 못했습니다: {error}")
        return
    flagged = broken(rows, BROKEN_THRESHOLD)
    c1, c2, c3 = st.columns(3)
    c1.metric("비교한 코인", f"{len(rows)}")
    c2.metric("괴리 1% 이상", f"{len(flagged)}")
    worst = flagged[0]["symbol"] if flagged else "—"
    c3.metric("가장 큰 괴리", worst)
    st.subheader("패깅이 깨진 코인")
    if flagged:
        st.dataframe(_frame(flagged, include_collateral=False), use_container_width=True, hide_index=True)
    else:
        st.info("유통량 $1M 이상에서 패그 괴리 1%를 넘긴 코인이 없습니다.")
    st.subheader("괴리 큰 순")
    st.dataframe(_frame(rows[:25], include_collateral=False), use_container_width=True, hide_index=True)
    st.caption(f"기준 시각 {datetime.now().strftime('%H:%M:%S')}. 시세 캐시는 10분입니다.")


def render_collateral() -> None:
    st.caption(
        "담보 탭은 괴리 순위와 같은 코인을 봅니다. "
        "암호화폐 담보는 연결해 둔 DefiLlama CDP TVL을 유통량으로 나눈 추정입니다. "
        "법정화폐 준비금과 연결하지 않은 코인은 확인 불가로 남깁니다."
    )
    rows, error = _load()
    if error:
        st.error(f"담보 자료를 가져오지 못했습니다: {error}")
        return
    flagged = broken(rows, BROKEN_THRESHOLD) or rows[:25]
    counts = {"sufficient": 0, "short": 0, "none": 0, "unknown": 0}
    for row in flagged:
        counts[row["collateral_status"]] = counts.get(row["collateral_status"], 0) + 1
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("충분", counts["sufficient"])
    c2.metric("부족", counts["short"])
    c3.metric("담보 없음", counts["none"])
    c4.metric("확인 불가", counts["unknown"])
    st.dataframe(_frame(flagged, include_collateral=True), use_container_width=True, hide_index=True)
    short = [row for row in rows if row["collateral_status"] == "short"]
    if short:
        st.subheader("패그는 가까워도 TVL이 유통량보다 작은 코인")
        st.dataframe(_frame(short, include_collateral=True), use_container_width=True, hide_index=True)
