"""Unusual option flow from a public Deribit book and recent trades.

Deribit shows taker side, combos, and block legs. It does not show prints
on other exchanges, so a cross-venue sweep cannot be measured. A burst is
three or more same-side prints within two seconds on this venue.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import log10
from typing import Dict, Iterable, List, Optional


PREMIUM_FLOOR = {"BTC": 500_000.0, "ETH": 150_000.0}
VOL_OI_MIN = 5.0
VOL_OI_STRONG = 20.0
SHARE_MIN = 0.03
SIDE_MIN = 0.70
DTE_MIN = 7
DTE_MAX = 183
OTM_MIN = 0.03
OTM_MAX = 0.30
CONFIRM_HOURS = 18
CONFIRM_RATIO = 0.50
BURST_GAP_MS = 2000
BURST_MIN_PRINTS = 3


@dataclass
class ContractQuote:
    instrument: str
    underlying: str
    expiry: str
    strike: float
    option_type: str
    volume: float
    open_interest: float
    mark_price: float
    index_price: float
    dte: int


def premium_floor(underlying: str) -> float:
    return PREMIUM_FLOOR.get(underlying.upper(), 250_000.0)


def inverse_premium_usd(price: float, amount: float, index_price: float) -> float:
    """Inverse option premium in USD. Price and amount are in the coin."""
    if price <= 0 or amount <= 0 or index_price <= 0:
        return 0.0
    return price * amount * index_price


def otm_fraction(spot: float, strike: float, option_type: str) -> float:
    """Positive is out of the money. Negative is in the money."""
    if spot <= 0 or strike <= 0:
        return 0.0
    if option_type.upper() == "P":
        return (spot - strike) / spot
    return (strike - spot) / spot


def breakeven_index(strike: float, premium_coin: float, option_type: str) -> float:
    """Spot where the inverse payoff equals the coin premium paid."""
    if strike <= 0 or premium_coin < 0:
        return 0.0
    if option_type.upper() == "C":
        denom = 1.0 - premium_coin
        if denom <= 0:
            return 0.0
        return strike / denom
    return strike / (1.0 + premium_coin)


def _share(items: List[dict], pred) -> float:
    total = sum(item["premium"] for item in items)
    if total <= 0:
        return 0.0
    return sum(item["premium"] for item in items if pred(item)) / total


def burst_share(items: List[dict]) -> float:
    ordered = sorted(items, key=lambda item: item["ts"])
    groups: List[List[dict]] = []
    current: List[dict] = []
    for item in ordered:
        side = item["side"]
        if side not in ("buy", "sell") or item["premium"] <= 0:
            continue
        if current and side == current[-1]["side"] and item["ts"] - current[-1]["ts"] <= BURST_GAP_MS:
            current.append(item)
        else:
            if len(current) >= BURST_MIN_PRINTS:
                groups.append(current)
            current = [item]
    if len(current) >= BURST_MIN_PRINTS:
        groups.append(current)
    burst_premium = sum(item["premium"] for group in groups for item in group)
    total = sum(item["premium"] for item in items)
    if total <= 0:
        return 0.0
    return burst_premium / total


def summarize_trades(trades: Iterable[dict]) -> dict:
    items = []
    for trade in trades:
        items.append({
            "ts": int(trade.get("timestamp") or 0),
            "side": trade.get("direction") or "",
            "premium": inverse_premium_usd(
                float(trade.get("price") or 0),
                float(trade.get("amount") or 0),
                float(trade.get("index_price") or 0),
            ),
            "combo": bool(trade.get("combo_id") or trade.get("combo_trade_id")),
            "multi": int(trade.get("block_trade_leg_count") or 0) >= 2,
            "block": bool(trade.get("block_trade_id") or trade.get("block_rfq_id")),
            "liq": bool(trade.get("liquidation")),
        })
    return {
        "premium_usd": sum(item["premium"] for item in items),
        "buy_ratio": _share(items, lambda item: item["side"] == "buy"),
        "sell_ratio": _share(items, lambda item: item["side"] == "sell"),
        "combo_ratio": _share(items, lambda item: item["combo"]),
        "multi_leg_ratio": _share(items, lambda item: item["multi"]),
        "block_ratio": _share(items, lambda item: item["block"]),
        "burst_ratio": burst_share(items),
        "liquidation_ratio": _share(items, lambda item: item["liq"]),
        "trade_count": len(items),
    }


def _clip(value: float, cap: float) -> float:
    return max(0.0, min(cap, value))


def score_flow(
    vol_oi: Optional[float],
    premium_usd: float,
    share: float,
    buy_ratio: Optional[float],
    sell_ratio: Optional[float],
    burst_ratio: Optional[float],
    combo_ratio: float,
    multi_leg_ratio: float,
    liquidation_ratio: float,
    dte: int,
    otm: float,
    roll: bool,
) -> float:
    if vol_oi is None:
        vol_pts = 28.0 if premium_usd > 0 else 0.0
    else:
        vol_pts = _clip(log10(max(vol_oi, 1.0)) * 16.0, 40.0)
    prem_pts = _clip(log10(max(premium_usd, 1.0)) * 3.2, 25.0) if premium_usd > 0 else 0.0
    share_pts = _clip(share * 120.0, 15.0)
    side_pts = 0.0
    if buy_ratio is not None and sell_ratio is not None:
        dominant = max(buy_ratio, sell_ratio)
        side_pts = dominant * (15.0 if dominant >= SIDE_MIN else 5.0)
    burst_pts = 0.0 if burst_ratio is None else _clip(burst_ratio * 12.0, 10.0)
    penalty = combo_ratio * 20.0 + multi_leg_ratio * 15.0 + liquidation_ratio * 20.0
    if dte < DTE_MIN:
        penalty += 15.0
    elif dte > DTE_MAX:
        penalty += 8.0
    if otm < -0.05:
        penalty += 18.0
    elif otm < OTM_MIN or otm > OTM_MAX:
        penalty += 10.0
    if roll:
        penalty += 12.0
    return round(vol_pts + prem_pts + share_pts + side_pts + burst_pts - penalty, 1)


def confirm_open_interest(
    first_seen: datetime,
    oi_then: float,
    volume_then: float,
    oi_now: float,
    now: datetime,
) -> tuple:
    """Promote a candidate only after open interest actually grows."""
    if now - first_seen < timedelta(hours=CONFIRM_HOURS):
        return "pending", f"{CONFIRM_HOURS}시간이 지나야 미결제 증가로 신규 여부를 확인합니다."
    growth = oi_now - oi_then
    if volume_then > 0 and growth >= CONFIRM_RATIO * volume_then:
        return "confirmed", "미결제가 당시 거래량의 절반 이상 늘었습니다."
    if growth <= 0:
        return "dropped", "미결제가 늘지 않아 청산이거나 하루 거래로 끝났습니다."
    return "dropped", "미결제 증가가 당시 거래량의 절반보다 작습니다."


def _side_label(buy_ratio: Optional[float], sell_ratio: Optional[float]) -> str:
    if buy_ratio is None or sell_ratio is None:
        return ""
    if buy_ratio >= sell_ratio:
        return "buy"
    return "sell"


def _mark_roll(rows: List[dict]) -> None:
    groups: Dict[tuple, List[dict]] = {}
    for row in rows:
        if row["volume"] <= 0:
            continue
        groups.setdefault((row["strike"], row["option_type"]), []).append(row)
    for group in groups.values():
        active = [row for row in group if (row["vol_oi"] or 0) >= 3 and row["volume"] > 0]
        if len(active) < 2:
            continue
        active.sort(key=lambda row: row["volume"], reverse=True)
        top, second = active[0], active[1]
        larger = max(top["volume"], second["volume"])
        if larger <= 0:
            continue
        if min(top["volume"], second["volume"]) / larger >= 0.6:
            for row in (top, second):
                row["roll"] = True


def _rescore(row: dict) -> None:
    row["score"] = score_flow(
        row["vol_oi"],
        row["premium_usd"],
        row["premium_share"],
        row["buy_ratio"],
        row["sell_ratio"],
        row["burst_ratio"],
        row["combo_ratio"],
        row["multi_leg_ratio"],
        row["liquidation_ratio"],
        row["dte"],
        row["otm"],
        row["roll"],
    )


def _noise_reasons(row: dict) -> List[str]:
    reasons = []
    if row["dte"] < DTE_MIN:
        reasons.append("만기 7일 미만")
    elif row["dte"] > DTE_MAX:
        reasons.append("만기 6개월 초과")
    if row["otm"] < -0.05:
        reasons.append("깊은 내가격")
    elif row["otm"] < OTM_MIN or row["otm"] > OTM_MAX:
        reasons.append("외가격 3~30% 밖")
    if row["roll"]:
        reasons.append("다른 만기와 수량이 비슷함")
    if row["combo_ratio"] >= 0.35:
        reasons.append("콤보 비중 높음")
    if row["multi_leg_ratio"] >= 0.35:
        reasons.append("여러 다리 블록")
    if row["liquidation_ratio"] >= 0.25:
        reasons.append("청산 체결")
    return reasons


def _size_ok(row: dict) -> bool:
    floor = premium_floor(row["underlying"])
    return (
        (row["vol_oi"] or 0) >= VOL_OI_MIN
        or row["vol_oi"] is None and row["volume"] > 0
        or row["premium_usd"] >= floor * 0.25
        or row["premium_share"] >= SHARE_MIN
    )


def _screen_reasons(row: dict) -> List[str]:
    floor = premium_floor(row["underlying"])
    reasons = []
    strong = row["vol_oi"] is not None and row["vol_oi"] >= VOL_OI_STRONG
    if row["vol_oi"] is not None and row["vol_oi"] < VOL_OI_MIN:
        reasons.append("거래량/미결제 5배 미만")
    if row["premium_usd"] < floor and not (strong and row["premium_usd"] >= floor * 0.25):
        reasons.append("프리미엄 기준 미달")
    if row["premium_share"] < SHARE_MIN and not strong:
        reasons.append("하루 비중 3% 미만")
    return reasons


def classify(row: dict) -> str:
    if not _size_ok(row):
        return "규모 미달"
    reasons = _screen_reasons(row) + _noise_reasons(row)
    if reasons:
        return "제외: " + ", ".join(reasons)
    if row["buy_ratio"] is None:
        return "규모 후보"
    dominant = max(row["buy_ratio"], row["sell_ratio"])
    if dominant < SIDE_MIN:
        return "제외: 체결 방향이 한쪽으로 70%가 아님"
    return "1차 통과"


def scan_chain(
    quotes: List[ContractQuote],
    prior_oi: Optional[Dict[str, float]] = None,
    trade_stats: Optional[Dict[str, dict]] = None,
    spot: float = 0.0,
) -> List[dict]:
    prior_oi = prior_oi or {}
    trade_stats = trade_stats or {}
    draft = []
    for quote in quotes:
        if quote.volume <= 0 and quote.open_interest <= 0:
            continue
        mark_premium = inverse_premium_usd(quote.mark_price, quote.volume, quote.index_price or spot)
        draft.append((quote, mark_premium))
    book_premium = sum(premium for _, premium in draft)
    rows = []
    for quote, mark_premium in draft:
        baseline = prior_oi.get(quote.instrument)
        if baseline is None:
            baseline = quote.open_interest
            baseline_source = "current"
        else:
            baseline_source = "snapshot"
        if baseline > 0:
            vol_oi = quote.volume / baseline
        elif quote.volume > 0:
            vol_oi = None
        else:
            vol_oi = 0.0
        stats = trade_stats.get(quote.instrument) or {}
        known = int(stats.get("trade_count") or 0) > 0
        buy_ratio = stats.get("buy_ratio") if known else None
        sell_ratio = stats.get("sell_ratio") if known else None
        row = {
            "instrument": quote.instrument,
            "underlying": quote.underlying,
            "expiry": quote.expiry,
            "strike": quote.strike,
            "option_type": quote.option_type,
            "dte": quote.dte,
            "volume": quote.volume,
            "open_interest": quote.open_interest,
            "oi_baseline": baseline if baseline_source == "snapshot" else quote.open_interest,
            "baseline_source": baseline_source,
            "vol_oi": vol_oi,
            "premium_usd": mark_premium,
            "premium_share": (mark_premium / book_premium) if book_premium else 0.0,
            "mark_price": quote.mark_price,
            "index_price": quote.index_price or spot,
            "otm": otm_fraction(spot, quote.strike, quote.option_type),
            "buy_ratio": buy_ratio,
            "sell_ratio": sell_ratio,
            "burst_ratio": stats.get("burst_ratio") if known else None,
            "combo_ratio": stats.get("combo_ratio") or 0.0 if known else 0.0,
            "multi_leg_ratio": stats.get("multi_leg_ratio") or 0.0 if known else 0.0,
            "block_ratio": stats.get("block_ratio") if known else None,
            "liquidation_ratio": stats.get("liquidation_ratio") or 0.0 if known else 0.0,
            "trade_count": int(stats.get("trade_count") or 0),
            "trade_premium_usd": stats.get("premium_usd") or 0.0,
            "side": _side_label(buy_ratio, sell_ratio),
            "roll": False,
            "breakeven": breakeven_index(quote.strike, quote.mark_price, quote.option_type),
            "score": 0.0,
            "label": "",
        }
        rows.append(row)
    _mark_roll(rows)
    for row in rows:
        _rescore(row)
        row["label"] = classify(row)
        row["note"] = row["label"]
    rows.sort(key=lambda row: (row["label"] == "1차 통과", row["score"]), reverse=True)
    return rows


def instruments_for_trades(rows: List[dict], limit: int = 8) -> List[str]:
    """Pull prints for the largest premiums and the highest volume/OI ratios."""
    by_premium = [
        row for row in rows
        if row["premium_usd"] >= premium_floor(row["underlying"]) * 0.25 or row["premium_share"] >= SHARE_MIN
    ]
    by_premium.sort(key=lambda row: row["premium_usd"], reverse=True)
    by_ratio = [
        row for row in rows
        if (row["vol_oi"] is None or (row["vol_oi"] or 0) >= VOL_OI_MIN) and row["premium_usd"] >= 25_000
    ]
    by_ratio.sort(key=lambda row: row["vol_oi"] or 0, reverse=True)
    names = []
    for row in by_premium[:5] + by_ratio[:4]:
        if row["instrument"] not in names:
            names.append(row["instrument"])
    return names[:limit]


def gex_notes(rows: List[dict], expiry: str, limit: int = 4) -> List[dict]:
    chosen = [
        row for row in rows
        if row["expiry"] == expiry and row["label"] == "1차 통과"
    ]
    chosen.sort(key=lambda row: row["score"], reverse=True)
    notes = []
    for row in chosen[:limit]:
        kind = "풋" if row["option_type"].upper() == "P" else "콜"
        if row["side"] == "buy" and row["option_type"].upper() == "P":
            effect = "미결제 증가 시 양(+) 감마"
        elif row["side"] == "buy":
            effect = "미결제 증가 시 음(−) 감마"
        elif row["side"] == "sell":
            effect = "고객 매도라 딜러 숏 가정과 반대일 수 있음"
        else:
            effect = "방향은 체결을 더 본 뒤"
        notes.append({
            "strike": row["strike"],
            "label": f"{row['strike']:,.0f}{row['option_type']} {kind} {effect}",
        })
    return notes


def status_for_ledger(row: dict, existing: Optional[dict], snapshot_time: Optional[datetime], now: datetime) -> dict:
    """Freeze the baseline on the first save, then judge open-interest growth."""
    tracked = dict(row)
    if existing is None:
        if row["baseline_source"] == "snapshot" and snapshot_time is not None:
            status, note = confirm_open_interest(
                snapshot_time, row["oi_baseline"], row["volume"], row["open_interest"], now
            )
            tracked["first_seen_at"] = snapshot_time
        else:
            status, note = "pending", "이전 미결제 스냅샷이 없습니다. 지금 수량을 기준으로 다음 확인을 기다립니다."
            tracked["first_seen_at"] = now
    else:
        status, note = confirm_open_interest(
            datetime.fromisoformat(existing["first_seen"]),
            existing["oi_at_scan"] or 0,
            existing["volume_at_scan"] or 0,
            row["open_interest"],
            now,
        )
    tracked["ledger_status"] = status
    tracked["ledger_note"] = note
    return tracked
