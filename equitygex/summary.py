"""Turn Unusual Whales greek-exposure payloads into one line per ticker.

Field names were checked against live responses on 2026-12-03 (IBIT, COIN, MSTR, BMNR, HOOD, ETHA, BSOL):

- ``/api/stock/{t}/greek-exposure``: ``data[]`` rows with ``date``, ``call_gamma``, ``put_gamma`` (strings;
  put gamma is already negative), oldest first.
- ``/api/stock/{t}/greek-exposure/strike``: ``data[]`` rows with ``strike`` (string), ``call_gex``, ``put_gex``.
- ``/api/stock/{t}/gex-levels?source=oi``: ``call_wall``, ``put_wall``, ``gamma_flip``, ``gamma_magnet`` (strings
  or null), ``nearby_flips``, ``date``, ``time``. ``put_wall`` is null when no strike below spot has positive
  net gamma.
"""

from typing import Iterable, List, Optional

UNIVERSE = (
    ("주식", "COIN"),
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


def _opt(value) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _rows(payload) -> list:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(rows, dict):
        return [rows]
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def exposure_history(payload) -> List[dict]:
    """Daily call/put gamma, oldest first."""
    out = []
    for row in _rows(payload):
        call_gamma, put_gamma = _num(row.get("call_gamma")), _num(row.get("put_gamma"))
        out.append({"date": str(row.get("date") or "")[:10], "call_gamma": call_gamma, "put_gamma": put_gamma,
                    "net_gex": call_gamma + put_gamma})
    out.sort(key=lambda item: item["date"])
    return out


def latest_exposure(payload) -> Optional[dict]:
    rows = _rows(payload)
    return rows[-1] if rows else None


def strike_rows(payload) -> List[dict]:
    parsed = []
    for row in _rows(payload):
        if row.get("strike") in (None, ""):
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
    """Fallback only: price where cumulative net GEX, added from the low strike up, changes sign."""
    cumulative = 0.0
    previous_strike = None
    for row in rows:
        previous = cumulative
        cumulative += row["net_gex"]
        if previous_strike is not None and previous * cumulative < 0:
            span = abs(previous) + abs(cumulative)
            ratio = abs(previous) / span if span else 0.0
            return previous_strike + ratio * (row["strike"] - previous_strike)
        previous_strike = row["strike"]
    return None


def walls(rows: List[dict]) -> tuple:
    """Fallback only: strikes with the largest call GEX and the most negative put GEX."""
    if not rows:
        return None, None
    call_wall = max(rows, key=lambda row: row["call_gex"])["strike"]
    put_wall = min(rows, key=lambda row: row["put_gex"])["strike"]
    return call_wall, put_wall


def gex_levels(payload) -> Optional[dict]:
    """Unusual Whales' own levels (gex-levels endpoint), or None."""
    if not isinstance(payload, dict):
        return None
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not any(k in data for k in ("call_wall", "put_wall", "gamma_flip")):
        return None
    return {
        "call_wall": _opt(data.get("call_wall")),
        "put_wall": _opt(data.get("put_wall")),
        "flip": _opt(data.get("gamma_flip")),
        "magnet": _opt(data.get("gamma_magnet")),
        "nearby_flips": [x for x in (_opt(v) for v in data.get("nearby_flips") or []) if x is not None],
        "time": str(data.get("time") or ""),
        "source": str(data.get("source") or ""),
    }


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


def summarize_ticker(group: str, ticker: str, exposure_payload, strike_payload, quote_payload=None,
                     levels_payload=None, error: str = "") -> dict:
    history = exposure_history(exposure_payload) if exposure_payload else []
    last = history[-1] if history else {"date": "", "call_gamma": 0.0, "put_gamma": 0.0, "net_gex": 0.0}
    prev = history[-2] if len(history) > 1 else None
    strikes = strike_rows(strike_payload) if strike_payload else []
    levels = gex_levels(levels_payload)
    if levels is None:  # levels endpoint failed: estimate from the strike profile, marked as such
        call_wall, put_wall = walls(strikes)
        levels = {"call_wall": call_wall, "put_wall": put_wall, "flip": gamma_flip(strikes), "magnet": None,
                  "nearby_flips": [], "time": "", "source": ""}
        levels_from = "계산" if strikes else ""
    else:
        levels_from = "UW"
    spot = spot_price(quote_payload) if quote_payload else None
    flip = levels["flip"]
    return {
        "group": group,
        "ticker": ticker,
        "error": error,
        "as_of": last["date"],
        "spot": spot,
        "call_gamma": last["call_gamma"],
        "put_gamma": last["put_gamma"],
        "net_gex": last["net_gex"],
        "prev_net_gex": prev["net_gex"] if prev else None,
        "call_wall": levels["call_wall"],
        "put_wall": levels["put_wall"],
        "flip": flip,
        "magnet": levels["magnet"],
        "nearby_flips": levels["nearby_flips"],
        "levels_time": levels["time"],
        "levels_from": levels_from,
        "above_flip": None if spot is None or flip is None else spot >= flip,
        "history": history,
        "strikes": strikes,
    }
