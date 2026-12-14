"""Test-only SYNTHETIC reference rates and a fake FRED transport.

Every value here is made up. Synthetic series used only by tests are named ``SYNTHRF`` so they
cannot be mistaken for a published series; tests that exercise the default series (DTB3) store
made-up values under that code in the throwaway test database only. Nothing in this module may
be used by production code or presented as published data. No test contacts FRED.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

import httpx2 as httpx

from app.reference_rates.fred import FredProvider
from tests.price_helpers import weekdays

SYNTHETIC_SERIES = "SYNTHRF"
# 32 lower-case letters and digits, like a FRED key, but not one.
FAKE_FRED_KEY = "testonlynotarealkey0123456789abc"


def synthetic_rates(start: date, values: Iterable[str | None]) -> list[tuple[date, str | None]]:
    items = list(values)
    return list(zip(weekdays(start, len(items)), items, strict=True))


def rate_csv(rows: Iterable[tuple[date, str | None]], header: str = "date,value") -> str:
    lines = [header]
    lines.extend(f"{day.isoformat()},{'' if value is None else value}" for day, value in rows)
    return "\n".join(lines) + "\n"


def fred_body(rows: Iterable[tuple[date, str | None]]) -> dict[str, Any]:
    return {
        "units": "lin",
        "observations": [
            {
                "realtime_start": "2026-12-14",
                "realtime_end": "2026-12-14",
                "date": day.isoformat(),
                "value": "." if value is None else value,
            }
            for day, value in rows
        ],
    }


class FakeFred:
    """Answers like FRED's series/observations endpoint from in-memory SYNTHETIC data."""

    def __init__(
        self,
        series: dict[str, list[tuple[date, str | None]]] | None = None,
        *,
        responses: list[httpx.Response] | None = None,
    ) -> None:
        self.series = series or {}
        self.responses = list(responses or [])
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responses:
            return self.responses.pop(0)
        if request.url.params.get("api_key") != FAKE_FRED_KEY:
            return httpx.Response(400, json={"error_code": 400, "error_message": "Bad key."})
        code = request.url.params.get("series_id", "")
        if code not in self.series:
            return httpx.Response(
                400, json={"error_code": 400, "error_message": "The series does not exist."}
            )
        start = request.url.params.get("observation_start")
        end = request.url.params.get("observation_end")
        rows = [
            (day, value)
            for day, value in self.series[code]
            if (start is None or day.isoformat() >= start)
            and (end is None or day.isoformat() <= end)
        ]
        return httpx.Response(200, content=json.dumps(fred_body(rows)))


def make_fred(
    fake: Callable[[httpx.Request], httpx.Response], *, max_retries: int = 2
) -> tuple[FredProvider, list[float]]:
    sleeps: list[float] = []
    provider = FredProvider(
        api_key=FAKE_FRED_KEY,
        timeout_seconds=5,
        max_retries=max_retries,
        transport=httpx.MockTransport(fake),
        sleep=sleeps.append,
    )
    return provider, sleeps
