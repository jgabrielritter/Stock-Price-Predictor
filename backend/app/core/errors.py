"""Domain errors and RFC 9457 problem+json error handling."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import request_id_var

logger = logging.getLogger("app.errors")

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_PREFIX = "urn:finsight:problem:"


class FinSightError(Exception):
    status_code = 500
    slug = "internal-error"
    title = "Internal server error"

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail or self.title)
        self.detail = detail


class NotFoundError(FinSightError):
    status_code = 404
    slug = "not-found"
    title = "Resource not found"


class InvalidRequestError(FinSightError):
    """A request that passed schema validation but names something that does not exist,
    such as an unknown metric id in a comma-separated list."""

    status_code = 422
    slug = "validation-error"
    title = "Request validation failed"


class ConflictError(FinSightError):
    status_code = 409
    slug = "conflict"
    title = "Conflicts with the current state"


class LedgerConflictError(FinSightError):
    """A transaction (or voiding one) would leave the ledger impossible to replay, such as a
    sale of more shares than are held on that date."""

    status_code = 422
    slug = "ledger-conflict"
    title = "The ledger would become inconsistent"


class PriceFileRejectedError(FinSightError):
    status_code = 422
    slug = "price-file-rejected"
    title = "The price file was rejected"

    def __init__(self, detail: str, problems: list[str]) -> None:
        super().__init__(detail)
        self.problems = problems


class RateFileRejectedError(PriceFileRejectedError):
    slug = "rate-file-rejected"
    title = "The rate file was rejected"


class LocalOnlyFeatureError(FinSightError):
    """Portfolios, raw prices, rates and risk have no login yet, so they are served only when
    FINSIGHT_ENV is development or test (docs/ARCHITECTURE.md §13)."""

    status_code = 403
    slug = "local-only-feature"
    title = "Available only in a local development environment"


class DatabaseNotConfiguredError(FinSightError):
    status_code = 503
    slug = "database-not-configured"
    title = "Database not configured"


class DatabaseUnavailableError(FinSightError):
    status_code = 503
    slug = "database-unavailable"
    title = "Database unavailable"


_HTTP_SLUGS = {404: "not-found", 405: "method-not-allowed"}


def problem_response(
    request: Request,
    *,
    status: int,
    slug: str,
    title: str,
    detail: str | None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    request_id = request_id_var.get()
    body: dict[str, Any] = {
        "type": PROBLEM_TYPE_PREFIX + slug,
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "request_id": request_id,
    }
    if extra:
        body.update(extra)
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


async def _finsight_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, FinSightError)
    extra = {"problems": exc.problems} if isinstance(exc, PriceFileRejectedError) else None
    return problem_response(
        request,
        status=exc.status_code,
        slug=exc.slug,
        title=exc.title,
        detail=exc.detail,
        extra=extra,
    )


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    slug = _HTTP_SLUGS.get(exc.status_code, "http-error")
    title = "Resource not found" if exc.status_code == 404 else str(exc.detail)
    detail = None if exc.status_code == 404 else str(exc.detail)
    return problem_response(request, status=exc.status_code, slug=slug, title=title, detail=detail)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Report location, message and type only; never echo the submitted input back.
    errors = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in exc.errors()
    ]
    return problem_response(
        request,
        status=422,
        slug="validation-error",
        title="Request validation failed",
        detail="One or more request parameters are invalid.",
        extra={"errors": errors},
    )


async def _database_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "database error",
        exc_info=exc,
        extra={"fields": {"event": "database_error", "error_class": type(exc).__name__}},
    )
    return problem_response(
        request,
        status=503,
        slug=DatabaseUnavailableError.slug,
        title=DatabaseUnavailableError.title,
        detail="The database could not be reached or rejected the request.",
    )


async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled error", exc_info=exc, extra={"fields": {"event": "unhandled_error"}})
    return problem_response(
        request,
        status=500,
        slug="internal-error",
        title="Internal server error",
        detail="An unexpected error occurred. Quote the request_id when reporting it.",
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(FinSightError, _finsight_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(DBAPIError, _database_error)
    app.add_exception_handler(Exception, _unhandled_error)
