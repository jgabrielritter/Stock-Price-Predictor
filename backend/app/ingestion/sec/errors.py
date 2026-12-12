"""Typed errors raised by the SEC EDGAR client and pipeline.

Messages never include the configured User-Agent (it contains the owner's contact email).
"""

from __future__ import annotations


class SecError(Exception):
    """Base class for SEC ingestion errors."""

    retryable = False


class SecConfigurationError(SecError):
    """SEC_USER_AGENT (or another required setting) is missing or not acceptable.

    No request is made while this is raised.
    """


class SecHttpError(SecError):
    def __init__(self, message: str, *, status_code: int | None, url: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.url = url


class SecNotFoundError(SecHttpError):
    """HTTP 404: e.g. a CIK with no companyfacts (no XBRL financial data)."""


class SecAccessDeniedError(SecHttpError):
    """HTTP 403: SEC refused the request (undeclared User-Agent or rate-limit block).

    Not retried: SEC blocks clients that exceed its limits for a period, and immediate retries
    would prolong the block.
    """


class SecRateLimitedError(SecHttpError):
    """HTTP 429 after all retries were used."""

    retryable = True


class SecServerError(SecHttpError):
    """HTTP 5xx after all retries were used."""

    retryable = True


class SecClientError(SecHttpError):
    """Any other 4xx response. Permanent; not retried."""


class SecTransportError(SecHttpError):
    """Timeout or connection failure after all retries were used."""

    retryable = True


class SecInvalidResponseError(SecHttpError):
    """The response was not valid JSON, was too large, or lacked required structure."""
