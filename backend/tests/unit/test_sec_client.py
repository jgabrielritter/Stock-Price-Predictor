"""SEC client: identification, throttling, retries and error classification (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime
from typing import Any

import httpx2 as httpx
import pytest

from app.ingestion.sec.client import (
    MAX_RETRY_AFTER_SECONDS,
    RateLimiter,
    SecClient,
    companyfacts_url,
    parse_retry_after,
    submissions_url,
)
from app.ingestion.sec.errors import (
    SecAccessDeniedError,
    SecClientError,
    SecConfigurationError,
    SecInvalidResponseError,
    SecNotFoundError,
    SecRateLimitedError,
    SecServerError,
    SecTransportError,
)
from tests.conftest import VALID_SEC_USER_AGENT, make_settings
from tests.sec_helpers import make_client as _fixture_client


class FakeTime:
    """Clock that advances when slept on, so limiter waits and backoff waits are separable."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    transport: httpx.BaseTransport,
    sleeps: list[float] | None = None,
    **settings: Any,
) -> SecClient:
    """Client whose fake clock advances on sleep; with ``sleeps`` given, records every wait."""
    if sleeps is None:
        return _fixture_client(transport, **settings)
    fake = FakeTime()
    fake.sleeps = sleeps
    values: dict[str, Any] = {"sec_user_agent": VALID_SEC_USER_AGENT, **settings}
    return SecClient(
        make_settings(**values), transport=transport, sleep=fake.sleep, clock=fake.clock
    )


URL = submissions_url("0000000001")


def scripted(*responses: httpx.Response | Exception) -> tuple[httpx.MockTransport, list[str]]:
    """Transport answering each request with the next scripted response."""
    queue = list(responses)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("user-agent", ""))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.MockTransport(handler), seen


def ok(body: bytes = b'{"cik": "1", "val": 1.10}') -> httpx.Response:
    return httpx.Response(200, content=body, headers={"Last-Modified": "Mon, 01 Dec 2026"})


def test_success_returns_exact_bytes_hash_and_decimal_values() -> None:
    transport, agents = scripted(ok())
    with make_client(transport) as client:
        document = client.get_json(URL)
    assert document.data["val"] == Decimal("1.10")
    assert isinstance(document.data["val"], Decimal)
    assert document.content == b'{"cik": "1", "val": 1.10}'
    assert len(document.sha256) == 64
    assert document.last_modified == "Mon, 01 Dec 2026"
    assert agents == [VALID_SEC_USER_AGENT]
    assert client.request_count == 1


@pytest.mark.parametrize(
    "agent",
    [None, "", "FinSight/1.0", "FinSight/1.0 contact@example.com", "App ops@your-domain.com"],
)
def test_missing_or_placeholder_user_agent_refuses_to_build(agent: str | None) -> None:
    transport, seen = scripted(ok())
    with pytest.raises(SecConfigurationError) as excinfo:
        SecClient(make_settings(sec_user_agent=agent), transport=transport)
    assert "No SEC request was made" in str(excinfo.value)
    assert seen == []


def test_invalid_json_is_a_typed_error() -> None:
    transport, _ = scripted(ok(b"<html>not json</html>"))
    with make_client(transport) as client, pytest.raises(SecInvalidResponseError):
        client.get_json(URL)


def test_404_is_not_retried() -> None:
    transport, seen = scripted(httpx.Response(404))
    sleeps: list[float] = []
    with make_client(transport, sleeps) as client, pytest.raises(SecNotFoundError):
        client.get_json(companyfacts_url("0000000001"))
    assert len(seen) == 1
    assert sleeps == []


def test_403_is_not_retried_and_does_not_leak_user_agent() -> None:
    transport, seen = scripted(httpx.Response(403))
    with make_client(transport) as client, pytest.raises(SecAccessDeniedError) as excinfo:
        client.get_json(URL)
    assert len(seen) == 1
    assert "finsight-tests.io" not in str(excinfo.value)


def test_other_4xx_is_permanent() -> None:
    transport, seen = scripted(httpx.Response(400))
    with make_client(transport) as client, pytest.raises(SecClientError):
        client.get_json(URL)
    assert len(seen) == 1


