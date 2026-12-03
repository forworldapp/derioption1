"""Call wall, put wall, and gamma flip from one expiry."""

from core.base_connector import OptionTicker
from core.greeks_engine import summarize_gex


def _opt(strike, kind, oi, gamma=0.00002):
    return OptionTicker(
        symbol=f"BTC-1-{strike}-{kind}",
        underlying="BTC",
        strike=strike,
        option_type=kind,
        gamma=gamma,
        delta=0.4 if kind == "C" else -0.4,
        open_interest=oi,
    )


def test_walls_are_the_largest_open_interest():
    detail = summarize_gex(
        [
            _opt(80000, "P", 20),
            _opt(90000, "P", 100),
            _opt(110000, "C", 40),
            _opt(120000, "C", 180),
        ],
        spot=100000,
        index_price=100000,
    )
    assert detail["put_wall"] == 90000
    assert detail["put_wall_2"] == 80000
    assert detail["put_wall_oi"] == 100
    assert detail["call_wall"] == 120000
    assert detail["call_wall_2"] == 110000
    assert detail["call_wall_oi"] == 180
    assert detail["put_wall_gap_pct"] < 0
    assert detail["call_wall_gap_pct"] > 0


def test_flip_side_follows_spot():
    puts = [_opt(90000, "P", 50)]
    calls = [_opt(110000, "C", 150)]
    below = summarize_gex(puts + calls, spot=85000, index_price=85000)
    above = summarize_gex(puts + calls, spot=115000, index_price=115000)
    assert below["flip"] > 0
    assert below["flip_side"] == "아래"
    assert above["flip_side"] == "위"


def test_same_sign_chain_has_no_flip():
    detail = summarize_gex([_opt(90000, "P", 50), _opt(95000, "P", 20)], spot=100000, index_price=100000)
    assert detail["flip"] == 0
    assert detail["flip_side"] == ""
    assert detail["positive_gex"] > 0
    assert detail["negative_gex"] == 0
