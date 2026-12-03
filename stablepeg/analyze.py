"""Peg deviation and collateral status. No network and no exchange imports."""

from typing import Dict, Iterable, List, Optional


# Frankfurter quotes these as units of foreign currency per 1 USD.
PEG_CURRENCY = {
    "peggedEUR": "EUR",
    "peggedJPY": "JPY",
    "peggedGBP": "GBP",
    "peggedCHF": "CHF",
    "peggedCAD": "CAD",
    "peggedAUD": "AUD",
    "peggedCNY": "CNY",
    "peggedSGD": "SGD",
    "peggedHKD": "HKD",
    "peggedKRW": "KRW",
    "peggedTRY": "TRY",
    "peggedMXN": "MXN",
    "peggedPHP": "PHP",
    "peggedZAR": "ZAR",
    "peggedMYR": "MYR",
    "peggedIDR": "IDR",
    "peggedINR": "INR",
    "peggedBRL": "BRL",
    "peggedREAL": "BRL",
    "peggedNZD": "NZD",
    "peggedSEK": "SEK",
    "peggedNOK": "NOK",
    "peggedTHB": "THB",
    "peggedPLN": "PLN",
    "peggedILS": "ILS",
}

# DefiLlama CDP slug whose TVL is used as a collateral estimate.
# Fiat issuers are intentionally absent: their reserves are not this TVL.
COLLATERAL_SLUGS = {
    "DAI": "maker",
    "USDS": "sky-lending",
    "LUSD": "liquity-v1",
    "BOLD": "liquity-v2",
    "CRVUSD": "crvusd",
    "GHO": "gho",
    "FRAX": "frax",
    "USDD": "usdd",
    "MIM": "abracadabra",
    "SUSD": "synthetix",
    "ALUSD": "alchemix",
    "DOLA": "inverse-finance-frontier",
    "USR": "resolv",
    "EUSD": "ethena-usde",
}


def normalize_mechanism(value: Optional[str]) -> str:
    text = (value or "").strip().lower().replace("crytpo", "crypto")
    if text in ("fiat-backed", "crypto-backed", "algorithmic"):
        return text
    return text or "unknown"


def peg_target_usd(peg_type: Optional[str], usd_to_foreign: Dict[str, float]) -> Optional[float]:
    """USD value of one unit of the peg. Floating pegs return None."""
    if peg_type == "peggedUSD":
        return 1.0
    if not peg_type or peg_type == "peggedVAR":
        return None
    code = PEG_CURRENCY.get(peg_type)
    per_usd = usd_to_foreign.get(code) if code else None
    if not per_usd:
        return None
    return 1.0 / float(per_usd)


def deviation(price_usd: Optional[float], target_usd: Optional[float]) -> Optional[float]:
    if price_usd is None or target_usd is None or target_usd <= 0 or price_usd <= 0:
        return None
    return (price_usd - target_usd) / target_usd


def circulating_units(circulating: Optional[dict]) -> float:
    if not isinstance(circulating, dict):
        return 0.0
    total = 0.0
    for value in circulating.values():
        try:
            total += float(value or 0)
        except (TypeError, ValueError):
            continue
    return total


def collateral_status(mechanism: str, ratio: Optional[float]) -> Dict[str, str]:
    """Classify backing. Ratio is protocol TVL / circulating USD, when known."""
    mech = normalize_mechanism(mechanism)
    if mech == "algorithmic":
        return {
            "status": "none",
            "label": "담보 없음",
            "note": "알고리즘 구조라 담보 잔액이 없습니다.",
        }
    if mech == "fiat-backed":
        return {
            "status": "unknown",
            "label": "확인 불가",
            "note": "법정화폐 준비금은 발행사 attestations라 이 피드로는 확인하지 않습니다.",
        }
    if mech != "crypto-backed":
        return {
            "status": "unknown",
            "label": "확인 불가",
            "note": "담보 방식을 구분하지 못했습니다.",
        }
    if ratio is None:
        return {
            "status": "unknown",
            "label": "확인 불가",
            "note": "이 코인에 연결한 온체인 담보 TVL이 없습니다.",
        }
    if ratio >= 1:
        return {
            "status": "sufficient",
            "label": "충분",
            "note": "연결한 프로토콜 TVL이 유통량 이상입니다. 담보 구성과 다를 수 있습니다.",
        }
    return {
        "status": "short",
        "label": "부족",
        "note": "연결한 프로토콜 TVL이 유통량보다 적습니다.",
    }


def _ratio(symbol: str, circulating_usd: float, protocol_tvl: Dict[str, float]) -> Optional[float]:
    slug = COLLATERAL_SLUGS.get((symbol or "").upper())
    if not slug or circulating_usd <= 0:
        return None
    tvl = protocol_tvl.get(slug)
    if tvl is None:
        return None
    return float(tvl) / circulating_usd


def build_rows(
    coins: Iterable[dict],
    usd_to_foreign: Dict[str, float],
    protocol_tvl: Optional[Dict[str, float]] = None,
    min_circulating_usd: float = 1_000_000,
) -> List[dict]:
    """Rank coins that have a fixed peg and a live USD price."""
    protocol_tvl = protocol_tvl or {}
    rows = []
    for coin in coins:
        target = peg_target_usd(coin.get("pegType"), usd_to_foreign)
        price = coin.get("price")
        try:
            price = float(price) if price is not None else None
        except (TypeError, ValueError):
            price = None
        gap = deviation(price, target)
        if target is None or gap is None:
            continue
        units = circulating_units(coin.get("circulating"))
        supply_usd = units * target
        if supply_usd < min_circulating_usd:
            continue
        mechanism = normalize_mechanism(coin.get("pegMechanism"))
        ratio = _ratio(coin.get("symbol") or "", supply_usd, protocol_tvl) if mechanism == "crypto-backed" else None
        backing = collateral_status(mechanism, ratio)
        rows.append({
            "symbol": coin.get("symbol") or "",
            "name": coin.get("name") or "",
            "peg_type": coin.get("pegType") or "",
            "mechanism": mechanism,
            "price_usd": price,
            "target_usd": target,
            "deviation": gap,
            "abs_deviation": abs(gap),
            "supply_usd": supply_usd,
            "collateral_ratio": ratio,
            "collateral_status": backing["status"],
            "collateral_label": backing["label"],
            "collateral_note": backing["note"],
        })
    rows.sort(key=lambda row: row["abs_deviation"], reverse=True)
    return rows


def broken(rows: List[dict], threshold: float = 0.01) -> List[dict]:
    return [row for row in rows if row["abs_deviation"] >= threshold]
