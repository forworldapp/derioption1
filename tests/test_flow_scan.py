"""Volume/OI screen, trade-side mix, and next-session open-interest check."""

from datetime import datetime, timedelta

from core.flow_scan import (
    ContractQuote,
    breakeven_index,
    burst_share,
    confirm_open_interest,
    inverse_premium_usd,
    otm_fraction,
    scan_chain,
    summarize_trades,
)
from core.history_db import HistoryDB


def _quote(**kwargs):
    base = dict(
        instrument="BTC-25DEC26-45000-P",
        underlying="BTC",
        expiry="25DEC26",
        strike=45000,
        option_type="P",
        volume=137276,
        open_interest=133000,
        mark_price=0.01,
        index_price=56000,
        dte=30,
    )
    base.update(kwargs)
    return ContractQuote(**base)


def test_inverse_premium_and_put_breakeven():
    assert inverse_premium_usd(0.01, 10, 50_000) == 5_000
    assert round(breakeven_index(45000, 0.01, "P")) == round(45000 / 1.01)
    assert round(breakeven_index(45000, 0.01, "C")) == round(45000 / 0.99)


def test_otm_put_is_positive_below_spot():
    assert round(otm_fraction(56000, 45000, "P"), 2) == 0.20
    assert otm_fraction(56000, 70000, "P") < 0


def test_large_print_clears_the_screen():
    rows = scan_chain(
        [_quote()],
        prior_oi={"BTC-25DEC26-45000-P": 645},
        trade_stats={
            "BTC-25DEC26-45000-P": {
                "premium_usd": 5_700_000,
                "buy_ratio": 0.83,
                "sell_ratio": 0.17,
                "combo_ratio": 0.01,
                "multi_leg_ratio": 0.01,
                "block_ratio": 0.0,
                "burst_ratio": 0.52,
                "liquidation_ratio": 0.0,
                "trade_count": 40,
            }
        },
        spot=56000,
    )
    row = rows[0]
    assert row["vol_oi"] > 200
    assert row["premium_share"] == 1
    assert row["label"] == "1차 통과"
    assert row["side"] == "buy"
    assert row["score"] > 70


def test_short_dated_contract_is_excluded():
    rows = scan_chain([_quote(dte=0)], prior_oi={"BTC-25DEC26-45000-P": 645}, spot=56000)
    assert rows[0]["label"].startswith("제외")
    assert "7일" in rows[0]["label"]


def test_similar_size_on_two_expiries_is_a_roll():
    rows = scan_chain(
        [
            _quote(volume=100, open_interest=10),
            _quote(instrument="BTC-30JAN27-45000-P", expiry="30JAN27", volume=90, open_interest=10, dte=60),
        ],
        prior_oi={"BTC-25DEC26-45000-P": 10, "BTC-30JAN27-45000-P": 10},
        spot=56000,
    )
    assert all(row["roll"] for row in rows)
    assert all(row["label"].startswith("제외") for row in rows)


def test_burst_is_three_same_side_prints_inside_two_seconds():
    items = [
        {"ts": 0, "side": "buy", "premium": 10},
        {"ts": 500, "side": "buy", "premium": 10},
        {"ts": 1000, "side": "buy", "premium": 10},
        {"ts": 9000, "side": "sell", "premium": 30},
    ]
    assert burst_share(items) == 0.5


def test_combo_trade_is_counted_separately():
    stats = summarize_trades([
        {"timestamp": 1, "direction": "buy", "price": 0.01, "amount": 1, "index_price": 100, "combo_id": "c1"},
        {"timestamp": 2, "direction": "sell", "price": 0.01, "amount": 1, "index_price": 100},
    ])
    assert stats["combo_ratio"] == 0.5
    assert stats["buy_ratio"] == 0.5


def test_open_interest_must_grow_after_the_print():
    start = datetime(2026, 12, 1, 12, 0, 0)
    later = start + timedelta(hours=18)
    assert confirm_open_interest(start, 645, 1000, 1300, later)[0] == "confirmed"
    assert confirm_open_interest(start, 645, 1000, 640, later)[0] == "dropped"
    assert confirm_open_interest(start, 645, 1000, 2000, start + timedelta(hours=2))[0] == "pending"


def test_ledger_keeps_the_original_open_interest(tmp_path):
    db = HistoryDB(str(tmp_path / "flow.db"))
    now = datetime(2026, 12, 3, 8, 0, 0)
    row = {
        "instrument": "BTC-25DEC26-45000-P",
        "underlying": "BTC",
        "expiry": "25DEC26",
        "strike": 45000,
        "option_type": "P",
        "first_seen_at": now - timedelta(hours=20),
        "oi_baseline": 645,
        "volume": 1000,
        "premium_usd": 2_000_000,
        "side": "buy",
        "score": 80,
        "ledger_status": "pending",
        "open_interest": 700,
        "index_price": 56000,
        "breakeven": 44500,
        "ledger_note": "대기",
    }
    saved = db.upsert_flow(row, now)
    assert saved["oi_at_scan"] == 645
    assert saved["status"] == "pending"
    row["open_interest"] = 1300
    row["ledger_status"] = "confirmed"
    row["ledger_note"] = "미결제 증가"
    saved = db.upsert_flow(row, now + timedelta(hours=1))
    assert saved["oi_at_scan"] == 645
    assert saved["status"] == "confirmed"
    assert saved["oi_latest"] == 1300
