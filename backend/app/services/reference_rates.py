"""Stored reference rates, the one-source-per-series rule, and CSV rate import."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import InvalidRequestError, RateFileRejectedError
from app.models import DataSource, ReferenceRateObservation
from app.reference_rates import csv_rates
from app.reference_rates.errors import RateFileError
from app.reference_rates.pipeline import RatePipeline
from app.reference_rates.provider import DEFAULT_SERIES
from app.schemas.market import FindingOut
from app.schemas.risk import (
    RateImportRequest,
    RateImportResult,
    RateSeriesCoverage,
    RateSeriesList,
    RateSourceRef,
)

RISK_FREE_SERIES = DEFAULT_SERIES


def rate_source_ref(source: DataSource) -> RateSourceRef:
    config: dict[str, Any] = source.configuration
    return RateSourceRef(
        code=source.code,
        source_name=source.source_name,
        user_provided=bool(config.get("user_provided", False)),
        attribution=config.get("attribution"),
    )


@dataclass(frozen=True)
class _Row:
    series: str
    source: DataSource
    observations: int
    first: date
    last: date
    warnings: int


def _coverage(session: Session, series: str | None = None) -> list[_Row]:
    query = select(
        ReferenceRateObservation.series_code,
        ReferenceRateObservation.data_source_id,
        func.count(),
        func.min(ReferenceRateObservation.obs_date),
        func.max(ReferenceRateObservation.obs_date),
        func.sum(case((ReferenceRateObservation.validation_status == "warning", 1), else_=0)),
    ).group_by(ReferenceRateObservation.series_code, ReferenceRateObservation.data_source_id)
    if series is not None:
        query = query.where(ReferenceRateObservation.series_code == series)
    sources = {s.id: s for s in session.scalars(select(DataSource))}
    return [
        _Row(code, sources[source_id], count, first, last, int(warnings or 0))
        for code, source_id, count, first, last, warnings in session.execute(query)
    ]


def _chosen(rows: list[_Row]) -> _Row | None:
    """The source with the most recent observation; ties go to the earlier-registered source."""
    return min(rows, key=lambda r: (-r.last.toordinal(), r.source.id)) if rows else None


def list_rates(session: Session) -> RateSeriesList:
    rows = _coverage(session)
    chosen: dict[str, _Row] = {}
    for series in {r.series for r in rows}:
        best = _chosen([r for r in rows if r.series == series])
        if best is not None:
            chosen[series] = best
    items = []
    for row in sorted(rows, key=lambda r: (r.series, r.source.id)):
        latest = session.get_one(ReferenceRateObservation, (row.series, row.last, row.source.id))
        items.append(
            RateSeriesCoverage(
                series_code=row.series,
                source=rate_source_ref(row.source),
                observations=row.observations,
                first_date=row.first,
                last_date=row.last,
                latest_value_percent=latest.value_percent,
                warnings=row.warnings,
                used_for_risk=chosen[row.series] is row,
            )
        )
    return RateSeriesList(risk_free_series=RISK_FREE_SERIES, items=items)


@dataclass(frozen=True)
class RiskFreeSeries:
    source: RateSourceRef
    points: list[tuple[date, Decimal]]


def risk_free_series(session: Session, series: str = RISK_FREE_SERIES) -> RiskFreeSeries | None:
    chosen = _chosen(_coverage(session, series))
    if chosen is None:
        return None
    rows = session.execute(
        select(ReferenceRateObservation.obs_date, ReferenceRateObservation.value_percent)
        .where(
            ReferenceRateObservation.series_code == series,
            ReferenceRateObservation.data_source_id == chosen.source.id,
        )
        .order_by(ReferenceRateObservation.obs_date)
    ).all()
    return RiskFreeSeries(rate_source_ref(chosen.source), [(r[0], r[1]) for r in rows])


def import_csv(factory: sessionmaker[Session], request: RateImportRequest) -> RateImportResult:
    content = request.csv.encode("utf-8")
    try:
        frame = csv_rates.parse_rate_csv(content, request.series)
    except RateFileError as exc:
        raise RateFileRejectedError(
            f"{len(exc.problems)} problem(s) found; nothing was stored.", exc.problems
        ) from None
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None
    summary = RatePipeline(factory).import_rates(
        csv_rates.CsvRateProvider(frame),
        frame.series_code,
        run_type="rate_import",
        trigger="api",
        parameters={
            "file_name": (request.file_name or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1] or None,
            "file_sha256": hashlib.sha256(content).hexdigest(),
            "file_bytes": len(content),
        },
    )
    return RateImportResult(
        run_id=summary.run_id,
        status=summary.status,
        source=summary.source,
        series=summary.series,
        rows_received=summary.rows_received,
        rows_missing=summary.rows_missing,
        rows_stored=summary.rows_stored,
        rows_inserted=summary.rows_inserted,
        rows_updated=summary.rows_updated,
        rows_unchanged=summary.rows_unchanged,
        rows_excluded=summary.rows_excluded,
        first_date=summary.first_date,
        last_date=summary.last_date,
        validation_warnings=summary.validation_warnings,
        validation_failures=summary.validation_failures,
        error_summary=summary.error_summary,
        findings=[FindingOut(**f) for f in summary.findings],
    )
