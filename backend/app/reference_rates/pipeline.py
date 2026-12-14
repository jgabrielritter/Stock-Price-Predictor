"""Run-tracked rate imports, with the same outcome rules as price imports:

* ``succeeded``: every observation with a value passed the hard checks (warnings allowed).
* ``partial``: some observations were excluded by a hard check; the rest were stored.
* ``failed``: the provider failed, every value failed a hard check, or storing failed.

Rows are keyed by (series, date, source). Re-importing a date from the same source replaces that
row (a corrected file, or a revised FRED value); rows from other sources are never touched.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.version import APP_VERSION
from app.market_data.errors import MarketDataConfigurationError, MarketDataError
from app.models import DataSource, IngestionRun, ReferenceRateObservation, ValidationResult
from app.reference_rates.provider import RateObservation, RateProvider, normalize_series
from app.reference_rates.validation import RateValidationOutcome, StoredRate, validate_rates

ABANDONED_RUN_AFTER = timedelta(hours=2)
DEFAULT_REFRESH_DAYS = 5 * 366
MISSING_DETAIL_LIMIT = 25


@dataclass
class RateRunSummary:
    run_id: int
    run_type: str
    source: str
    series: str
    status: str
    rows_received: int = 0
    rows_missing: int = 0
    rows_stored: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_unchanged: int = 0
    rows_excluded: int = 0
    first_date: date | None = None
    last_date: date | None = None
    validation_warnings: int = 0
    validation_failures: int = 0
    api_requests: int = 0
    error_summary: str | None = None
    findings: list[dict[str, Any]] = field(default_factory=list)
    duration_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        data = dict(self.__dict__)
        data["first_date"] = self.first_date.isoformat() if self.first_date else None
        data["last_date"] = self.last_date.isoformat() if self.last_date else None
        data["duration_seconds"] = round(self.duration_seconds, 3)
        return data


def _now() -> datetime:
    return datetime.now(UTC)


class RatePipeline:
    def __init__(
        self, sessions: sessionmaker[Session], *, clock: Callable[[], datetime] = _now
    ) -> None:
        self._sessions = sessions
        self._clock = clock

    def import_rates(
        self,
        provider: RateProvider,
        series: str,
        *,
        run_type: str,
        start: date | None = None,
        end: date | None = None,
        trigger: str = "cli",
        parameters: dict[str, Any] | None = None,
    ) -> RateRunSummary:
        series_code = normalize_series(series)
        began = time.monotonic()
        run_id = self._start_run(
            provider.source_code,
            run_type,
            trigger,
            {
                "series": series_code,
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
                **(parameters or {}),
            },
        )
        summary = RateRunSummary(
            run_id=run_id,
            run_type=run_type,
            source=provider.source_code,
            series=series_code,
            status="running",
        )
        try:
            frame = provider.observations(series_code, start, end)
            if frame.series_code != series_code:
                raise MarketDataConfigurationError(
                    f"The provider answered for {frame.series_code}, not {series_code}."
                )
            self._store(run_id, provider.source_code, frame.observations, series_code, summary)
        except MarketDataError as exc:
            summary.status = "failed"
            summary.error_summary = str(exc)[:2000]
        except Exception as exc:
            summary.status = "failed"
            summary.error_summary = (
                f"Storing rates failed ({type(exc).__name__}); nothing from this run was stored."
            )
            self._finish(summary, provider, began)
            raise
        self._finish(summary, provider, began)
        return summary

    def default_refresh_start(self, series: str, source_code: str) -> date:
        """Refresh re-fetches the whole stored range, so a revised value replaces the stored one."""
        with self._sessions() as session:
            earliest = session.scalar(
                select(func.min(ReferenceRateObservation.obs_date))
                .join(DataSource, DataSource.id == ReferenceRateObservation.data_source_id)
                .where(
                    ReferenceRateObservation.series_code == normalize_series(series),
                    DataSource.code == source_code,
                )
            )
        return earliest or (self._clock().date() - timedelta(days=DEFAULT_REFRESH_DAYS))

    def _finish(self, summary: RateRunSummary, provider: RateProvider, began: float) -> None:
        summary.api_requests = int(getattr(provider, "requests_made", 0))
        summary.duration_seconds = time.monotonic() - began
        self._complete_run(summary)

    def _store(
        self,
        run_id: int,
        source_code: str,
        observations: list[RateObservation],
        series: str,
        summary: RateRunSummary,
    ) -> None:
        summary.rows_received = len(observations)
        retrieved_at = self._clock()
        with self._sessions.begin() as session:
            source_id = session.scalars(
                select(DataSource.id).where(DataSource.code == source_code)
            ).one()
            first = observations[0].obs_date if observations else None
            previous = self._previous(session, series, source_id, first)
            outcome = validate_rates(observations, as_of=retrieved_at.date(), previous=previous)
            self._write(session, run_id, source_id, series, outcome, summary, retrieved_at)
            for finding in outcome.findings:
                session.add(
                    ValidationResult(
                        ingestion_run_id=run_id,
                        validation_type=finding.validation_type,
                        status=finding.status,
                        affected_records=finding.affected_records,
                        message=finding.message,
                        details={"series": series, **finding.details},
                        subject_type=finding.subject_type,
                    )
                )
            summary.findings = [
                {
                    "validation_type": f.validation_type,
                    "status": f.status,
                    "message": f.message,
                    "affected_records": f.affected_records,
                }
                for f in outcome.findings
            ]
            summary.rows_missing = len(outcome.missing)
            summary.rows_excluded = len(outcome.excluded)
            summary.rows_stored = len(outcome.accepted)
            summary.validation_warnings = outcome.warnings
            summary.validation_failures = outcome.failures
            if outcome.accepted:
                summary.first_date = outcome.accepted[0][0].obs_date
                summary.last_date = outcome.accepted[-1][0].obs_date
            with_values = len(outcome.accepted) + len(outcome.excluded)
            if with_values == 0:
                summary.status = "succeeded"
            elif not outcome.accepted:
                summary.status = "failed"
                summary.error_summary = (
                    "Every rate observation failed a hard check; nothing was stored."
                )
            elif outcome.excluded:
                summary.status = "partial"
                summary.error_summary = (
                    f"{len(outcome.excluded)} of {with_values} rate observations failed a hard "
                    "check and were not stored."
                )
            else:
                summary.status = "succeeded"
            run = session.get_one(IngestionRun, run_id)
            metadata = dict(run.execution_metadata)
            metadata.update(
                {
                    "weekdays_without_value": outcome.weekdays_without_value,
                    "dates_without_value": [d.isoformat() for d in outcome.missing][
                        :MISSING_DETAIL_LIMIT
                    ],
                }
            )
            run.execution_metadata = metadata

    @staticmethod
    def _previous(
        session: Session, series: str, source_id: int, before: date | None
    ) -> StoredRate | None:
        if before is None:
            return None
        row = session.scalars(
            select(ReferenceRateObservation)
            .where(
                ReferenceRateObservation.series_code == series,
                ReferenceRateObservation.data_source_id == source_id,
                ReferenceRateObservation.obs_date < before,
            )
            .order_by(ReferenceRateObservation.obs_date.desc())
            .limit(1)
        ).first()
        return StoredRate(row.obs_date, row.value_percent) if row else None

    @staticmethod
    def _write(
        session: Session,
        run_id: int,
        source_id: int,
        series: str,
        outcome: RateValidationOutcome,
        summary: RateRunSummary,
        retrieved_at: datetime,
    ) -> None:
        if not outcome.accepted:
            return
        dates = [rate.obs_date for rate, _ in outcome.accepted]
        existing = {
            row.obs_date: row
            for row in session.scalars(
                select(ReferenceRateObservation).where(
                    ReferenceRateObservation.series_code == series,
                    ReferenceRateObservation.data_source_id == source_id,
                    ReferenceRateObservation.obs_date.between(min(dates), max(dates)),
                )
            )
        }
        for rate, status in outcome.accepted:
            row = existing.get(rate.obs_date)
            if row is None:
                session.add(
                    ReferenceRateObservation(
                        series_code=series,
                        obs_date=rate.obs_date,
                        data_source_id=source_id,
                        value_percent=rate.value_percent,
                        validation_status=status,
                        ingestion_run_id=run_id,
                        retrieved_at=retrieved_at,
                    )
                )
                summary.rows_inserted += 1
            elif row.value_percent != rate.value_percent or row.validation_status != status:
                row.value_percent = rate.value_percent
                row.validation_status = status
                row.ingestion_run_id = run_id
                row.retrieved_at = retrieved_at
                summary.rows_updated += 1
            else:
                summary.rows_unchanged += 1

    def _start_run(
        self, source_code: str, run_type: str, trigger: str, parameters: dict[str, Any]
    ) -> int:
        with self._sessions.begin() as session:
            source = session.scalars(
                select(DataSource).where(DataSource.code == source_code)
            ).first()
            if source is None:
                raise MarketDataConfigurationError(
                    f"The {source_code} data source is not registered; run 'alembic upgrade head'."
                )
            if not source.enabled:
                raise MarketDataConfigurationError(f"The {source_code} data source is disabled.")
            session.execute(
                update(IngestionRun)
                .where(
                    IngestionRun.data_source_id == source.id,
                    IngestionRun.status == "running",
                    IngestionRun.started_at < self._clock() - ABANDONED_RUN_AFTER,
                )
                .values(
                    status="failed",
                    completed_at=self._clock(),
                    error_summary="Run did not complete: the process exited before finishing.",
                )
            )
            run = IngestionRun(
                data_source_id=source.id,
                status="running",
                started_at=self._clock(),
                run_type=run_type,
                execution_metadata={
                    "trigger": trigger,
                    "app_version": APP_VERSION,
                    "parameters": parameters,
                },
            )
            session.add(run)
            session.flush()
            return run.id

    def _complete_run(self, summary: RateRunSummary) -> None:
        with self._sessions.begin() as session:
            run = session.get_one(IngestionRun, summary.run_id)
            run.status = summary.status
            run.completed_at = max(self._clock(), run.started_at)
            run.records_processed = summary.rows_received
            run.records_failed = min(summary.rows_excluded, summary.rows_received)
            run.records_skipped = summary.rows_missing
            run.validation_warnings = summary.validation_warnings
            run.validation_failures = summary.validation_failures
            run.api_requests = summary.api_requests
            run.error_summary = summary.error_summary
            metadata = dict(run.execution_metadata)
            metadata.update(
                {
                    "series": summary.series,
                    "rows_inserted": summary.rows_inserted,
                    "rows_updated": summary.rows_updated,
                    "rows_unchanged": summary.rows_unchanged,
                    "first_date": summary.first_date,
                    "last_date": summary.last_date,
                }
            )
            run.execution_metadata = json.loads(json.dumps(metadata, default=str))
