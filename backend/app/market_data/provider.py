"""The provider protocol and the price frame every provider returns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,15}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
SECURITY_TYPES = ("stock", "etf", "fund", "other")


def normalize_symbol(value: str) -> str:
    """Upper-case and check a ticker symbol. Raises ValueError for anything else."""
    symbol = value.strip().upper()
    if not SYMBOL_RE.match(symbol):
        raise ValueError(
            "A symbol is 1 to 16 characters: letters, digits, '.' or '-', starting with a "
            "letter or digit."
        )
    return symbol


@dataclass(frozen=True)
class PriceBar:
    """One trading day. Prices are unadjusted, as traded; ``adj_close`` is the source's own
    split- and dividend-adjusted close when it provides one."""

    price_date: date
    close: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    adj_close: Decimal | None = None
    volume: int | None = None
    # Corporate actions effective on this date, when the source reports them.
    dividend: Decimal | None = None
    split_ratio: Decimal | None = None


@dataclass(frozen=True)
class PriceFrame:
    symbol: str
    currency: str
    bars: list[PriceBar]
    name: str | None = None
    exchange: str | None = None
    security_type: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


class MarketDataProvider(Protocol):
    """Daily prices for one symbol. Implementations raise a ``MarketDataError`` subclass on any
    failure (authorization, rate limit, unknown symbol, bad response); they never return an
    empty frame to mean "something went wrong". An empty ``bars`` list means the provider
    answered and had no trading days in the range."""

    source_code: str

    def daily_prices(self, symbol: str, start: date | None, end: date | None) -> PriceFrame: ...
