"""Typed market-data errors.

A provider failure is always one of these, never an empty price frame. Messages never include
API keys or request headers.
"""

from __future__ import annotations


class MarketDataError(Exception):
    """Base class for market-data errors."""

    retryable = False


class MarketDataConfigurationError(MarketDataError):
    """A required setting (MARKET_DATA_PROVIDER, TIINGO_API_KEY) is missing. No request is made."""


class PriceFileError(MarketDataError):
    """A price CSV file is malformed. Nothing from the file is stored."""

    def __init__(self, problems: list[str]) -> None:
        shown = problems[:20]
        more = len(problems) - len(shown)
        summary = "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
        super().__init__(f"The price file was rejected: {summary}")
        self.problems = problems


class ProviderHttpError(MarketDataError):
    def __init__(self, message: str, *, status_code: int | None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ProviderAuthError(ProviderHttpError):
    """401/403: the key is missing, wrong, or not entitled to the dataset. Not retried."""


class ProviderRateLimitError(ProviderHttpError):
    """429 after the allowed retries: the provider's quota is used up."""

    retryable = True


class ProviderNotFoundError(ProviderHttpError):
    """404: the provider does not know the symbol."""


class ProviderServerError(ProviderHttpError):
    """5xx after the allowed retries."""

    retryable = True


class ProviderTransportError(ProviderHttpError):
    """Timeout or connection failure after the allowed retries (includes a blocked host)."""

    retryable = True


class ProviderResponseError(ProviderHttpError):
    """The provider answered, but the response cannot be used (bad JSON, missing fields,
    unknown currency). Nothing from it is stored."""
