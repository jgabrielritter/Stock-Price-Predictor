"""FastAPI application factory. Run with: uvicorn --factory app.main:create_app"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import sessionmaker

from app.api.openapi import install_openapi
from app.api.v1 import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.request_context import request_id_var
from app.core.version import APP_VERSION
from app.db.session import build_engine

logger = logging.getLogger("app.request")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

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

    app = FastAPI(
        title="FinSight API",
        version=APP_VERSION,
        description=API_DESCRIPTION,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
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
