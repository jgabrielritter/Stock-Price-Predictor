"""FRED adapter against a fake transport with SYNTHETIC data. No request reaches FRED."""

from __future__ import annotations

import logging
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
    ProviderServerError,
    ProviderTransportError,
)
from app.reference_rates.fred import RedactApiKey, build_fred_client
from tests.conftest import make_settings
from tests.rate_helpers import (
    FAKE_FRED_KEY,
    SYNTHETIC_SERIES,
    FakeFred,
    make_fred,
    synthetic_rates,
)

ROWS = synthetic_rates(date(2024, 1, 2), ["5.24", None, "5.2"])


def fake() -> FakeFred:
    return FakeFred({SYNTHETIC_SERIES: ROWS})


@pytest.mark.parametrize(
    ("key", "message"),
    [(None, "Not set"), ("short-key", "Does not look like a FRED key")],
)
def test_client_refuses_to_exist_without_a_usable_key(key: str | None, message: str) -> None:
    calls = fake()
    with pytest.raises(MarketDataConfigurationError, match=message) as raised:
        build_fred_client(make_settings(fred_api_key=key), transport=httpx.MockTransport(calls))
    assert calls.requests == []
    assert "short-key" not in str(raised.value)


def test_observations_are_exact_decimals_with_missing_kept_as_none() -> None:
    calls = fake()
    provider = build_fred_client(
        make_settings(fred_api_key=FAKE_FRED_KEY), transport=httpx.MockTransport(calls)
    )
    frame = provider.observations(SYNTHETIC_SERIES.lower(), date(2024, 1, 2), date(2024, 1, 4))
    assert frame.series_code == SYNTHETIC_SERIES
    assert [(o.obs_date, o.value_percent) for o in frame.observations] == [
        (date(2024, 1, 2), Decimal("5.24")),
        (date(2024, 1, 3), None),
        (date(2024, 1, 4), Decimal("5.2")),
    ]
    request = calls.requests[0]
    assert request.url.host == "api.stlouisfed.org"
    assert request.url.path == "/fred/series/observations"
    params = dict(request.url.params)
    assert params["series_id"] == SYNTHETIC_SERIES
    assert params["file_type"] == "json"
    assert params["observation_start"] == "2024-01-02"
    assert params["observation_end"] == "2024-01-04"
    assert "authorization" not in request.headers
    assert provider.requests_made == 1
    assert FAKE_FRED_KEY not in repr(provider)


def test_key_never_appears_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    provider, _ = make_fred(fake())
    with caplog.at_level(logging.DEBUG):
        provider.observations(SYNTHETIC_SERIES, None, None)
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "fred_request" in str([getattr(r, "fields", {}) for r in caplog.records])
    assert FAKE_FRED_KEY not in text
    assert "api_key=[redacted]" in text  # the HTTP library's own request line, redacted


def test_redaction_filter_rewrites_the_message() -> None:
    record = logging.LogRecord(
        "httpx2", logging.INFO, __file__, 1, "GET %s", ("https://x/?a=1&api_key=secret&b=2",), None
    )
    assert RedactApiKey().filter(record)
    assert record.getMessage() == "GET https://x/?a=1&api_key=[redacted]&b=2"


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_typed_not_retried_and_never_echo_fred(status: int) -> None:
    body = {"error_code": status, "error_message": f"echo {FAKE_FRED_KEY}"}
    calls = FakeFred(responses=[httpx.Response(status, json=body)])
    provider, sleeps = make_fred(calls)
    expected = ProviderAuthError if status in (401, 403) else ProviderNotFoundError
    with pytest.raises(expected) as raised:
        provider.observations(SYNTHETIC_SERIES, None, None)
    assert FAKE_FRED_KEY not in str(raised.value)
    assert "api.stlouisfed.org/fred" not in str(raised.value)
    assert len(calls.requests) == 1
    assert sleeps == []


def test_unknown_series_from_the_fake_is_a_typed_error() -> None:
    provider, _ = make_fred(fake())
    with pytest.raises(ProviderNotFoundError, match="HTTP 400"):
        provider.observations("NOSUCHSERIES", None, None)


def test_rate_limit_is_retried_then_raised() -> None:
    calls = FakeFred(responses=[httpx.Response(429, headers={"Retry-After": "7"})] * 3)
    provider, sleeps = make_fred(calls)
    with pytest.raises(ProviderRateLimitError):
        provider.observations(SYNTHETIC_SERIES, None, None)
    assert len(calls.requests) == 3
    assert sleeps == [7.0, 7.0]


def test_server_error_then_success() -> None:
    calls = FakeFred({SYNTHETIC_SERIES: ROWS}, responses=[httpx.Response(503)])
    provider, sleeps = make_fred(calls)
    frame = provider.observations(SYNTHETIC_SERIES, None, None)
    assert len(frame.observations) == 3
    assert sleeps == [2.0]


def test_server_error_after_retries_is_typed() -> None:
    calls = FakeFred(responses=[httpx.Response(500)] * 2)
    provider, _ = make_fred(calls, max_retries=1)
    with pytest.raises(ProviderServerError):
        provider.observations(SYNTHETIC_SERIES, None, None)


def test_transport_failure_is_typed_without_the_url() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused {request.url}", request=request)

    provider, _ = make_fred(refuse, max_retries=0)
    with pytest.raises(ProviderTransportError) as raised:
        provider.observations(SYNTHETIC_SERIES, None, None)
    assert FAKE_FRED_KEY not in str(raised.value)


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"observations": "nope"}',
        b"[]",
        b'{"observations": [1]}',
        b'{"observations": [{"date": "bad", "value": "1"}]}',
        b'{"observations": [{"date": "2024-01-02", "value": 5.24}]}',
        b'{"observations": [{"date": "2024-01-02", "value": "five"}]}',
        b'{"observations": [{"date": "2024-01-02", "value": "1"},'
        b' {"date": "2024-01-02", "value": "2"}]}',
    ],
)
def test_unusable_responses_are_errors_never_empty_data(body: bytes) -> None:
    provider, _ = make_fred(FakeFred(responses=[httpx.Response(200, content=body)]))
    with pytest.raises(MarketDataError):
        provider.observations(SYNTHETIC_SERIES, None, None)


def test_redirects_are_not_followed() -> None:
    calls = FakeFred(responses=[httpx.Response(302, headers={"Location": "https://a.example/"})])
    provider, _ = make_fred(calls)
    with pytest.raises(ProviderResponseError, match="302"):
        provider.observations(SYNTHETIC_SERIES, None, None)
    assert len(calls.requests) == 1
