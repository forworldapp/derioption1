"""Public DefiLlama and Frankfurter reads. No API key and no Deribit client."""

import json
import urllib.request
from typing import Dict

LLAMA_STABLES = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
LLAMA_PROTOCOLS = "https://api.llama.fi/protocols"
FRANKFURTER = "https://api.frankfurter.app/latest?from=USD"


def _get_json(url: str, timeout: int = 40):
    request = urllib.request.Request(url, headers={"User-Agent": "stablepeg/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_stablecoins() -> list:
    payload = _get_json(LLAMA_STABLES)
    return payload.get("peggedAssets") or []


def fetch_usd_to_foreign() -> Dict[str, float]:
    """Foreign units per 1 USD. Missing currencies are simply absent."""
    payload = _get_json(FRANKFURTER)
    rates = payload.get("rates") or {}
    return {code: float(value) for code, value in rates.items() if value}


def fetch_protocol_tvl() -> Dict[str, float]:
    payload = _get_json(LLAMA_PROTOCOLS)
    tvl = {}
    for protocol in payload:
        slug = protocol.get("slug")
        if not slug:
            continue
        try:
            tvl[slug] = float(protocol.get("tvl") or 0)
        except (TypeError, ValueError):
            continue
    return tvl
