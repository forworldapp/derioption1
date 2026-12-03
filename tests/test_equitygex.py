"""GEX summary from Unusual Whales payloads, without calling the API.

The payloads below are trimmed copies of live responses from 2026-12-03 (values unchanged).
"""

import pytest

from equitygex import client
from equitygex.summary import UNIVERSE, gamma_flip, gex_levels, summarize_ticker, walls

IBIT_DAILY = {"ticker": "IBIT", "data": [
    {"date": "2026-12-02", "call_charm": "-487997946.7101", "call_delta": "71503750.3746",
     "call_gamma": "8771956.9145", "put_gamma": "-14211508.0686"},
    {"date": "2026-12-03", "call_charm": "-492725561.6326", "call_delta": "56421355.7768",
     "call_gamma": "6093018.0964", "put_gamma": "-15704689.9952"},
]}
IBIT_STRIKES = {"ticker": "IBIT", "data": [
    {"date": "2026-12-03", "strike": "29", "call_gex": 14425.7659, "put_gex": -303990.3569},
    {"date": "2026-12-03", "strike": "29.5", "call_gex": 677.7058, "put_gex": -118691.4444},
    {"date": "2026-12-03", "strike": "30", "call_gex": 142064.425, "put_gex": -2006230.268},
    {"date": "2026-12-03", "strike": "40", "call_gex": 470556.9416, "put_gex": -494076.6598},
    {"date": "2026-12-03", "strike": "50", "call_gex": 279101.629, "put_gex": -21188.474},
]}
IBIT_LEVELS = {"ticker": "IBIT", "call_wall": "50", "date": "2026-12-03", "gamma_flip": "33.49",
               "gamma_magnet": "30", "nearby_flips": ["33.49", "33.52", "34.48", "34.51", "35.49"],
               "put_wall": "5", "source": "oi", "time": "2026-12-03T18:38:35.000000Z"}
MSTR_LEVELS = {"ticker": "MSTR", "call_wall": "200", "date": "2026-12-03", "gamma_flip": "80.99",
               "gamma_magnet": "70", "nearby_flips": ["80.99", "81.26"], "put_wall": None, "source": "oi",
               "time": "2026-12-03T18:39:29.000000Z"}


def test_universe_has_the_requested_tickers():
    assert [t for _, t in UNIVERSE] == ["COIN", "MSTR", "BMNR", "HOOD", "IBIT", "ETHA", "BSOL"]


def test_live_shaped_ibit_row():
    row = summarize_ticker("ETF", "IBIT", IBIT_DAILY, IBIT_STRIKES, {"data": {"close": "29.395"}}, IBIT_LEVELS)
    assert row["as_of"] == "2026-12-03"
    assert row["net_gex"] == pytest.approx(6093018.0964 - 15704689.9952)
    assert row["prev_net_gex"] == pytest.approx(8771956.9145 - 14211508.0686)
    assert (row["call_wall"], row["put_wall"], row["flip"], row["magnet"]) == (50, 5, 33.49, 30)
    assert row["levels_from"] == "UW" and row["nearby_flips"][:2] == [33.49, 33.52]
    assert row["spot"] == 29.395 and row["regime"] == "음"
    assert row["net_usd"] == pytest.approx(row["net_gex"] * 0.01 * 29.395 ** 2)
    assert row["hedge_shares"] == pytest.approx(row["net_gex"] * 0.01 * 29.395)
    assert row["put_wall_dist"] == pytest.approx(5 / 29.395 - 1)  # far below: shown as weak
    assert [s["strike"] for s in row["strikes"]] == [29, 29.5, 30, 40, 50]


def test_put_wall_can_be_missing():
    lv = gex_levels(MSTR_LEVELS)
    assert lv["put_wall"] is None and lv["call_wall"] == 200


def test_levels_fall_back_to_the_strike_profile():
    row = summarize_ticker("ETF", "IBIT", IBIT_DAILY, IBIT_STRIKES, None, None)
    assert row["levels_from"] == "계산"
    assert (row["call_wall"], row["put_wall"]) == walls(row["strikes"]) == (40, 30)
    assert row["spot"] is None and row["net_usd"] is None and row["regime"] == "음"


