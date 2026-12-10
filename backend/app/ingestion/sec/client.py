"""HTTP client for the official SEC EDGAR JSON APIs.

Fair-access behaviour (https://www.sec.gov/os/accessing-edgar-data):

* Every request carries the owner-supplied ``SEC_USER_AGENT``. Without an acceptable value the
  client cannot be constructed, so no request can be made.
* Requests are spaced to at most ``SEC_MAX_REQUESTS_PER_SECOND`` (default 5, SEC limit 10),
  across all threads using one client.
* 429, 5xx, timeouts and connection errors are retried a bounded number of times with
  exponential backoff; ``Retry-After`` is honoured when present.
* 403 and other 4xx responses are permanent for this run and are not retried.
* Only the two SEC hosts below can be requested; URLs never come from user input.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx

from app.core.config import Settings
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

logger = logging.getLogger("app.ingestion.sec.client")

DATA_BASE_URL = "https://data.sec.gov"
WWW_BASE_URL = "https://www.sec.gov"
ALLOWED_HOSTS = frozenset({"data.sec.gov", "www.sec.gov"})

MAX_RESPONSE_BYTES = 256 * 1024 * 1024
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_CAP_SECONDS = 30.0
# A Retry-After longer than this is not waited out; the request fails instead.
MAX_RETRY_AFTER_SECONDS = 120.0


def submissions_url(cik: str) -> str:
    return f"{DATA_BASE_URL}/submissions/CIK{cik}.json"


def submissions_page_url(name: str) -> str:
    return f"{DATA_BASE_URL}/submissions/{name}"


def companyfacts_url(cik: str) -> str:
    return f"{DATA_BASE_URL}/api/xbrl/companyfacts/CIK{cik}.json"


def company_tickers_exchange_url() -> str:
    return f"{WWW_BASE_URL}/files/company_tickers_exchange.json"


def filing_index_url(cik: str, accession_number: str) -> str:
    """Archive folder of one filing (used for traceability links, not fetched)."""
    return f"{WWW_BASE_URL}/Archives/edgar/data/{int(cik)}/{accession_number.replace('-', '')}/"


def filing_document_url(cik: str, accession_number: str, primary_document: str) -> str:
    return filing_index_url(cik, accession_number) + primary_document


@dataclass(frozen=True)
class SecDocument:
    """One retrieved JSON document, with the exact bytes received."""

    url: str
    content: bytes
    data: Any
    sha256: str
    retrieved_at: datetime
    last_modified: str | None
    status_code: int


def require_user_agent(settings: Settings) -> str:
    issue = settings.sec_user_agent_issue()
    if issue is not None or settings.sec_user_agent is None:
        message = issue.message if issue else "Not set."
        raise SecConfigurationError(
            f"SEC_USER_AGENT is not usable: {message} Set it to an application name and a "
            "contact email you control, e.g. 'FinSight/1.0 (you@your-domain)'. No SEC request "
            "was made."
        )
    return settings.sec_user_agent


class RateLimiter:
    """Spaces request starts at least ``1 / rate`` seconds apart (thread-safe)."""

    def __init__(
        self,
        requests_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self.interval = 1.0 / requests_per_second
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_allowed: float | None = None

    def acquire(self) -> None:
        with self._lock:
            now = self._clock()
            if self._next_allowed is not None and now < self._next_allowed:
                self._sleep(self._next_allowed - now)
                now = self._next_allowed
            self._next_allowed = now + self.interval


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP-date)."""
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    delta = (when - (now or datetime.now(UTC))).total_seconds()
    return max(delta, 0.0)


