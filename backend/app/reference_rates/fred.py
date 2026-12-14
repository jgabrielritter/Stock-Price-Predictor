"""FRED series observations (data source ``fred``).

* The client cannot be constructed unless ``FRED_API_KEY`` is set and looks like a FRED key, so
  no request is ever made without the owner's own key.
* FRED accepts the key only as the ``api_key`` query parameter. So request URLs are never logged
  by FinSight, never put in an error, and a filter on the ``httpx`` logger replaces the key in
  that library's own request log line. The key is never stored in the database.
* Redirects are not followed. 400 (FRED's answer to a bad key or an unknown series), 401, 403
  and 404 are not retried; 429, 5xx, timeouts and connection failures are retried
  ``FRED_MAX_RETRIES`` times with backoff, then raised as typed errors. FRED's own error text
  is never echoed.
* A value of ``.`` means FRED has no observation for that date (a holiday): it is passed on as
  missing, never as zero.

Endpoint (https://fred.stlouisfed.org/docs/api/fred/series_observations.html):
``GET /fred/series/observations?series_id=DTB3&file_type=json&observation_start&observation_end``.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import httpx2 as httpx

from app.core.config import Settings
from app.market_data.errors import (
    MarketDataConfigurationError,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderServerError,
    ProviderTransportError,
)
from app.reference_rates.provider import RateFrame, RateObservation, normalize_series

logger = logging.getLogger("app.reference_rates.fred")

SOURCE_CODE = "fred"
BASE_URL = "https://api.stlouisfed.org"
OBSERVATIONS_PATH = "/fred/series/observations"
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
BACKOFF_BASE_SECONDS = 2.0
MAX_RETRY_AFTER_SECONDS = 60.0
_KEY_IN_TEXT = re.compile(r"(api_key=)[^&\s\"']+", re.IGNORECASE)
_VALUE_RE = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


class RedactApiKey(logging.Filter):
    """Replaces ``api_key=…`` in a log record's message with ``api_key=[redacted]``."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "api_key=" in message.lower():
            record.msg = _KEY_IN_TEXT.sub(r"\1[redacted]", message)
            record.args = None
        return True


def _install_redaction() -> None:
    for name in ("httpx", "httpx2"):
        target = logging.getLogger(name)
        if not any(isinstance(f, RedactApiKey) for f in target.filters):
            target.addFilter(RedactApiKey())


def build_fred_client(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> FredProvider:
    issues = settings.reference_rate_issues()
    if issues or settings.fred_api_key is None:
        detail = issues[0].message if issues else "Not set."
        raise MarketDataConfigurationError(
            f"FRED_API_KEY: {detail} Rate refresh from FRED is off (docs/MARKET_DATA.md); "
            "CSV rate import works without it."
        )
    return FredProvider(
        api_key=settings.fred_api_key.get_secret_value(),
        timeout_seconds=settings.fred_request_timeout_seconds,
        max_retries=settings.fred_max_retries,
        transport=transport,
        sleep=sleep,
    )


class FredProvider:
    source_code = SOURCE_CODE

    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: float,
        max_retries: int,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        _install_redaction()
        self._api_key = api_key
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"Accept": "application/json"},
            timeout=timeout_seconds,
            follow_redirects=False,
            transport=transport,
        )
        self._max_retries = max_retries
        self._sleep = sleep
        self.requests_made = 0

    def __repr__(self) -> str:  # never show the key
        return "FredProvider(base_url='https://api.stlouisfed.org')"

    def close(self) -> None:
        self._client.close()

    def observations(self, series: str, start: date | None, end: date | None) -> RateFrame:
        series_code = normalize_series(series)
        params = {"series_id": series_code, "file_type": "json", "sort_order": "asc"}
        if start is not None:
            params["observation_start"] = start.isoformat()
        if end is not None:
            params["observation_end"] = end.isoformat()
        body = self._get_json(params)
        if not isinstance(body, dict) or not isinstance(body.get("observations"), list):
            raise ProviderResponseError("FRED response has no observations list.", status_code=200)
        observations = [_observation(row, i) for i, row in enumerate(body["observations"])]
        dates = [o.obs_date for o in observations]
        if len(set(dates)) != len(dates):
            raise ProviderResponseError(
                "FRED returned the same date twice; nothing was stored.", status_code=200
            )
        observations.sort(key=lambda o: o.obs_date)
        units = body.get("units")
        return RateFrame(
            series_code=series_code,
            observations=observations,
            metadata={"units": str(units)} if units else {},
        )

    def _get_json(self, params: dict[str, str]) -> Any:
        attempt = 0
        while True:
            attempt += 1
            self.requests_made += 1
            try:
                response = self._client.get(
                    OBSERVATIONS_PATH, params={**params, "api_key": self._api_key}
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt <= self._max_retries:
                    self._backoff(attempt, None)
                    continue
                raise ProviderTransportError(
                    f"Could not reach api.stlouisfed.org ({type(exc).__name__}). The host may "
                    "be blocked by this environment's network policy.",
                    status_code=None,
                ) from None
            status = response.status_code
            logger.info(
                "fred request",
                extra={
                    "fields": {
                        "event": "fred_request",
                        "series": params["series_id"],
                        "status": status,
                    }
                },
            )
            if status == 200:
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise ProviderResponseError("FRED response is too large.", status_code=200)
                try:
                    return json.loads(response.content)
                except ValueError:
                    raise ProviderResponseError(
                        "FRED response is not valid JSON.", status_code=200
                    ) from None
            if status == 400:
                # FRED answers 400 both for an unregistered key and for an unknown series.
                raise ProviderNotFoundError(
                    "FRED rejected the request (HTTP 400): the series does not exist or "
                    "FRED_API_KEY is not registered.",
                    status_code=status,
                )
            if status in (401, 403):
                raise ProviderAuthError(
                    f"FRED refused the request (HTTP {status}). Check FRED_API_KEY.",
                    status_code=status,
                )
            if status == 404:
                raise ProviderNotFoundError(
                    "FRED does not know this series (HTTP 404).", status_code=status
                )
            if status == 429 or status >= 500:
                if attempt <= self._max_retries:
                    self._backoff(attempt, response.headers.get("Retry-After"))
                    continue
                if status == 429:
                    raise ProviderRateLimitError(
                        "FRED rate limit reached (HTTP 429); try again later.",
                        status_code=status,
                    )
                raise ProviderServerError(f"FRED server error (HTTP {status}).", status_code=status)
            raise ProviderResponseError(
                f"FRED returned an unexpected HTTP {status}.", status_code=status
            )

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
        if retry_after is not None and retry_after.strip().isdigit():
            delay = max(delay, float(retry_after.strip()))
        self._sleep(min(delay, MAX_RETRY_AFTER_SECONDS))


def _observation(row: Any, index: int) -> RateObservation:
    if not isinstance(row, dict):
        raise ProviderResponseError(f"FRED observation {index} is not an object.", status_code=200)
    try:
        obs_date = date.fromisoformat(str(row.get("date") or ""))
    except ValueError:
        raise ProviderResponseError(
            f"FRED observation {index} has an invalid date.", status_code=200
        ) from None
    raw = row.get("value")
    if not isinstance(raw, str):
        raise ProviderResponseError(
            f"FRED observation {index} has a non-text value.", status_code=200
        )
    raw = raw.strip()
    if raw == ".":
        return RateObservation(obs_date=obs_date, value_percent=None)
    if not _VALUE_RE.match(raw):
        raise ProviderResponseError(
            f"FRED observation {index} has a non-numeric value.", status_code=200
        )
    return RateObservation(obs_date=obs_date, value_percent=Decimal(raw))
