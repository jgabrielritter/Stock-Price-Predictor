"""Tiingo adapter against a fake transport with SYNTHETIC data. No request reaches Tiingo."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import httpx2 as httpx
import pytest

from app.market_data.errors import (
    MarketDataConfigurationError,
    MarketDataError,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTransportError,
)
from app.market_data.tiingo import build_tiingo_client
from tests.conftest import make_settings
from tests.price_helpers import (
    FAKE_TIINGO_KEY,
    SYNTHETIC_BENCHMARK,
    FakeTiingo,
    make_tiingo,
    synthetic_closes,
    tiingo_rows,
)

ROWS = synthetic_closes(date(2024, 1, 2), ["100.10", "101.20", "99.95"])


def fake() -> FakeTiingo:
    return FakeTiingo({SYNTHETIC_BENCHMARK: tiingo_rows(ROWS)})


@pytest.mark.parametrize(
    ("overrides", "missing"),
    [
        ({}, "MARKET_DATA_PROVIDER"),
        ({"tiingo_api_key": FAKE_TIINGO_KEY}, "MARKET_DATA_PROVIDER"),
        ({"market_data_provider": "tiingo"}, "TIINGO_API_KEY"),
    ],
)
def test_client_refuses_to_exist_without_configuration(
    overrides: dict[str, str], missing: str
) -> None:
    calls = FakeTiingo()
    with pytest.raises(MarketDataConfigurationError, match=missing):
        build_tiingo_client(make_settings(**overrides), transport=httpx.MockTransport(calls))
    assert calls.requests == []


def test_daily_prices_are_exact_decimals_and_labelled() -> None:
    calls = fake()
    settings = make_settings(market_data_provider="tiingo", tiingo_api_key=FAKE_TIINGO_KEY)
    provider = build_tiingo_client(settings, transport=httpx.MockTransport(calls))
    frame = provider.daily_prices(SYNTHETIC_BENCHMARK.lower(), date(2024, 1, 2), date(2024, 1, 3))
    assert frame.symbol == SYNTHETIC_BENCHMARK
    assert frame.currency == "USD"
    assert frame.exchange == "NYSE ARCA"
    assert [bar.close for bar in frame.bars] == [Decimal("100.1"), Decimal("101.2")]
    assert frame.bars[0].high == Decimal("101.1")
    assert frame.bars[0].dividend is None and frame.bars[0].split_ratio is None
    assert provider.requests_made == 2
    metadata, prices = calls.requests
    assert metadata.url.host == "api.tiingo.com"
    assert metadata.headers["Authorization"] == f"Token {FAKE_TIINGO_KEY}"
    for request in calls.requests:
        assert FAKE_TIINGO_KEY not in str(request.url)  # the key is only in the header
    assert prices.url.params["startDate"] == "2024-01-02"
    assert FAKE_TIINGO_KEY not in repr(provider)


def test_dividends_and_splits_are_read() -> None:
    rows = tiingo_rows(ROWS)
    rows[1]["divCash"] = 0.5
    rows[2]["splitFactor"] = 2.0
    provider, _ = make_tiingo(FakeTiingo({SYNTHETIC_BENCHMARK: rows}))
    bars = provider.daily_prices(SYNTHETIC_BENCHMARK, None, None).bars
    assert bars[1].dividend == Decimal("0.5")
    assert bars[2].split_ratio == Decimal("2.0")


def test_auth_failure_is_typed_and_not_retried() -> None:
    calls = FakeTiingo(responses=[httpx.Response(401, json={"detail": "Invalid token."})])
    provider, sleeps = make_tiingo(calls)
    with pytest.raises(ProviderAuthError) as excinfo:
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)
    assert len(calls.requests) == 1 and sleeps == []
    assert FAKE_TIINGO_KEY not in str(excinfo.value)


def test_unknown_symbol_is_not_found() -> None:
    provider, _ = make_tiingo(FakeTiingo())
    with pytest.raises(ProviderNotFoundError):
        provider.daily_prices("SYNTH-NONE", None, None)


def test_rate_limit_is_retried_then_raised_never_empty() -> None:
    calls = FakeTiingo(responses=[httpx.Response(429)] * 3)
    provider, sleeps = make_tiingo(calls, max_retries=2)
    with pytest.raises(ProviderRateLimitError):
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)
    assert len(calls.requests) == 3
    assert sleeps == [2.0, 4.0]


def test_server_error_then_success() -> None:
    calls = fake()
    calls.responses = [httpx.Response(503, headers={"Retry-After": "7"})]
    provider, sleeps = make_tiingo(calls)
    frame = provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)
    assert len(frame.bars) == 3
    assert sleeps == [7.0]


def test_transport_failure_is_typed() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("blocked", request=request)

    provider, _ = make_tiingo(refuse, max_retries=1)
    with pytest.raises(ProviderTransportError, match="network policy"):
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)


def test_non_us_listing_is_refused_rather_than_guessing_currency() -> None:
    calls = FakeTiingo({SYNTHETIC_BENCHMARK: tiingo_rows(ROWS)}, exchange="SHE")
    provider, _ = make_tiingo(calls)
    with pytest.raises(ProviderResponseError, match="currency"):
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)
    assert len(calls.requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"detail": "Error"}',
        b'[{"date": "2024-01-02T00:00:00.000Z"}]',
        b'[{"date": "bad", "close": 1}]',
        b'[{"date": "2024-01-02T00:00:00.000Z", "close": "1"}]',
        b'[{"date": "2024-01-02T00:00:00.000Z", "close": 1, "volume": 1.5}]',
    ],
)
def test_unusable_price_responses_are_errors(body: bytes) -> None:
    calls = FakeTiingo(
        responses=[
            httpx.Response(200, json={"ticker": "SYNTH-IDX", "exchangeCode": "NYSE"}),
            httpx.Response(200, content=body),
        ]
    )
    provider, _ = make_tiingo(calls)
    with pytest.raises(MarketDataError):
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)


def test_redirects_are_not_followed() -> None:
    calls = FakeTiingo(
        responses=[httpx.Response(302, headers={"Location": "https://elsewhere.example/"})]
    )
    provider, _ = make_tiingo(calls)
    with pytest.raises(ProviderResponseError, match="302"):
        provider.daily_prices(SYNTHETIC_BENCHMARK, None, None)
    assert len(calls.requests) == 1
