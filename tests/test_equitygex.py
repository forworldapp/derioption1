"""GEX summary from Unusual Whales payloads, without calling the API."""

from equitygex.summary import gamma_flip, summarize_ticker, walls


def test_net_gex_adds_signed_call_and_put():
    exposure = {"data": [{"date": "2026-12-03T00:00:00Z", "call_gamma": "10", "put_gamma": "-4"}]}
    strikes = {"data": [
        {"strike": "50", "call_gex": "1", "put_gex": "-3"},
        {"strike": "60", "call_gex": "6", "put_gex": "-1"},
        {"strike": "70", "call_gex": "2", "put_gex": "-8"},
    ]}
    quote = {"data": {"close": "62.5"}}
    row = summarize_ticker("ETF", "IBIT", exposure, strikes, quote)
    assert row["net_gex"] == 6
    assert row["as_of"] == "2026-12-03"
    assert row["spot"] == 62.5
    assert row["call_wall"] == 60
    assert row["put_wall"] == 70
    assert walls(row["strikes"]) == (60, 70)
    # Cumulative: -2, then +3. The sign change sits between 50 and 60.
    assert 50 < gamma_flip(row["strikes"]) < 60


def test_no_sign_change_has_no_flip():
    strikes = [{"strike": 10, "net_gex": 1}, {"strike": 12, "net_gex": 2}]
    assert gamma_flip(strikes) is None
