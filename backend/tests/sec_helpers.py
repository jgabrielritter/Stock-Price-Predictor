"""Offline SEC test helpers: an in-memory HTTP transport that serves the SYNTHETIC fixtures.

No test contacts SEC. URLs are matched exactly against the official endpoint layout.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2 as httpx
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.ingestion.sec.client import SecClient
from app.ingestion.sec.pipeline import SecPipeline
from tests.conftest import VALID_SEC_USER_AGENT, make_settings

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sec"
DEVICES = "9990000001"
INDUSTRIAL = "9990000002"
SHELL = "9990000003"
RETAIL = "9990000004"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def fixture_routes() -> dict[str, bytes]:
    routes: dict[str, bytes] = {
        "https://www.sec.gov/files/company_tickers_exchange.json": fixture_bytes(
            "SYNTHETIC_company_tickers_exchange.json"
        )
    }
    for cik in (DEVICES, INDUSTRIAL, SHELL, RETAIL):
        routes[f"https://data.sec.gov/submissions/CIK{cik}.json"] = fixture_bytes(
            f"SYNTHETIC_submissions_CIK{cik}.json"
        )
    for cik in (DEVICES, INDUSTRIAL, RETAIL):
        routes[f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"] = fixture_bytes(
            f"SYNTHETIC_companyfacts_CIK{cik}.json"
        )
    return routes


class FixtureTransport(httpx.MockTransport):
    """Serves fixtures; unknown URLs return 404. Records every requested URL and header."""

    def __init__(self, routes: dict[str, bytes] | None = None) -> None:
        self.routes = fixture_routes() if routes is None else routes
        self.requests: list[httpx.Request] = []
        super().__init__(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = self.routes.get(str(request.url))
        if body is None:
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, content=body, headers={"Content-Type": "application/json"})


def make_client(
    transport: httpx.BaseTransport | None = None,
    sleeps: list[float] | None = None,
    **settings: Any,
) -> SecClient:
    recorded = sleeps if sleeps is not None else []
    values: dict[str, Any] = {"sec_user_agent": VALID_SEC_USER_AGENT}
    values.update(settings)
    return SecClient(
        make_settings(**values),
        transport=transport or FixtureTransport(),
        sleep=recorded.append,
        clock=lambda: 0.0,
    )


def make_pipeline(
    engine: Engine,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[..., Any] | None = None,
    **settings: Any,
) -> SecPipeline:
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    client = make_client(transport, **settings)
    values: dict[str, Any] = {"sec_user_agent": VALID_SEC_USER_AGENT}
    values.update(settings)
    if clock is None:
        return SecPipeline(factory, make_settings(**values), client)
    return SecPipeline(factory, make_settings(**values), client, clock=clock)
