"""Generate, store and serve reports (Phase 7).

Generation is synchronous: a report is built from the same service calls as the API, rendered,
hashed and stored in one request. Reports are small (tens to hundreds of kilobytes), so no job
queue is needed; ``MAX_REPORT_BYTES`` bounds them.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.core.config import Settings
from app.core.errors import InvalidRequestError, LocalOnlyFeatureError, NotFoundError
from app.models.portfolio import Portfolio
from app.models.report import GeneratedReport
from app.reports.builders import build
from app.reports.document import ReportDocument
from app.reports.policy import load_policy
from app.reports.render_csv import render_csv
from app.reports.render_pdf import render_pdf
from app.reports.render_xlsx import render_xlsx
from app.schemas.reports import (
    PortfolioParams,
    PortfolioRiskParams,
    ReportCatalog,
    ReportCreate,
    ReportFormat,
    ReportList,
    ReportOut,
    ReportParams,
    ReportType,
    ReportTypeInfo,
)

GENERATOR_VERSION = "reports-1"
MAX_REPORT_BYTES = 10 * 1024 * 1024
LIST_LIMIT = 500

LOCAL_ONLY: frozenset[str] = frozenset({"portfolio", "security_risk", "portfolio_risk", "forecast"})
MEDIA_TYPES: dict[ReportFormat, str] = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
RENDERERS: dict[ReportFormat, Callable[[ReportDocument], bytes]] = {
    "csv": render_csv,
    "xlsx": render_xlsx,
    "pdf": render_pdf,
}
FORMATS: list[ReportFormat] = ["csv", "xlsx", "pdf"]
TYPES: tuple[tuple[ReportType, str, str], ...] = (
    (
        "company_summary",
        "Company summary",
        "Income statement, balance sheet, cash flow and ratios for the latest periods, with the "
        "filings behind them.",
    ),
    (
        "comparison",
        "Comparison",
        "Ratios and amounts for two to six companies in one fiscal period, with alignment "
        "warnings.",
    ),
    (
        "portfolio",
        "Portfolio",
        "Holdings, totals, performance against the benchmark and the full transaction ledger.",
    ),
    (
        "security_risk",
        "Security risk",
        "Volatility, drawdown, Sharpe ratio, beta, correlation and downside for one security.",
    ),
    (
        "portfolio_risk",
        "Portfolio risk",
        "Risk measures, holding and sector concentration and weights for one portfolio.",
    ),
    (
        "forecast",
        "Forecast",
        "A stored forecast run: forecasts and intervals, baseline evaluation, scenarios, "
        "sensitivity, realized values and backtest records.",
    ),
)
EXPORT_POLICY = (
    "Exports include raw values from SEC EDGAR and from your own CSV imports (labelled "
    "user-provided). Raw values from licensed providers that forbid redistribution (Tiingo "
    "prices, FRED rates) are left out, and the report says which; figures derived from them "
    "are included with attribution."
)
_UNSAFE = re.compile(r"[^A-Za-z0-9]+")


def catalog() -> ReportCatalog:
    return ReportCatalog(
        types=[
            ReportTypeInfo(
                type=t, label=label, description=text, local_only=t in LOCAL_ONLY, formats=FORMATS
            )
            for t, label, text in TYPES
        ],
        export_policy=EXPORT_POLICY,
    )


def is_local_only(report_type: str) -> bool:
    return report_type in LOCAL_ONLY


def _refuse(settings: Settings) -> LocalOnlyFeatureError:
    return LocalOnlyFeatureError(
        "Portfolio, risk and forecast reports are served only when FINSIGHT_ENV is "
        "development or test, because FinSight has no login yet (demo portfolios excepted). "
        f"This instance runs with FINSIGHT_ENV={settings.finsight_env}."
    )


def _is_demo_subject(session: Session, params: ReportParams) -> bool:
    if isinstance(params, PortfolioParams | PortfolioRiskParams):
        return bool(
            session.scalar(select(Portfolio.is_demo).where(Portfolio.id == params.portfolio_id))
        )
    return False


def _local_only(session: Session, params: ReportParams) -> bool:
    """Whether a new report must be kept local only. A report on a demo portfolio is not: a
    shared deployment serves demo portfolios read-only, and the report contains nothing more."""
    return is_local_only(params.type) and not _is_demo_subject(session, params)


def _require_access(settings: Settings, local_only: bool) -> None:
    if local_only and not settings.local_features_enabled:
        raise _refuse(settings)


def _file_name(doc: ReportDocument, file_format: str) -> str:
    stem = _UNSAFE.sub("-", doc.title).strip("-").lower()[:80] or "report"
    return f"finsight-{stem}-{doc.generated_at:%Y%m%d-%H%M%S}.{file_format}"


def _out(report: GeneratedReport) -> ReportOut:
    return ReportOut(
        id=report.id,
        report_type=report.report_type,
        title=report.title,
        subject=report.subject,
        file_format=report.file_format,
        media_type=report.media_type,
        file_name=report.file_name,
        size_bytes=report.size_bytes,
        sha256=report.sha256,
        params=report.params,
        data_as_of=report.data_as_of,
        methodology_version=report.methodology_version,
        generator_version=report.generator_version,
        local_only=report.local_only,
        notices=list(report.notices),
        created_at=report.created_at,
        download_path=f"/api/v1/reports/{report.id}/download",
    )


def create_report(
    session: Session,
    settings: Settings,
    body: ReportCreate,
    now: datetime | None = None,
) -> ReportOut:
    report_type = body.params.type
    local_only = _local_only(session, body.params)
    _require_access(settings, local_only)
    generated_at = (now or datetime.now(UTC)).replace(microsecond=0)
    policy = load_policy(session)
    doc = build(session, settings, body.params, policy, generated_at)
    content = RENDERERS[body.format](doc)
    if len(content) > MAX_REPORT_BYTES:
        raise InvalidRequestError(
            f"The report is {len(content):,} bytes, over the {MAX_REPORT_BYTES:,}-byte limit. "
            "Ask for fewer periods or a shorter window."
        )
    if not settings.local_features_enabled and settings.report_retention_days:
        prune_reports(session, settings.report_retention_days, generated_at)
    report = GeneratedReport(
        report_type=report_type,
        title=doc.title,
        subject=doc.subtitle,
        file_format=body.format,
        media_type=MEDIA_TYPES[body.format],
        file_name=_file_name(doc, body.format),
        content=content,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        params=body.params.model_dump(mode="json"),
        data_as_of=doc.data_as_of,
        methodology_version=doc.methodology_version,
        generator_version=GENERATOR_VERSION,
        local_only=local_only,
        notices=doc.notices,
        created_at=generated_at,
    )
    session.add(report)
    try:
        session.commit()
    except IntegrityError:  # pragma: no cover - the checks mirror what is computed above
        session.rollback()
        raise
    session.refresh(report)
    return _out(report)


def prune_reports(session: Session, older_than_days: int, now: datetime | None = None) -> int:
    """Delete stored reports created more than ``older_than_days`` days ago; returns how many.
    The caller commits. Reports are generated files, so nothing else references them."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=older_than_days)
    result = session.execute(delete(GeneratedReport).where(GeneratedReport.created_at < cutoff))
    return int(getattr(result, "rowcount", 0) or 0)


def _report(session: Session, report_id: int, *, with_content: bool = False) -> GeneratedReport:
    query = select(GeneratedReport).where(GeneratedReport.id == report_id)
    if with_content:
        query = query.options(undefer(GeneratedReport.content))
    report = session.scalar(query)
    if report is None:
        raise NotFoundError(f"No report with id {report_id}.")
    return report


def list_reports(session: Session) -> ReportList:
    rows = session.scalars(
        select(GeneratedReport)
        .order_by(GeneratedReport.created_at.desc(), GeneratedReport.id.desc())
        .limit(LIST_LIMIT)
    )
    return ReportList(items=[_out(r) for r in rows])


def get_report(session: Session, settings: Settings, report_id: int) -> ReportOut:
    report = _report(session, report_id)
    _require_access(settings, report.local_only)
    return _out(report)


def download(session: Session, settings: Settings, report_id: int) -> GeneratedReport:
    report = _report(session, report_id, with_content=True)
    _require_access(settings, report.local_only)
    return report


def delete_report(session: Session, report_id: int) -> None:
    report = _report(session, report_id)
    session.delete(report)
    session.commit()
