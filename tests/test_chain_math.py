"""Expiry order, inverse max pain, skew sign, and Black-76 gamma."""

from datetime import datetime, timedelta, timezone

from core.base_connector import OptionTicker
from core.chain_math import (
    attach_black76_greeks,
    black76_gamma,
    dte_days,
    public_api_url,
    sort_expiries,
)
from core.max_pain import MaxPainCalculator
from core.skew_analyzer import MarketSentiment, SkewAnalyzer, SkewData
from signals.signal_generator import SignalGenerator, SignalSource, SignalType


def test_public_url_does_not_depend_on_credentials():
    assert public_api_url("production") == "https://www.deribit.com/api/v2"
    assert public_api_url("test") == "https://test.deribit.com/api/v2"
    assert public_api_url("") == "https://www.deribit.com/api/v2"


def test_expiries_sort_by_calendar_not_name():
    ordered = sort_expiries(["27MAR26", "26DEC25", "20NOV26"])
    assert ordered == ["26DEC25", "27MAR26", "20NOV26"]


def test_inverse_max_pain_uses_coin_payoff():
    options = [
        OptionTicker(symbol="BTC-1-100-C", underlying="BTC", strike=100, option_type="C", open_interest=10),
        OptionTicker(symbol="BTC-1-200-P", underlying="BTC", strike=200, option_type="P", open_interest=8),
    ]
    calc = MaxPainCalculator(options)
    assert calc.calculate(inverse=False).max_pain == 100
    assert calc.calculate(inverse=True).max_pain == 200


def test_positive_skew_zscore_is_fear():
    analyzer = SkewAnalyzer()
    assert analyzer._determine_sentiment(3) == MarketSentiment.EXTREME_FEAR
    assert analyzer._determine_sentiment(-3) == MarketSentiment.EXTREME_GREED
    data = SkewData(underlying="BTC", zscore=2.5)
    signal = analyzer.generate_signal(data)
    assert signal is not None
    assert signal.signal_type.value == "long"


def test_fear_signal_triggers_on_positive_skew_z():
    signals = SignalGenerator().evaluate_all({"underlying": "BTC", "skew_zscore": 2.4, "pcr": 1.0})
    sources = {signal.source: signal.signal_type for signal in signals}
    assert sources[SignalSource.SKEW_EXTREME_FEAR] == SignalType.LONG
    assert SignalSource.SKEW_EXTREME_GREED not in sources


def test_black76_gamma_is_positive_before_expiry():
    expiry = datetime.now(timezone.utc) + timedelta(days=30)
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    code = f"{expiry.day:02d}{months[expiry.month - 1]}{expiry.year % 100:02d}"
    ticker = OptionTicker(
        symbol=f"BTC-{code}-100000-C",
        underlying="BTC",
        strike=100000,
        option_type="C",
        iv=55,
        expiry=code,
        forward=100000,
    )
    attach_black76_greeks(ticker)
    assert ticker.gamma > 0
    assert 0.3 < ticker.delta < 0.7
    assert dte_days(code) >= 29
    assert black76_gamma(100000, 100000, 0, 0.55) == 0
