"""Read-only Unusual Whales client. The API key never leaves this process."""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from equitygex.summary import UNIVERSE, summarize_ticker

API_ROOT = "https://api.unusualwhales.com"
KEY_FILES = (
    Path(r"C:\Users\camel\uw-flow\.env"),
    Path(r"C:\Users\camel\derioption1\.env"),
)


def load_api_key() -> str:
    key = os.getenv("UW_API_KEY", "").strip()
    if key:
        return key
    for path in KEY_FILES:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            if name.strip() == "UW_API_KEY":
                return value.strip().strip('"').strip("'")
    return ""


def _get(path: str, key: str) -> dict:
    request = urllib.request.Request(
        API_ROOT + path,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "User-Agent": "equitygex/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:240]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


HISTORY = "1M"  # daily rows for the previous-day change and the one-month line
LEVELS_SOURCE = "oi"  # same basis as the daily greek exposure (open interest)


def fetch_ticker(group: str, ticker: str, key: str) -> dict:
    exposure = _get(f"/api/stock/{ticker}/greek-exposure?timeframe={HISTORY}", key)
    strikes = _get(f"/api/stock/{ticker}/greek-exposure/strike", key)
    optional = {}
    for name, path in (("quote", f"/api/stock/{ticker}/stock-state"),
                       ("levels", f"/api/stock/{ticker}/gex-levels?source={LEVELS_SOURCE}"),
                       ("expiry", f"/api/stock/{ticker}/greek-exposure/expiry")):
        try:
            optional[name] = _get(path, key)
        except RuntimeError:
            optional[name] = None
    return summarize_ticker(group, ticker, exposure, strikes, optional["quote"], optional["levels"],
                            expiry_payload=optional["expiry"])


def fetch_board(key: str) -> list:
    rows = []
    for group, ticker in UNIVERSE:
        try:
            rows.append(fetch_ticker(group, ticker, key))
        except Exception as exc:
            rows.append(summarize_ticker(group, ticker, None, None, error=str(exc)))
    return rows
