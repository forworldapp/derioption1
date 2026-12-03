"""Expiry parsing and Black-76 greeks from Deribit mark IV.

Deribit currency options (BTC, ETH) quote mark IV in percent and settle
in the coin. Public book summaries include mark_iv and underlying_price
(the expiry forward) and do not require an API key.
"""

from datetime import datetime, timezone
from math import log, sqrt
from typing import Iterable, List, Optional

from scipy.stats import norm

from .base_connector import OptionTicker


def public_api_url(environment: str = "production") -> str:
    """Public JSON-RPC URL. Market data does not use client credentials."""
    if (environment or "").strip().lower() == "test":
        return "https://test.deribit.com/api/v2"
    return "https://www.deribit.com/api/v2"


def parse_expiry(code: str) -> Optional[datetime]:
    """Deribit expiry code (27JUN25) at 08:00 UTC."""
    try:
        parsed = datetime.strptime(code.strip().upper(), "%d%b%y")
    except (AttributeError, ValueError):
        return None
    return parsed.replace(hour=8, tzinfo=timezone.utc)


def sort_expiries(codes: Iterable[str]) -> List[str]:
    """Calendar order. Unparsed codes stay at the end, in input order."""

    def key(code: str):
        expiry = parse_expiry(code)
        return (expiry is None, expiry or datetime.max.replace(tzinfo=timezone.utc), code)

    return sorted(codes, key=key)


def year_fraction(code: str, now: Optional[datetime] = None) -> float:
    expiry = parse_expiry(code)
    if expiry is None:
        return 0.0
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max((expiry - now).total_seconds(), 0.0) / (365.25 * 24 * 3600)


def dte_days(code: str, now: Optional[datetime] = None) -> int:
    return int(year_fraction(code, now) * 365.25)


def as_decimal_iv(mark_iv: float) -> float:
    """Deribit mark_iv is percent (54.0). Values already in decimal stay."""
    if mark_iv is None or mark_iv <= 0:
        return 0.0
    return mark_iv / 100.0 if mark_iv > 1 else mark_iv


def black76_delta(
    forward: float,
    strike: float,
    time_years: float,
    sigma: float,
    option_type: str,
) -> float:
    """Black-76 spot-style delta N(d1). Puts are N(d1) - 1."""
    d1 = _d1(forward, strike, time_years, sigma)
    if d1 is None:
        return 0.0
    if option_type.upper() == "C":
        return float(norm.cdf(d1))
    return float(norm.cdf(d1) - 1)


def black76_gamma(
    forward: float,
    strike: float,
    time_years: float,
    sigma: float,
) -> float:
    """dN(d1)/dF. This is a local estimate, not Deribit's published greek."""
    d1 = _d1(forward, strike, time_years, sigma)
    if d1 is None:
        return 0.0
    return float(norm.pdf(d1) / (forward * sigma * sqrt(time_years)))


def _d1(forward: float, strike: float, time_years: float, sigma: float) -> Optional[float]:
    if forward <= 0 or strike <= 0 or time_years <= 0 or sigma <= 0:
        return None
    sqrt_t = sqrt(time_years)
    return (log(forward / strike) + 0.5 * sigma * sigma * time_years) / (sigma * sqrt_t)


def attach_black76_greeks(ticker: OptionTicker, now: Optional[datetime] = None) -> None:
    """Fill delta and gamma from mark IV and the expiry forward."""
    sigma = as_decimal_iv(ticker.iv)
    time_years = year_fraction(ticker.expiry, now) if ticker.expiry else 0.0
    ticker.delta = black76_delta(ticker.forward, ticker.strike, time_years, sigma, ticker.option_type)
    ticker.gamma = black76_gamma(ticker.forward, ticker.strike, time_years, sigma)
