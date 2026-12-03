"""Turn Unusual Whales greek-exposure rows into one line per ticker."""

from typing import Iterable, List, Optional

UNIVERSE = (
    ("주식", "MSTR"),
    ("주식", "BMNR"),
    ("주식", "HOOD"),
    ("ETF", "IBIT"),
    ("ETF", "ETHA"),
    ("ETF", "BSOL"),
)


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def latest_exposure(payload) -> Optional[dict]:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        return rows
    if not isinstance(rows, list) or not rows:
        return None
    return rows[-1] if isinstance(rows[-1], dict) else None


def strike_rows(payload) -> List[dict]:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    parsed = []
    for row in rows:
        if not isinstance(row, dict) or row.get("strike") in (None, ""):
            continue
        call_gex = _num(row.get("call_gex", row.get("call_gamma")))
        put_gex = _num(row.get("put_gex", row.get("put_gamma")))
        parsed.append({
            "strike": _num(row.get("strike")),
            "call_gex": call_gex,
            "put_gex": put_gex,
            "net_gex": call_gex + put_gex,
        })
    parsed.sort(key=lambda item: item["strike"])
    return parsed


def gamma_flip(rows: Iterable[dict]) -> Optional[float]:
    """Price where cumulative net GEX, added from the low strike up, changes sign."""
    ordered = list(rows)
    cumulative = 0.0
    previous_strike = None
    previous = 0.0
    for row in ordered:
        previous = cumulative
        cumulative += row["net_gex"]
        if previous_strike is not None and previous * cumulative < 0:
            span = abs(previous) + abs(cumulative)
            ratio = abs(previous) / span if span else 0.0
            return previous_strike + ratio * (row["strike"] - previous_strike)
        previous_strike = row["strike"]
    return None


def walls(rows: List[dict]) -> tuple:
    if not rows:
        return None, None
    call_wall = max(rows, key=lambda row: row["call_gex"])["strike"]
    put_wall = min(rows, key=lambda row: row["put_gex"])["strike"]
    return call_wall, put_wall


def spot_price(payload) -> Optional[float]:
    data = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return None
    for key in ("close", "price", "last", "prev_close", "mark"):
        if data.get(key) not in (None, ""):
            return _num(data.get(key))
    return None


def summarize_ticker(group: str, ticker: str, exposure_payload, strike_payload, quote_payload=None, error: str = "") -> dict:
    exposure = latest_exposure(exposure_payload) or {}
    strikes = strike_rows(strike_payload)
    call_gamma = _num(exposure.get("call_gamma"))
    put_gamma = _num(exposure.get("put_gamma"))
    call_wall, put_wall = walls(strikes)
    return {
        "group": group,
        "ticker": ticker,
        "error": error,
        "as_of": (exposure.get("date") or "")[:10],
        "spot": spot_price(quote_payload) if quote_payload else None,
        "call_gamma": call_gamma,
        "put_gamma": put_gamma,
        "net_gex": call_gamma + put_gamma,
        "call_wall": call_wall,
        "put_wall": put_wall,
        "flip": gamma_flip(strikes),
        "strikes": strikes,
    }
