"""Peg math and collateral labels without network access."""

from stablepeg.analyze import broken, build_rows, deviation, peg_target_usd


def test_usd_peg_and_fx_peg_use_different_targets():
    assert peg_target_usd("peggedUSD", {}) == 1
    assert peg_target_usd("peggedVAR", {"EUR": 0.9}) is None
    assert abs(peg_target_usd("peggedEUR", {"EUR": 0.9}) - (1 / 0.9)) < 1e-9
    assert peg_target_usd("peggedJPY", {}) is None


def test_discount_is_negative_deviation():
    assert abs(deviation(0.97, 1.0) - (-0.03)) < 1e-12
    assert deviation(0, 1) is None


def test_rows_rank_broken_pegs_and_skip_floating_and_dust():
    fx = {"EUR": 0.9, "JPY": 150}
    coins = [
        {"symbol": "USDT", "name": "Tether", "pegType": "peggedUSD", "pegMechanism": "fiat-backed",
         "price": 0.998, "circulating": {"peggedUSD": 10_000_000}},
        {"symbol": "BROKEN", "name": "Broken", "pegType": "peggedUSD", "pegMechanism": "crypto-backed",
         "price": 0.80, "circulating": {"peggedUSD": 5_000_000}},
        {"symbol": "EURC", "name": "Euro", "pegType": "peggedEUR", "pegMechanism": "fiat-backed",
         "price": 1 / 0.9, "circulating": {"peggedEUR": 2_000_000}},
        {"symbol": "RAI", "name": "Rai", "pegType": "peggedVAR", "pegMechanism": "crypto-backed",
         "price": 2.7, "circulating": {"peggedUSD": 5_000_000}},
        {"symbol": "DUST", "name": "Dust", "pegType": "peggedUSD", "pegMechanism": "algorithmic",
         "price": 0.1, "circulating": {"peggedUSD": 10}},
        {"symbol": "LUSD", "name": "Liquity", "pegType": "peggedUSD", "pegMechanism": "crypto-backed",
         "price": 1.0, "circulating": {"peggedUSD": 20_000_000}},
        {"symbol": "TINYCDP", "name": "Tiny", "pegType": "peggedUSD", "pegMechanism": "crytpo-backed",
         "price": 0.5, "circulating": {"peggedUSD": 8_000_000}},
    ]
    rows = build_rows(coins, fx, {"liquity-v1": 30_000_000}, min_circulating_usd=1_000_000)
    symbols = [row["symbol"] for row in rows]
    assert symbols[0] == "TINYCDP"
    assert symbols[1] == "BROKEN"
    assert "RAI" not in symbols
    assert "DUST" not in symbols
    assert "EURC" in symbols
    euro = next(row for row in rows if row["symbol"] == "EURC")
    assert abs(euro["deviation"]) < 1e-9
    lusd = next(row for row in rows if row["symbol"] == "LUSD")
    assert lusd["collateral_status"] == "sufficient"
    assert lusd["collateral_ratio"] == 1.5
    tiny = next(row for row in rows if row["symbol"] == "TINYCDP")
    assert tiny["mechanism"] == "crypto-backed"
    assert tiny["collateral_status"] == "unknown"
    usdt = next(row for row in rows if row["symbol"] == "USDT")
    assert usdt["collateral_status"] == "unknown"
    assert [row["symbol"] for row in broken(rows, 0.01)] == ["TINYCDP", "BROKEN"]