def test_429_honours_retry_after_then_succeeds() -> None:
    transport, seen = scripted(httpx.Response(429, headers={"Retry-After": "7"}), ok())
    sleeps: list[float] = []
    with make_client(transport, sleeps) as client:
        client.get_json(URL)
    assert len(seen) == 2
    assert sleeps == [7.0]
    assert client.request_count == 2


def test_429_with_excessive_retry_after_is_not_waited_out() -> None:
    delay = str(int(MAX_RETRY_AFTER_SECONDS) + 600)
    transport, seen = scripted(httpx.Response(429, headers={"Retry-After": delay}), ok())
    sleeps: list[float] = []
    with make_client(transport, sleeps) as client, pytest.raises(SecRateLimitedError):
        client.get_json(URL)
    assert len(seen) == 1
    assert sleeps == []


def test_5xx_retries_with_exponential_backoff_and_gives_up() -> None:
    transport, seen = scripted(*[httpx.Response(503) for _ in range(4)])
    sleeps: list[float] = []
    with (
        make_client(transport, sleeps, sec_max_retries=3) as client,
        pytest.raises(SecServerError),
    ):
        client.get_json(URL)
    assert len(seen) == 4  # first attempt + 3 retries
    assert sleeps == [1.0, 2.0, 4.0]


def test_5xx_then_success() -> None:
    transport, _ = scripted(httpx.Response(500), httpx.Response(502), ok())
    sleeps: list[float] = []
    with make_client(transport, sleeps) as client:
        assert client.get_json(URL).status_code == 200
    assert sleeps == [1.0, 2.0]


def test_timeouts_are_retried_then_raised() -> None:
    transport, seen = scripted(
        httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow")
    )
    with make_client(transport, sec_max_retries=2) as client, pytest.raises(SecTransportError):
        client.get_json(URL)
    assert len(seen) == 3


def test_connection_error_then_success() -> None:
    transport, _ = scripted(httpx.ConnectError("refused"), ok())
    with make_client(transport) as client:
        assert client.get_json(URL).status_code == 200


def test_zero_retries_means_one_attempt() -> None:
    transport, seen = scripted(httpx.Response(503), ok())
    with make_client(transport, sec_max_retries=0) as client, pytest.raises(SecServerError):
        client.get_json(URL)
    assert len(seen) == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/api.json",
        "http://data.sec.gov/submissions/CIK0000000001.json",
        "https://data.sec.gov.evil.example/x.json",
    ],
)
def test_only_sec_hosts_over_https_are_requested(url: str) -> None:
    transport, seen = scripted(ok())
    with make_client(transport) as client, pytest.raises(ValueError):
        client.get_json(url)
    assert seen == []


def test_rate_limiter_spaces_requests() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(5, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        limiter.acquire()
    assert sleeps == pytest.approx([0.2, 0.2])
    now[0] += 10  # idle time is not banked into a burst beyond one request
    limiter.acquire()
    assert len(sleeps) == 2


def test_client_applies_configured_rate() -> None:
    transport, _ = scripted(ok(), ok(), ok())
    sleeps: list[float] = []
    with make_client(transport, sleeps, sec_max_requests_per_second=2) as client:
        for _ in range(3):
            client.get_json(URL)
    # Requests are instantaneous on the fake clock, so each later one waits a full interval.
    assert sleeps == pytest.approx([0.5, 0.5])


def test_rate_limit_setting_cannot_exceed_sec_maximum() -> None:
    with pytest.raises(ValueError):
        make_settings(sec_max_requests_per_second=11)


def test_parse_retry_after_forms() -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after(format_datetime(now + timedelta(seconds=30)), now=now) == 30.0
    assert parse_retry_after(format_datetime(now - timedelta(seconds=30)), now=now) == 0.0
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None


def test_oversized_response_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.ingestion.sec.client.MAX_RESPONSE_BYTES", 10)
    transport, _ = scripted(ok(b'{"cik": "0000000001", "padding": "xxxxxxxx"}'))
    with make_client(transport) as client, pytest.raises(SecInvalidResponseError):
        client.get_json(URL)
