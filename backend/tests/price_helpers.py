"""Test-only SYNTHETIC price data and a fake Tiingo transport.

Every symbol here starts with ``SYNTH`` so it cannot be mistaken for a real listing, and every
price is made up. Nothing in this module may be used by production code or presented as market
data. No test contacts Tiingo.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx2 as httpx

from app.market_data.tiingo import TiingoProvider

SYNTHETIC_STOCK = "SYNTH-A"
SYNTHETIC_BENCHMARK = "SYNTH-IDX"
FAKE_TIINGO_KEY = "test-only-not-a-real-key-0123456789"

CSV_HEADER = "date,open,high,low,close,adj_close,volume,dividend,split_ratio"


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def synthetic_closes(start: date, closes: Iterable[str | Decimal]) -> list[tuple[date, Decimal]]:
    values = [Decimal(str(c)) for c in closes]
    return list(zip(weekdays(start, len(values)), values, strict=True))


def price_csv(rows: Iterable[tuple[date, Decimal]], *, adj_factor: Decimal | None = None) -> str:
    """A well-formed CSV with open/high/low around each close (all synthetic)."""
    lines = [CSV_HEADER]
    for day, close in rows:
        high = close + Decimal("1.00")
        low = close - Decimal("1.00")
        adj = (close * adj_factor).quantize(Decimal("0.0001")) if adj_factor else close
        lines.append(f"{day.isoformat()},{close},{high},{low},{close},{adj},1000,,")
    return "\n".join(lines) + "\n"


def tiingo_rows(rows: Iterable[tuple[date, Decimal]]) -> list[dict[str, Any]]:
    return [
        {
            "date": f"{day.isoformat()}T00:00:00.000Z",
            "open": float(close),
            "high": float(close + 1),
            "low": float(close - 1),
            "close": float(close),
            "volume": 1000,
            "adjClose": float(close),
            "divCash": 0.0,
            "splitFactor": 1.0,
        }
        for day, close in rows
    ]


Handler = Callable[[httpx.Request], httpx.Response]


class FakeTiingo:
    """Answers like Tiingo's EOD endpoints from in-memory SYNTHETIC data and records requests."""

    def __init__(
        self,
        prices: dict[str, list[dict[str, Any]]] | None = None,
        *,
        exchange: str = "NYSE ARCA",
        responses: list[httpx.Response] | None = None,
    ) -> None:
        self.prices = prices or {}
        self.exchange = exchange
        self.responses = list(responses or [])
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responses:
            return self.responses.pop(0)
        parts = request.url.path.strip("/").split("/")
        ticker = parts[2].upper() if len(parts) > 2 else ""
        if ticker not in self.prices:
            return httpx.Response(404, json={"detail": "Not found."})
        if len(parts) == 3:
            return httpx.Response(
                200,
                content=json.dumps(
                    {
                        "ticker": ticker,
                        "name": f"Synthetic {ticker} (test data)",
                        "exchangeCode": self.exchange,
                    }
                ),
            )
        rows = self.prices[ticker]
        start = request.url.params.get("startDate")
        end = request.url.params.get("endDate")
        selected = [
            row
            for row in rows
            if (start is None or row["date"][:10] >= start)
            and (end is None or row["date"][:10] <= end)
        ]
        return httpx.Response(200, content=json.dumps(selected))


def make_tiingo(fake: Handler, *, max_retries: int = 2) -> tuple[TiingoProvider, list[float]]:
    sleeps: list[float] = []
    provider = TiingoProvider(
        api_key=FAKE_TIINGO_KEY,
        timeout_seconds=5,
        max_retries=max_retries,
        transport=httpx.MockTransport(fake),
        sleep=sleeps.append,
    )
    return provider, sleeps
