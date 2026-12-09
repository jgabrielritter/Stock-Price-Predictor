"""Health checks. API liveness and database health are reported separately on purpose."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.config import Settings
from app.core.version import APP_VERSION, METHODOLOGY_VERSION, SERVICE_NAME
from app.db.migrations import migration_state
from app.schemas.health import (
    ApiHealth,
    ConfigurationIssueOut,
    ConfigurationStatus,
    DatabaseConnectivity,
    DatabaseHealth,
    MigrationStatus,
)

logger = logging.getLogger("app.health")

API_SCOPE_NOTE = (
    "This reports that the API process is running. It does not mean the database is reachable "
    "or that any financial data is available; see /api/v1/health/database and "
    "/api/v1/data-sources."
)


def configuration_status(settings: Settings) -> ConfigurationStatus:
    issues = [
        ConfigurationIssueOut(
            setting=issue.setting,
            severity=issue.severity,
            message=issue.message,
            required_for=issue.required_for,
        )
        for issue in settings.configuration_issues()
    ]
    return ConfigurationStatus(status="incomplete" if issues else "complete", issues=issues)


def api_health(settings: Settings) -> ApiHealth:
    return ApiHealth(
        status="ok",
        service=SERVICE_NAME,
        version=APP_VERSION,
        methodology_version=METHODOLOGY_VERSION,
        environment=settings.finsight_env,
        build_sha=settings.finsight_build_sha,
        checked_at=datetime.now(UTC),
        configuration=configuration_status(settings),
        scope_note=API_SCOPE_NOTE,
    )


def database_health(engine: Engine | None) -> DatabaseHealth:
    checked_at = datetime.now(UTC)
    if engine is None:
        return DatabaseHealth(
            status="not_configured",
            detail="DATABASE_URL is not set, so the API has no database to connect to.",
            checked_at=checked_at,
            database=DatabaseConnectivity(
                configured=False, reachable=None, latency_ms=None, server_version=None, error=None
            ),
            migrations=MigrationStatus(current_revision=None, head_revision=None, up_to_date=None),
        )

    started = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            latency_ms = round((time.perf_counter() - started) * 1000, 1)
            server_version = connection.execute(text("SHOW server_version")).scalar_one()
            state = migration_state(connection)
    except (DBAPIError, SQLAlchemyError) as exc:
        error_class = type(getattr(exc, "orig", None) or exc).__name__
        logger.warning(
            "database health check failed",
            extra={"fields": {"event": "database_unavailable", "error_class": error_class}},
        )
        return DatabaseHealth(
            status="unavailable",
            detail="The database could not be reached.",
            checked_at=checked_at,
            database=DatabaseConnectivity(
                configured=True,
                reachable=False,
                latency_ms=None,
                server_version=None,
                error=error_class,
            ),
            migrations=MigrationStatus(current_revision=None, head_revision=None, up_to_date=None),
        )

    connectivity = DatabaseConnectivity(
        configured=True,
        reachable=True,
        latency_ms=latency_ms,
        server_version=str(server_version),
        error=None,
    )
    migrations = MigrationStatus(
        current_revision=state.current, head_revision=state.head, up_to_date=state.up_to_date
    )
    if not state.known_revision:
        status, detail = (
            "schema_mismatch",
            "The database is at a migration revision this build does not recognise.",
        )
    elif state.current is None:
        status, detail = "migrations_pending", "No migrations have been applied to this database."
    elif not state.up_to_date:
        status, detail = "migrations_pending", "The database schema is behind the latest migration."
    else:
        status, detail = "healthy", "Connected, and the schema is at the latest migration."
    return DatabaseHealth(
        status=status,
        detail=detail,
        checked_at=checked_at,
        database=connectivity,
        migrations=migrations,
    )
