"""Ingestion run history. Read-only: runs are only ever written by ingestion jobs (the CLI)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import NotFoundError
from app.models import DataSource, IngestionRun
from app.schemas.pipeline import (
    IngestionRunDetail,
    IngestionRunOut,
    IngestionRunPage,
    RunStatus,
    ValidationResultOut,
)


def _run_out(run: IngestionRun) -> IngestionRunOut:
    return IngestionRunOut(
        id=run.id,
        data_source_id=run.data_source_id,
        data_source_code=run.data_source.code,
        status=run.status,
        started_at=run.started_at,
        completed_at=run.completed_at,
        records_processed=run.records_processed,
        records_failed=run.records_failed,
        error_summary=run.error_summary,
        execution_metadata=run.execution_metadata,
        run_type=run.run_type,
        duration_seconds=(
            round((run.completed_at - run.started_at).total_seconds(), 3)
            if run.completed_at
            else None
        ),
        companies_processed=run.companies_processed,
        companies_failed=run.companies_failed,
        filings_processed=run.filings_processed,
        raw_facts_retrieved=run.raw_facts_retrieved,
        raw_facts_inserted=run.raw_facts_inserted,
        normalized_facts_created=run.normalized_facts_created,
        records_skipped=run.records_skipped,
        validation_warnings=run.validation_warnings,
        validation_failures=run.validation_failures,
        api_requests=run.api_requests,
    )


def list_runs(
    session: Session,
    *,
    data_source: str | None,
    status: RunStatus | None,
    page: int,
    page_size: int,
) -> IngestionRunPage:
    query = select(IngestionRun)
    if data_source is not None:
        source_id = session.scalar(select(DataSource.id).where(DataSource.code == data_source))
        if source_id is None:
            raise NotFoundError(f"No data source is registered with code '{data_source}'.")
        query = query.where(IngestionRun.data_source_id == source_id)
    if status is not None:
        query = query.where(IngestionRun.status == status)

    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    runs = session.scalars(
        query.options(selectinload(IngestionRun.data_source))
        .order_by(IngestionRun.started_at.desc(), IngestionRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return IngestionRunPage(
        page=page, page_size=page_size, total=total, items=[_run_out(run) for run in runs]
    )


def get_run(session: Session, run_id: int) -> IngestionRunDetail:
    run = session.scalars(
        select(IngestionRun)
        .where(IngestionRun.id == run_id)
        .options(
            selectinload(IngestionRun.data_source), selectinload(IngestionRun.validation_results)
        )
    ).first()
    if run is None:
        raise NotFoundError(f"Ingestion run {run_id} does not exist.")
    return IngestionRunDetail(
        **_run_out(run).model_dump(),
        validation_results=[
            ValidationResultOut(
                id=result.id,
                validation_type=result.validation_type,
                status=result.status,
                affected_records=result.affected_records,
                message=result.message,
                details=result.details,
                created_at=result.created_at,
                cik=result.cik,
                subject_type=result.subject_type,
            )
            for result in run.validation_results
        ],
    )
