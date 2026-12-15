"""FastAPI application factory. Run with: uvicorn --factory app.main:create_app"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import sessionmaker
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from app.api.openapi import install_openapi
from app.api.v1 import api_router
from app.core.config import Settings, get_settings
from app.core.errors import problem_response, register_error_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimiter
from app.core.request_context import request_id_var
from app.core.version import APP_VERSION
from app.db.session import build_engine

logger = logging.getLogger("app.request")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DOCS_URL = "/api/v1/docs"
# The API serves JSON and report files, never pages, so nothing may be framed, scripted or
# embedded from its responses. The interactive docs (development and test only) load their
# own scripts and are left without a CSP.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-site",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# Request bodies: a local instance takes CSV imports of up to 5 MiB of text (sent as JSON, so
# with some escaping); a shared deployment accepts only small report requests.
LOCAL_MAX_BODY_BYTES = 8 * 1024 * 1024
SHARED_MAX_BODY_BYTES = 64 * 1024

API_DESCRIPTION = """
FinSight API: Phase 2 SEC financial data pipeline.

Implemented: health checks, financial metric **definitions**, the data-source registry with
computed provider health and freshness, ingestion run history, and the SEC company registry:
companies, filings, normalized financial observations with full lineage to the original SEC
facts, and per-company data quality. Ingestion runs from the CLI, never over HTTP. No ratio
or metric **values** are computed yet (Phase 3). Errors use `application/problem+json`
(RFC 9457).
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    engine = build_engine(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "api starting",
            extra={
                "fields": {
                    "event": "startup",
                    "version": APP_VERSION,
                    "environment": settings.finsight_env,
                    "database_configured": engine is not None,
                }
            },
        )
        yield
        if engine is not None:
            engine.dispose()

    max_body_size = (
        LOCAL_MAX_BODY_BYTES if settings.local_features_enabled else SHARED_MAX_BODY_BYTES
    )
    app = FastAPI(
        title="FinSight API",
        version=APP_VERSION,
        description=API_DESCRIPTION,
        openapi_url="/api/v1/openapi.json",
        # The Swagger UI loads scripts from a CDN, so a shared deployment does not serve it.
        # The OpenAPI document itself stays public: it describes only what the API serves.
        docs_url=DOCS_URL if settings.local_features_enabled else None,
        redoc_url=None,
        lifespan=lifespan,
        license_info={"name": "GPL-3.0", "identifier": "GPL-3.0-only"},
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = (
        sessionmaker(bind=engine, expire_on_commit=False) if engine is not None else None
    )

    register_error_handlers(app)
    # Innermost, so that its plain-text 413 passes through conditional_get below and becomes a
    # problem response with the usual headers. (FastAPI's own max_body_size wraps the whole app
    # and rewrites every response to such a request as plain text.)
    app.add_middleware(RequestBodyLimitMiddleware, max_body_size=max_body_size)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # Writes exist only for the local-only portfolio and price-import features; a shared
        # deployment stays read-only to browsers.
        allow_methods=["GET", "POST", "PATCH", "DELETE"]
        if settings.local_features_enabled
        else ["GET"],
        allow_headers=["Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def conditional_get(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """JSON reads carry an ETag of their body and are revalidated on every use, so a
        repeat read of unchanged data is a 304 without a body. Errors are never stored."""
        response = await call_next(request)
        if response.status_code == 413:
            response = problem_response(
                request,
                status=413,
                slug="content-too-large",
                title="Request body too large",
                detail=f"This deployment accepts request bodies of at most "
                f"{max_body_size // 1024} KiB.",
            )
        if response.status_code >= 400 or request.url.path.startswith("/api/v1/health"):
            response.headers.setdefault("Cache-Control", "no-store")
            return response
        media_type = response.headers.get("content-type", "").split(";")[0]
        if (
            request.method != "GET"
            or response.status_code != 200
            or media_type != ("application/json")
        ):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[attr-defined]
        etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        headers = {k: v for k, v in response.headers.items() if k not in ("content-length", "etag")}
        headers["ETag"] = etag
        headers.setdefault("Cache-Control", "no-cache")
        requested = {tag.strip() for tag in request.headers.get("if-none-match", "").split(",")}
        if etag in requested or "*" in requested:
            headers.pop("content-type", None)
            return Response(status_code=304, headers=headers)
        return Response(content=body, status_code=200, headers=headers)

    # Shared deployments only: a local instance has one user. Health checks are not counted.
    shared = not settings.local_features_enabled
    general = RateLimiter(settings.rate_limit_per_minute, 60)
    reports = RateLimiter(settings.report_rate_limit_per_hour, 3600)

    @app.middleware("http")
    async def rate_limit(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if shared and path.startswith("/api/v1/") and not path.startswith("/api/v1/health"):
            client = request.client.host if request.client else "unknown"
            retry_after = general.hit(client) if general.limit else None
            if (
                retry_after is None
                and reports.limit
                and request.method == "POST"
                and (path == "/api/v1/reports")
            ):
                retry_after = reports.hit(client)
            if retry_after is not None:
                response = problem_response(
                    request,
                    status=429,
                    slug="rate-limited",
                    title="Too many requests",
                    detail=f"This deployment limits requests per client. Retry in "
                    f"{retry_after} seconds.",
                )
                response.headers["Retry-After"] = str(retry_after)
                response.headers["Cache-Control"] = "no-store"
                return response
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path != DOCS_URL:
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        return response

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            logger.info(
                "request",
                extra={
                    "fields": {
                        "event": "request",
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": status_code,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    }
                },
            )

    app.include_router(api_router)
    install_openapi(app)
    return app
