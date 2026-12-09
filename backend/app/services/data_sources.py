"""Registered data sources and their computed status."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ingestion import IMPLEMENTED_INGESTION
from app.models import DataSource, IngestionRun
from app.schemas.data_sources import DataSourceOut, DataSourceStatus, LastRun


def _latest_run(session: Session, source_id: int, status: str | None = None) -> IngestionRun | None:
    query = select(IngestionRun).where(IngestionRun.data_source_id == source_id)
    if status is not None:
        query = query.where(IngestionRun.status == status)
    return session.scalars(query.order_by(IngestionRun.started_at.desc()).limit(1)).first()


def _status(session: Session, source: DataSource, settings: Settings) -> DataSourceStatus:
    required = {str(name) for name in source.configuration.get("required_settings", [])}
    messages = [
        f"{issue.setting}: {issue.message}"
        for issue in settings.configuration_issues()
        if issue.setting in required
    ]
    if source.code not in IMPLEMENTED_INGESTION:
        ingestion = "not_implemented"
    elif not source.enabled:
        ingestion = "disabled"
    else:
        ingestion = "ready"
    last_run = _latest_run(session, source.id)
    last_success = _latest_run(session, source.id, status="succeeded")
    return DataSourceStatus(
        ingestion=ingestion,
        configuration="incomplete" if messages else "complete",
        configuration_messages=messages,
        data_available=last_success is not None,
        last_run=(
            LastRun(
                id=last_run.id,
                status=last_run.status,
                started_at=last_run.started_at,
                completed_at=last_run.completed_at,
            )
            if last_run
            else None
        ),
        last_successful_run_at=last_success.completed_at if last_success else None,
    )


def list_data_sources(session: Session, settings: Settings) -> list[DataSourceOut]:
    sources = session.scalars(select(DataSource).order_by(DataSource.id)).all()
    return [
        DataSourceOut(
            id=source.id,
            code=source.code,
            provider=source.provider,
            source_name=source.source_name,
            source_type=source.source_type,
            enabled=source.enabled,
            configuration=source.configuration,
            created_at=source.created_at,
            updated_at=source.updated_at,
            status=_status(session, source, settings),
        )
        for source in sources
    ]