def decode_json(content: bytes, url: str, status_code: int) -> Any:
    """Parse JSON keeping every number exact (Decimal), never float."""
    try:
        return json.loads(content, parse_float=Decimal, parse_int=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SecInvalidResponseError(
            f"Response from {url} is not valid JSON ({type(exc).__name__}).",
            status_code=status_code,
            url=url,
        ) from exc


class SecClient:
    """Rate-limited, retrying SEC EDGAR client. Use as a context manager to close connections."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._user_agent = require_user_agent(settings)
        self.max_retries = settings.sec_max_retries
        self._sleep = sleep
        self._limiter = RateLimiter(settings.sec_max_requests_per_second, clock=clock, sleep=sleep)
        self._http = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(settings.sec_request_timeout_seconds),
            headers={
                "User-Agent": self._user_agent,
                "Accept": "application/json",
                "Accept-Encoding": "gzip, deflate",
            },
            follow_redirects=False,
        )
        self._count_lock = threading.Lock()
        self.request_count = 0

    def __enter__(self) -> SecClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _count(self) -> None:
        with self._count_lock:
            self.request_count += 1

    def get_json(self, url: str) -> SecDocument:
        host = urlsplit(url).hostname
        if urlsplit(url).scheme != "https" or host not in ALLOWED_HOSTS:
            raise ValueError(f"Refusing to request a non-SEC URL: {url}")

        attempt = 0
        while True:
            self._limiter.acquire()
            self._count()
            try:
                status, headers, content = self._fetch(url)
            except httpx.TimeoutException as exc:
                error: Exception = SecTransportError(
                    f"Timed out requesting {url}.", status_code=None, url=url
                )
                wait = self._backoff(attempt)
                cause: Exception | None = exc
            except httpx.TransportError as exc:
                error = SecTransportError(
                    f"Connection failed for {url} ({type(exc).__name__}).",
                    status_code=None,
                    url=url,
                )
                wait = self._backoff(attempt)
                cause = exc
            else:
                if 200 <= status < 300:
                    return SecDocument(
                        url=url,
                        content=content,
                        data=decode_json(content, url, status),
                        sha256=hashlib.sha256(content).hexdigest(),
                        retrieved_at=datetime.now(UTC),
                        last_modified=headers.get("last-modified"),
                        status_code=status,
                    )
                error, retry_after = self._classify(status, headers, url)
                if not getattr(error, "retryable", False):
                    raise error
                wait = retry_after if retry_after is not None else self._backoff(attempt)
                if wait > MAX_RETRY_AFTER_SECONDS:
                    raise error
                cause = None

            if attempt >= self.max_retries:
                if cause is not None:
                    raise error from cause
                raise error
            logger.warning(
                "sec request retry",
                extra={
                    "fields": {
                        "event": "sec_retry",
                        "url": url,
                        "attempt": attempt + 1,
                        "wait_seconds": round(wait, 2),
                        "error": type(error).__name__,
                    }
                },
            )
            self._sleep(wait)
            attempt += 1

    def _fetch(self, url: str) -> tuple[int, httpx.Headers, bytes]:
        with self._http.stream("GET", url) as response:
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise SecInvalidResponseError(
                        f"Response from {url} exceeds {MAX_RESPONSE_BYTES} bytes.",
                        status_code=response.status_code,
                        url=url,
                    )
                chunks.append(chunk)
            return response.status_code, response.headers, b"".join(chunks)

    @staticmethod
    def _backoff(attempt: int) -> float:
        return float(min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * (2**attempt)))

    @staticmethod
    def _classify(status: int, headers: httpx.Headers, url: str) -> tuple[Exception, float | None]:
        if status == 404:
            return SecNotFoundError(f"SEC returned 404 for {url}.", status_code=404, url=url), None
        if status == 403:
            return (
                SecAccessDeniedError(
                    f"SEC returned 403 for {url}. The User-Agent may be rejected, or this client "
                    "exceeded the SEC request rate and is temporarily blocked. Not retried.",
                    status_code=403,
                    url=url,
                ),
                None,
            )
        if status == 429:
            return (
                SecRateLimitedError(f"SEC returned 429 for {url}.", status_code=429, url=url),
                parse_retry_after(headers.get("retry-after")),
            )
        if status >= 500:
            return (
                SecServerError(f"SEC returned {status} for {url}.", status_code=status, url=url),
                parse_retry_after(headers.get("retry-after")),
            )
        return (
            SecClientError(f"SEC returned {status} for {url}.", status_code=status, url=url),
            None,
        )