def test_flip_fallback_interpolates_the_cumulative_sign_change():
    strikes = [{"strike": 50, "net_gex": -2}, {"strike": 60, "net_gex": 5}]
    assert 50 < gamma_flip(strikes) < 60
    assert gamma_flip([{"strike": 10, "net_gex": 1}, {"strike": 12, "net_gex": 2}]) is None


def test_fetch_board_keeps_other_rows_when_one_ticker_fails(monkeypatch):
    calls = []

    def fake_get(path, key):
        calls.append(path)
        ticker = path.split("/")[3]
        if ticker == "BSOL":
            raise RuntimeError("HTTP 404: not found")
        if path.endswith("/stock-state") or "gex-levels" in path and ticker == "HOOD":
            raise RuntimeError("HTTP 500: busy")  # optional calls may fail
        if "gex-levels" in path:
            return IBIT_LEVELS
        return IBIT_STRIKES if path.endswith("/strike") else IBIT_DAILY

    monkeypatch.setattr(client, "_get", fake_get)
    rows = client.fetch_board("k")
    by = {r["ticker"]: r for r in rows}
    assert len(rows) == 7 and by["BSOL"]["error"].startswith("HTTP 404")
    assert by["IBIT"]["levels_from"] == "UW" and by["HOOD"]["levels_from"] == "계산"
    assert by["COIN"]["spot"] is None and not by["COIN"]["error"]
    assert any("greek-exposure?timeframe=1M" in c for c in calls)
    assert any("gex-levels?source=oi" in c for c in calls)


def test_summary_frame_formats_without_crashing():
    from equitygex.panel import summary_frame
    good = summarize_ticker("ETF", "IBIT", IBIT_DAILY, IBIT_STRIKES, {"data": {"close": "29.395"}}, IBIT_LEVELS)
    bad = summarize_ticker("ETF", "BSOL", None, None, error="HTTP 404")
    frame = summary_frame([good, bad])
    assert frame.loc[0, "순 GEX ($/1%)"] == "-$83.05M" and frame.loc[0, "감마 상태"] == "음 감마 · 확대"
    assert frame.loc[0, "전일 대비"] == "-$36.05M"
    assert frame.loc[0, "풋월"].endswith("(멂)") and "(+14%)" in frame.loc[0, "감마 플립"]
    assert frame.loc[1, "순 GEX ($/1%)"] == "—" and frame.loc[1, "오류"] == "HTTP 404"


def test_units_are_shares_per_dollar():
    from equitygex.summary import dollar_1pct, shares_1pct
    # COIN 2026-12-04: UW call_gex 118,023.46 = chain sum of OI x gamma x 100 (shares per $1), price 95.875
    assert dollar_1pct(118023.4583, 95.875) == pytest.approx(118023.4583 * 0.01 * 95.875 ** 2)
    assert shares_1pct(118023.4583, 95.875) == pytest.approx(113154.99, abs=0.01)
    assert dollar_1pct(1.0, None) is None


def test_regime_is_the_sign_of_net_gamma_not_the_flip():
    # BMNR 2026-12-03: net gamma positive while the price (13.215) sat just below the flip (13.40)
    daily = {"data": [{"date": "2026-12-03", "call_gamma": "3321986.2209", "put_gamma": "-2333236.4699"}]}
    levels = {"call_wall": "20", "gamma_flip": "13.4", "gamma_magnet": "20", "put_wall": None}
    row = summarize_ticker("주식", "BMNR", daily, None, {"data": {"close": 13.215}}, levels)
    assert row["regime"] == "양" and row["flip_dist"] > 0


def test_nearest_expiry_share():
    from equitygex.summary import expiry_rows, nearest_expiry
    # COIN greek-exposure/expiry 2026-12-03, first rows
    rows = expiry_rows({"data": [
        {"expiry": "2026-12-04", "dte": 1, "call_gex": 118023.4583, "put_gex": -127328.1178},
        {"expiry": "2026-12-11", "dte": 8, "call_gex": 12131.8896, "put_gex": -16018.3142},
    ]})
    near = nearest_expiry(rows)
    assert near["expiry"] == "2026-12-04" and near["share"] == pytest.approx(245351.576 / 273501.78, rel=1e-6)
    snap_near = nearest_expiry(rows[:1], total_abs=698600.0)  # snapshot: share against the daily total
    assert snap_near["share"] == pytest.approx(245351.576 / 698600.0, rel=1e-6)


