"""Registered data sources and their computed status.

Nothing here is stored as a flag: ingestion availability comes from the code, configuration
from settings, health from the latest completed run, and counts and freshness from the data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ingestion import IMPLEMENTED_INGESTION
from app.models import (
    Company,
    DataSource,
    IngestionRun,
    MarketPrice,
    NormalizedFact,
    ReferenceRateObservation,
    SecFiling,
    SecRawFact,
    SecSourceDocument,
    SecTickerMapEntry,
    ValidationResult,
)
from app.reference.sec_mappings import NORMALIZATION_VERSION
from app.schemas.data_sources import (
    DataSourceOut,
    DataSourceStatus,
    LastRun,
    OpenValidationIssues,
    PriceCounts,
    RateCounts,
    RecordCounts,
    RunError,
    SourceFreshness,
)

RECENT_ERRORS = 5


def _latest_run(
    session: Session, source_id: int, statuses: tuple[str, ...] | None = None
) -> IngestionRun | None:
    query = select(IngestionRun).where(IngestionRun.data_source_id == source_id)
    if statuses is not None:
        query = query.where(IngestionRun.status.in_(statuses))
    return session.scalars(
        query.order_by(IngestionRun.started_at.desc(), IngestionRun.id.desc()).limit(1)
    ).first()


def _count(session: Session, model: type[object]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def _health(run: IngestionRun | None) -> tuple[str, str]:
    if run is None:
        return "unknown", "No ingestion run has completed, so provider health is unknown."
    if run.status == "succeeded":
        return "ok", f"The latest completed run ({run.id}) succeeded."
    if run.status == "partial":
        return "degraded", f"The latest completed run ({run.id}) only partially succeeded."
    return "failing", f"The latest completed run ({run.id}) failed."


def _sec_details(
    session: Session, settings: Settings
) -> tuple[RecordCounts, OpenValidationIssues, SourceFreshness, datetime | None, bool]:
    counts = RecordCounts(
        companies=_count(session, Company),
        filings=_count(session, SecFiling),
        raw_facts=_count(session, SecRawFact),
        normalized_facts=session.scalar(
            select(func.count())
            .select_from(NormalizedFact)
            .where(NormalizedFact.normalization_version == NORMALIZATION_VERSION)
        )
        or 0,
        ticker_map_entries=_count(session, SecTickerMapEntry),
    )
    # Open issues: results from each company's most recent run.
    rows = session.execute(
        select(ValidationResult.status, func.count())
        .join(
            Company,
            and_(
                Company.cik == ValidationResult.cik,
                Company.last_ingestion_run_id == ValidationResult.ingestion_run_id,
            ),
        )
        .where(ValidationResult.status.in_(("warning", "failed")))
        .group_by(ValidationResult.status)
    )
    issue_counts = {"warning": 0, "failed": 0}
    for status, count in rows:
        issue_counts[status] = count
    affected = (
        session.scalar(
            select(func.count(func.distinct(Company.cik)))
            .join(
                ValidationResult,
                and_(
                    Company.cik == ValidationResult.cik,
                    Company.last_ingestion_run_id == ValidationResult.ingestion_run_id,
                ),
            )
            .where(ValidationResult.status.in_(("warning", "failed")))
        )
        or 0
    )
    cutoff = datetime.now(UTC) - timedelta(days=settings.sec_facts_max_age_days)
    oldest, newest, latest_period = session.execute(
        select(
            func.min(Company.facts_retrieved_at),
            func.max(Company.facts_retrieved_at),
            func.max(Company.latest_period_end),
        )
    ).one()
    stale = (
        session.scalar(
            select(func.count()).select_from(Company).where(Company.facts_retrieved_at < cutoff)
        )
        or 0
    )
    without_facts = (
        session.scalar(
            select(func.count()).select_from(Company).where(Company.facts_retrieved_at.is_(None))
        )
        or 0
    )
    last_document = session.scalar(select(func.max(SecSourceDocument.last_retrieved_at)))
    return (
        counts,
        OpenValidationIssues(
            warning=issue_counts["warning"],
            failed=issue_counts["failed"],
            companies_affected=affected,
        ),
        SourceFreshness(
            latest_period_end=latest_period,
            oldest_facts_retrieved_at=oldest,
            newest_facts_retrieved_at=newest,
            stale_companies=stale,
            companies_without_facts=without_facts,
            max_age_days=settings.sec_facts_max_age_days,
        ),
        last_document,
        counts.raw_facts > 0,
    )


def _price_counts(session: Session, source_id: int) -> PriceCounts:
    securities, prices, first, last, warnings = session.execute(
        select(
            func.count(func.distinct(MarketPrice.security_id)),
            func.count(),
            func.min(MarketPrice.price_date),
            func.max(MarketPrice.price_date),
            func.sum(case((MarketPrice.validation_status == "warning", 1), else_=0)),
        ).where(MarketPrice.data_source_id == source_id)
    ).one()
    return PriceCounts(
        securities=securities,
        prices=prices,
        first_date=first,
        last_date=last,
        warning_rows=int(warnings or 0),
    )


def _rate_counts(session: Session, source_id: int) -> RateCounts:
    observations, first, last, warnings = session.execute(
        select(
            func.count(),
            func.min(ReferenceRateObservation.obs_date),
            func.max(ReferenceRateObservation.obs_date),
            func.sum(case((ReferenceRateObservation.validation_status == "warning", 1), else_=0)),
        ).where(ReferenceRateObservation.data_source_id == source_id)
    ).one()
    series = session.scalars(
        select(ReferenceRateObservation.series_code)
        .where(ReferenceRateObservation.data_source_id == source_id)
        .distinct()
        .order_by(ReferenceRateObservation.series_code)
    ).all()
    return RateCounts(
        series=list(series),
        observations=observations,
        first_date=first,
        last_date=last,
        warning_rows=int(warnings or 0),
    )


def _status(session: Session, source: DataSource, settings: Settings) -> DataSourceStatus:
    required = {str(name) for name in source.configuration.get("required_settings", [])}
    issues = {i.setting: i for i in settings.configuration_issues()}
    for issue in [*settings.market_data_issues(), *settings.reference_rate_issues()]:
        issues.setdefault(issue.setting, issue)
    messages = [
        f"{issue.setting}: {issue.message}"
        for issue in issues.values()
        if issue.setting in required
    ]
    if source.code not in IMPLEMENTED_INGESTION:
        ingestion = "not_implemented"
    elif not source.enabled:
        ingestion = "disabled"
    else:
        ingestion = "ready"
    last_run = _latest_run(session, source.id)
    last_success = _latest_run(session, source.id, ("succeeded",))
    last_completed = _latest_run(session, source.id, ("succeeded", "partial", "failed"))
    last_attempt = session.scalars(
        select(IngestionRun)
        .where(
            IngestionRun.data_source_id == source.id,
            or_(IngestionRun.api_requests > 0, IngestionRun.status == "running"),
        )
        .order_by(IngestionRun.started_at.desc())
        .limit(1)
    ).first()
    errors = session.scalars(
        select(IngestionRun)
        .where(
            IngestionRun.data_source_id == source.id,
            IngestionRun.status.in_(("partial", "failed")),
            IngestionRun.error_summary.is_not(None),
        )
        .order_by(IngestionRun.started_at.desc())
        .limit(RECENT_ERRORS)
    ).all()
    health, reason = _health(last_completed)

    counts = open_issues = freshness = None
    last_retrieval = None
    has_data = False
    price_counts = None
    rate_counts = None
    if source.code == "sec_edgar":
        counts, open_issues, freshness, last_retrieval, has_data = _sec_details(session, settings)
    elif source.source_type == "market_prices":
        price_counts = _price_counts(session, source.id)
        has_data = price_counts.prices > 0
    elif source.source_type == "reference_rates":
        rate_counts = _rate_counts(session, source.id)
        has_data = rate_counts.observations > 0
    return DataSourceStatus(
        ingestion=ingestion,
        configuration="incomplete" if messages else "complete",
        configuration_messages=messages,
        data_available=last_success is not None or has_data,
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
        retrieval_health=health,
        retrieval_health_reason=reason,
        last_attempted_retrieval_at=last_attempt.started_at if last_attempt else None,
        last_successful_retrieval_at=last_retrieval,
        record_counts=counts,
        open_validation_issues=open_issues,
        freshness=freshness,
        price_counts=price_counts,
        rate_counts=rate_counts,
        recent_errors=[
            RunError(
                run_id=run.id,
                status=run.status,
                completed_at=run.completed_at,
                error_summary=run.error_summary or "",
            )
            for run in errors
        ],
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
