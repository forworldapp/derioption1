"""Snapshot file for running the GEX tab without an Unusual Whales API key.

Claude fills ``data/equitygex_snapshot.json`` from the Unusual Whales connector when asked
("GEX 갱신해"). The dashboard only reads it, and only when no API key is set. The file holds the
summary values per ticker (daily gamma, gex-levels, last price); the per-strike profile is not
copied, so the strike chart is absent in snapshot mode. The file is gitignored (Unusual Whales data).

Format::

    {"fetched_at": "2026-12-03T18:40:00Z", "source": "...",
     "tickers": {"IBIT": {"group": "ETF",
                          "exposure": [{"date": "2026-12-02", "call_gamma": "...", "put_gamma": "..."}, ...],
                          "levels": {<gex-levels response>},
                          "close": 29.395, "close_date": "2026-12-03"}}}

Check what is in the file:  python -m equitygex.snapshot
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from equitygex.summary import UNIVERSE, summarize_ticker

SNAPSHOT_PATH = Path(__file__).resolve().parents[1] / "data" / "equitygex_snapshot.json"
STALE_HOURS = 30  # older than this: more than one session behind


def load(path: Path = SNAPSHOT_PATH) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("tickers"), dict) else None


def fetched_at(snap: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(snap.get("fetched_at", "")).replace("Z", "+00:00"))
    except ValueError:
        return None


def age_hours(snap: dict, now: Optional[datetime] = None) -> Optional[float]:
    ts = fetched_at(snap)
    if ts is None:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - ts).total_seconds() / 3600


def board(snap: dict) -> list:
    """Rows in the same shape as client.fetch_board, in UNIVERSE order."""
    rows = []
    tickers = snap.get("tickers") or {}
    for group, ticker in UNIVERSE:
        t = tickers.get(ticker)
        if not isinstance(t, dict):
            rows.append(summarize_ticker(group, ticker, None, None, error="스냅샷에 없음"))
            continue
        quote = {"data": {"close": t["close"]}} if t.get("close") is not None else None
        row = summarize_ticker(t.get("group", group), ticker, {"data": t.get("exposure") or []}, None, quote,
                               t.get("levels"), error=str(t.get("error") or ""))
        row["close_date"] = t.get("close_date", "")
        rows.append(row)
    return rows


def main() -> int:
    snap = load()
    if snap is None:
        print(f"no snapshot at {SNAPSHOT_PATH}")
        return 1
    print(f"fetched_at {snap.get('fetched_at')} ({age_hours(snap):.1f} h ago), source: {snap.get('source', '')}")
    for r in board(snap):
        if r["error"]:
            print(f"{r['ticker']:5} error: {r['error']}")
            continue
        chg = "" if r["prev_net_gex"] is None else f"{(r['net_gex'] - r['prev_net_gex']) / 1e6:+.2f}M"
        print(f"{r['ticker']:5} {r['as_of']} close {r['spot']} net {r['net_gex'] / 1e6:+.2f}M (chg {chg}) "
              f"flip {r['flip']} call_wall {r['call_wall']} put_wall {r['put_wall']} magnet {r['magnet']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
