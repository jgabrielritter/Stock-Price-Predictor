"""Deterministic synthetic prices for the invented DEMO-* securities.

A one-factor model: each day a common market return is drawn, and each security's return is
``beta × market + its own noise``, so the demo shows meaningful beta, correlation and
concentration. The same end date always gives the same prices.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.market_data.provider import PriceBar, PriceFrame

SOURCE_CODE = "demo_synthetic"
SEED = 20261216
TRADING_DAYS = 756  # three years of weekdays
CENT = Decimal("0.0001")


@dataclass(frozen=True)
class DemoSecurity:
    symbol: str
    name: str
    security_type: str
    start_price: float
    beta: float
    annual_drift: float
    annual_idio_vol: float


MARKET_VOL = 0.15
SECURITIES: tuple[DemoSecurity, ...] = (
    DemoSecurity("DEMO-INDEX", "Demo Broad Market Fund (SYNTHETIC)", "etf", 400, 1.0, 0.07, 0.01),
    DemoSecurity("DEMO-GROWTH", "Demo Growth Co. (SYNTHETIC)", "stock", 120, 1.3, 0.10, 0.25),
    DemoSecurity("DEMO-VALUE", "Demo Value Co. (SYNTHETIC)", "stock", 60, 0.8, 0.06, 0.18),
    DemoSecurity("DEMO-BOND", "Demo Bond Fund (SYNTHETIC)", "etf", 100, 0.1, 0.03, 0.04),
)
BENCHMARK = "DEMO-INDEX"


def weekdays_ending(end: date, count: int) -> list[date]:
    days: list[date] = []
    day = end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


def default_end(today: date) -> date:
    """The last weekday before today, so every generated day is in the past."""
    day = today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def generate(end: date, days: int = TRADING_DAYS) -> dict[str, list[tuple[date, Decimal]]]:
    """Closes for every demo security, keyed by symbol."""
    dates = weekdays_ending(end, days)
    rng = random.Random(SEED)  # noqa: S311 - reproducible demo data, not security
    daily = 1 / 252
    levels = {s.symbol: float(s.start_price) for s in SECURITIES}
    series: dict[str, list[tuple[date, Decimal]]] = {s.symbol: [] for s in SECURITIES}
    for index, day in enumerate(dates):
        market = rng.gauss(0.0, MARKET_VOL * math.sqrt(daily))
        for security in SECURITIES:
            noise = rng.gauss(0.0, security.annual_idio_vol * math.sqrt(daily))
            if index > 0:
                step = security.annual_drift * daily + security.beta * market + noise
                levels[security.symbol] *= math.exp(step)
            close = Decimal(str(levels[security.symbol])).quantize(CENT)
            series[security.symbol].append((day, close))
    return series


class DemoPriceProvider:
    """A MarketDataProvider over the generated series, so the demo prices go through the same
    run-tracked, validated price pipeline as any other source."""

    source_code = SOURCE_CODE
    requests_made = 0

    def __init__(self, end: date) -> None:
        self._series = generate(end)
        self._securities = {s.symbol: s for s in SECURITIES}

    def daily_prices(self, symbol: str, start: date | None, end: date | None) -> PriceFrame:
        security = self._securities[symbol]
        bars = [
            PriceBar(price_date=day, close=close, adj_close=close)
            for day, close in self._series[symbol]
            if (start is None or day >= start) and (end is None or day <= end)
        ]
        return PriceFrame(
            symbol=symbol,
            currency="USD",
            bars=bars,
            name=security.name,
            security_type=security.security_type,
            metadata={"generator": "app.demo.synthetic", "seed": str(SEED)},
        )

    def close_on(self, symbol: str, day: date) -> Decimal:
        for when, close in self._series[symbol]:
            if when == day:
                return close
        raise KeyError(f"{symbol} has no generated close on {day}")

    def dates(self) -> list[date]:
        return [day for day, _ in self._series[BENCHMARK]]
