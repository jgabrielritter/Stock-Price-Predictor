"""Tiingo end-of-day prices (data source ``tiingo``).

* The client cannot be constructed unless ``MARKET_DATA_PROVIDER=tiingo`` and
  ``TIINGO_API_KEY`` are set, so no request is ever made without the owner's own key.
* The key is sent only in the ``Authorization`` header to ``api.tiingo.com``. It is never
  logged, never put in a URL, never stored in the database and never included in an error.
* Redirects are not followed. 401/403/404 are not retried; 429, 5xx, timeouts and connection
  failures are retried ``TIINGO_MAX_RETRIES`` times with backoff, then raised as typed errors.
* JSON numbers are parsed as ``Decimal`` so no price passes through a float.
* Tiingo does not state a currency per ticker in this endpoint. FinSight accepts a symbol only
  when Tiingo lists it on a U.S. exchange (prices in USD); anything else is refused rather than
  guessed.

Endpoints (https://api.tiingo.com/documentation/end-of-day):
``GET /tiingo/daily/{ticker}`` (metadata) and ``GET /tiingo/daily/{ticker}/prices``.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import quote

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
from app.market_data.provider import PriceBar, PriceFrame, normalize_symbol

logger = logging.getLogger("app.market_data.tiingo")

SOURCE_CODE = "tiingo"
BASE_URL = "https://api.tiingo.com"
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
BACKOFF_BASE_SECONDS = 2.0
MAX_RETRY_AFTER_SECONDS = 60.0
# Exchanges whose listings Tiingo prices in U.S. dollars.
US_EXCHANGES = frozenset(
    {"NASDAQ", "NYSE", "NYSE ARCA", "NYSE MKT", "NYSE AMERICAN", "NYSE NATIONAL", "AMEX", "BATS"}
)


def build_tiingo_client(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> TiingoProvider:
    if settings.market_data_provider != "tiingo":
        raise MarketDataConfigurationError(
            "MARKET_DATA_PROVIDER is not set to tiingo, so price refresh is off. Set "
            "MARKET_DATA_PROVIDER=tiingo and TIINGO_API_KEY in the environment "
            "(docs/MARKET_DATA.md). CSV price import works without either."
        )
    if settings.tiingo_api_key is None:
        raise MarketDataConfigurationError(
            "TIINGO_API_KEY is not set. Create a key in your own Tiingo account and set it in "
            "the environment (docs/MARKET_DATA.md). It is never stored in the database."
        )
    return TiingoProvider(
        api_key=settings.tiingo_api_key.get_secret_value(),
        timeout_seconds=settings.tiingo_request_timeout_seconds,
        max_retries=settings.tiingo_max_retries,
        transport=transport,
        sleep=sleep,
    )


class TiingoProvider:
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
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Token {api_key}", "Accept": "application/json"},
            timeout=timeout_seconds,
            follow_redirects=False,
            transport=transport,
        )
        self._max_retries = max_retries
        self._sleep = sleep
        self.requests_made = 0

    def __repr__(self) -> str:  # never show the key
        return "TiingoProvider(base_url='https://api.tiingo.com')"

    def close(self) -> None:
        self._client.close()

    def daily_prices(self, symbol: str, start: date | None, end: date | None) -> PriceFrame:
        ticker = normalize_symbol(symbol)
        path = f"/tiingo/daily/{quote(ticker.lower(), safe='-.')}"
        metadata = self._get_json(path, {})
        if not isinstance(metadata, dict):
            raise ProviderResponseError("Tiingo metadata is not a JSON object.", status_code=200)
        exchange = str(metadata.get("exchangeCode") or "").strip().upper()
        if exchange not in US_EXCHANGES:
            raise ProviderResponseError(
                f"Tiingo lists {ticker} on exchange {exchange or 'unknown'!r}; FinSight only "
                "accepts U.S. listings from Tiingo because the endpoint does not state a "
                "currency.",
                status_code=200,
            )
        params: dict[str, str] = {"format": "json", "resampleFreq": "daily"}
        if start is not None:
            params["startDate"] = start.isoformat()
        if end is not None:
            params["endDate"] = end.isoformat()
        rows = self._get_json(f"{path}/prices", params)
        if not isinstance(rows, list):
            raise ProviderResponseError("Tiingo prices are not a JSON list.", status_code=200)
        bars = [_bar(row, index) for index, row in enumerate(rows)]
        bars.sort(key=lambda bar: bar.price_date)
        name = metadata.get("name")
        return PriceFrame(
            symbol=ticker,
            currency="USD",
            bars=bars,
            name=str(name).strip() if name else None,
            exchange=exchange,
            metadata={"adjustment_basis": "Tiingo adjClose (splits and cash dividends)"},
        )

    def _get_json(self, path: str, params: dict[str, str]) -> Any:
        attempt = 0
        while True:
            attempt += 1
            self.requests_made += 1
            try:
                response = self._client.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt <= self._max_retries:
                    self._backoff(attempt, None)
                    continue
                raise ProviderTransportError(
                    f"Could not reach api.tiingo.com ({type(exc).__name__}). The host may be "
                    "blocked by this environment's network policy.",
                    status_code=None,
                ) from None
            status = response.status_code
            logger.info(
                "tiingo request",
                extra={"fields": {"event": "tiingo_request", "path": path, "status": status}},
            )
            if status == 200:
                if len(response.content) > MAX_RESPONSE_BYTES:
                    raise ProviderResponseError("Tiingo response is too large.", status_code=200)
                try:
                    return json.loads(response.content, parse_float=Decimal)
                except ValueError:
                    raise ProviderResponseError(
                        "Tiingo response is not valid JSON.", status_code=200
                    ) from None
            if status in (401, 403):
                raise ProviderAuthError(
                    f"Tiingo refused the request (HTTP {status}). Check TIINGO_API_KEY and the "
                    "plan's entitlements.",
                    status_code=status,
                )
            if status == 404:
                raise ProviderNotFoundError(
                    "Tiingo does not know this symbol (HTTP 404).", status_code=status
                )
            if status == 429 or status >= 500:
                if attempt <= self._max_retries:
                    self._backoff(attempt, response.headers.get("Retry-After"))
                    continue
                if status == 429:
                    raise ProviderRateLimitError(
                        "Tiingo rate limit reached (HTTP 429). The free plan allows about 50 "
                        "requests an hour; try again later.",
                        status_code=status,
                    )
                raise ProviderServerError(
                    f"Tiingo server error (HTTP {status}).", status_code=status
                )
            raise ProviderResponseError(
                f"Tiingo returned an unexpected HTTP {status}.", status_code=status
            )

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
        if retry_after is not None and retry_after.strip().isdigit():
            delay = max(delay, float(retry_after.strip()))
        self._sleep(min(delay, MAX_RETRY_AFTER_SECONDS))


def _decimal(row: dict[str, Any], key: str, index: int) -> Decimal | None:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ProviderResponseError(
            f"Tiingo price row {index} has a non-numeric {key}.", status_code=200
        )
    return Decimal(value)


def _bar(row: Any, index: int) -> PriceBar:
    if not isinstance(row, dict):
        raise ProviderResponseError(f"Tiingo price row {index} is not an object.", status_code=200)
    raw_date = str(row.get("date") or "")
    try:
        price_date = date.fromisoformat(raw_date[:10])
    except ValueError:
        raise ProviderResponseError(
            f"Tiingo price row {index} has an invalid date.", status_code=200
        ) from None
    close = _decimal(row, "close", index)
    if close is None:
        raise ProviderResponseError(f"Tiingo price row {index} has no close.", status_code=200)
    volume = _decimal(row, "volume", index)
    if volume is not None and volume != volume.to_integral_value():
        raise ProviderResponseError(
            f"Tiingo price row {index} has a fractional volume.", status_code=200
        )
    dividend = _decimal(row, "divCash", index)
    split = _decimal(row, "splitFactor", index)
    return PriceBar(
        price_date=price_date,
        open=_decimal(row, "open", index),
        high=_decimal(row, "high", index),
        low=_decimal(row, "low", index),
        close=close,
        adj_close=_decimal(row, "adjClose", index),
        volume=int(volume) if volume is not None else None,
        dividend=dividend if dividend is not None and dividend != 0 else None,
        split_ratio=split if split is not None and split != 1 else None,
    )