def _snap(tmp_path, fetched="2026-12-03T18:40:00Z"):
    import json
    p = tmp_path / "equitygex_snapshot.json"
    p.write_text(json.dumps({"fetched_at": fetched, "source": "test", "tickers": {
        "IBIT": {"group": "ETF", "exposure": IBIT_DAILY["data"], "levels": IBIT_LEVELS, "close": 29.395,
                 "close_date": "2026-12-03"},
        "MSTR": {"group": "주식", "exposure": IBIT_DAILY["data"], "levels": MSTR_LEVELS}}}), encoding="utf-8")
    return p


def test_snapshot_board_has_every_ticker_in_order(tmp_path):
    from datetime import datetime, timezone
    from equitygex import snapshot
    snap = snapshot.load(_snap(tmp_path))
    rows = snapshot.board(snap)
    assert [r["ticker"] for r in rows] == [t for _, t in UNIVERSE]
    by = {r["ticker"]: r for r in rows}
    assert by["IBIT"]["net_gex"] == pytest.approx(6093018.0964 - 15704689.9952) and by["IBIT"]["spot"] == 29.395
    assert by["IBIT"]["levels_from"] == "UW" and by["IBIT"]["strikes"] == []
    assert by["MSTR"]["spot"] is None and by["MSTR"]["put_wall"] is None
    assert by["COIN"]["error"] == "스냅샷에 없음"
    assert snapshot.age_hours(snap, datetime(2026, 12, 4, 18, 40, tzinfo=timezone.utc)) == pytest.approx(24)


def test_snapshot_missing_or_broken_is_none(tmp_path):
    from equitygex import snapshot
    assert snapshot.load(tmp_path / "none.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert snapshot.load(bad) is None


def test_tab_uses_the_snapshot_only_without_a_key(tmp_path):
    from streamlit.testing.v1 import AppTest
    path = _snap(tmp_path, "2026-11-01T00:00:00Z")  # stale: shows a warning
    script = f'''
import sys; sys.path.insert(0, ".")
from pathlib import Path
import equitygex.panel as panel
from equitygex import snapshot
panel.load_api_key = lambda: ""
snapshot.SNAPSHOT_PATH = Path(r"{path}")
_load = snapshot.load
snapshot.load = lambda path=None: _load(snapshot.SNAPSHOT_PATH)
panel.render_equity_gex()
'''
    at = AppTest.from_string(script, default_timeout=60).run()
    assert not at.exception
    assert any("스냅샷 모드" in w.value for w in at.warning)
    frame = at.dataframe[0].value
    assert list(frame["티커"]) == [t for _, t in UNIVERSE]
    assert frame.set_index("티커").loc["IBIT", "순 GEX ($/1%)"] == "-$83.05M"


def test_next_expiry_skips_one_expiring_today():
    from equitygex.summary import expiry_rows, nearest_expiry
    # IBIT 2026-12-03 had a 0DTE row
    rows = expiry_rows({"data": [
        {"expiry": "2026-12-03", "dte": 0, "call_gex": 4994.567, "put_gex": -101966.6345},
        {"expiry": "2026-12-04", "dte": 1, "call_gex": 113963.3916, "put_gex": -934067.0088},
    ]})
    assert nearest_expiry(rows)["expiry"] == "2026-12-04"
    assert nearest_expiry(rows[:1])["expiry"] == "2026-12-03"  # only today's left


def test_after_expiry_flags_a_regime_change():
    from equitygex.panel import _after
    # HOOD 2026-12-03: net +159,836 sh/$, the 12-04 expiry alone +203,452 -> negative once it expires
    daily = {"data": [{"date": "2026-12-03", "call_gamma": "1164116.7234", "put_gamma": "-1004280.6233"}]}
    near = {"expiry": "2026-12-04", "dte": 1, "call_gex": 418532.0033, "put_gex": -215079.9053}
    row = summarize_ticker("주식", "HOOD", daily, None, {"data": {"close": 72.82}}, None, near_expiry=near)
    assert row["regime"] == "양" and row["near_expiry"]["after_regime"] == "음"
    assert _after(row).endswith("⚠ 바뀜")
