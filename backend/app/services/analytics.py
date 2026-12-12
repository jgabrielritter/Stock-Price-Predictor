"""Statements, company metrics and comparisons computed from stored normalized facts.

Nothing here contacts the SEC or stores anything: every response is computed on request from
the current normalization version of ``normalized_facts``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.financial_data import (
    CompanyFinancials,
    FactValue,
    PeriodKey,
    Resolved,
    View,
    statement_metrics,
)
from app.analytics.financial_metrics import METRIC_DEFINITIONS
from app.analytics.financial_metrics.calculators import calculate
from app.analytics.results import MetricResult
from app.core.errors import InvalidRequestError, NotFoundError
from app.core.version import METHODOLOGY_VERSION
from app.ingestion.sec.parsers import normalize_cik
from app.models.sec import Company, NormalizedFact
from app.reference.sec_mappings import METRICS, NORMALIZATION_VERSION
from app.schemas.analytics import (
    AlignmentWarning,
    CompanyMetrics,
    ComparedCompany,
    Comparison,
    ComparisonMetric,
    ComparisonResult,
    LineItemOut,
    MetricInputValueOut,
    MetricResultOut,
    MetricSeries,
    PeriodOut,
    StatementCell,
    StatementRow,
    StatementTable,
)
from app.schemas.companies import Statement
from app.services.companies import parse_cik_param, to_number

MIN_COMPARED = 2
MAX_COMPARED = 6
# Fiscal year ends (or period ends) further apart than this are flagged as not aligned.
ALIGNMENT_TOLERANCE_DAYS = 31

_CELL_STATUS = {
    "ok": "ok",
    "missing": "unavailable",
    "invalid": "invalid",
    "other_currency": "other_currency",
    "not_additive": "not_additive",
}


# --------------------------------------------------------------------------- loading


def _company(session: Session, cik: str) -> Company:
    padded = parse_cik_param(cik)
    company = session.get(Company, padded)
    if company is None:
        raise NotFoundError(f"No company with CIK {padded} is registered.")
    return company


def load_financials(session: Session, cik: str) -> CompanyFinancials:
    rows = session.scalars(
        select(NormalizedFact).where(
            NormalizedFact.cik == cik,
            NormalizedFact.normalization_version == NORMALIZATION_VERSION,
        )
    ).all()
    return CompanyFinancials(
        cik,
        (
            FactValue(
                id=row.id,
                metric=row.metric,
                frequency=row.frequency,
                fiscal_year=row.fiscal_year,
                fiscal_period=row.fiscal_period,
                period_start=row.period_start,
                period_end=row.period_end,
                value=row.value,
                unit=row.unit,
                currency=row.currency,
                validation_status=row.validation_status,
                derivation=row.derivation,
                is_restated=row.is_restated,
            )
            for row in rows
        ),
    )


def parse_metric_ids(value: str | None) -> list[str]:
    """``all`` (default) or a comma-separated list of metric definition ids."""
    if value is None or value.strip().lower() == "all":
        return list(METRIC_DEFINITIONS)
    ids = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [item for item in ids if item not in METRIC_DEFINITIONS]
    if not ids or unknown:
        raise InvalidRequestError(
            f"Unknown metric id(s): {', '.join(unknown) or '(none given)'}. "
            "See /api/v1/metrics/definitions."
        )
    return list(dict.fromkeys(ids))


def _filter_years(
    periods: Sequence[PeriodKey], from_fy: int | None, to_fy: int | None
) -> list[PeriodKey]:
    if from_fy is not None and to_fy is not None and from_fy > to_fy:
        raise InvalidRequestError("from_fy must not be later than to_fy.")
    return [
        p
        for p in periods
        if (from_fy is None or p.fiscal_year >= from_fy)
        and (to_fy is None or p.fiscal_year <= to_fy)
    ]


def _period_out(data: CompanyFinancials, period: PeriodKey, view: View) -> PeriodOut:
    return PeriodOut(
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        label=period.label,
        period_end=data.period_end(period, view),
    )


def _exact(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def result_out(result: MetricResult, period: PeriodKey) -> MetricResultOut:
    return MetricResultOut(
        metric_id=result.metric_id,
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        status=result.status.value,
        value=to_number(result.value),
        value_exact=_exact(result.value),
        reason=result.reason,
        inputs=[
            MetricInputValueOut(
                line_item=item.line_item,
                role=item.role,
                status=item.status,
                fiscal_year=item.fiscal_year,
                fiscal_period=item.fiscal_period,
                period_end=item.period_end,
                value=to_number(item.value),
                fact_ids=list(item.fact_ids),
            )
            for item in result.inputs
        ],
    )


# --------------------------------------------------------------------------- statements


def _cell(resolved: Resolved) -> StatementCell:
    return StatementCell(
        status=_CELL_STATUS[resolved.status],
        value=to_number(resolved.value),
        period_start=resolved.period_start,
        period_end=resolved.period_end,
        derivation=resolved.derivation,
        fact_ids=list(resolved.fact_ids),
        is_restated=resolved.is_restated,
        has_warning=resolved.has_warning,
    )


def statement_table(
    session: Session,
    cik: str,
    statement: Statement,
    view: View,
    from_fy: int | None = None,
    to_fy: int | None = None,
) -> StatementTable:
    company = _company(session, cik)
    data = load_financials(session, company.cik)
    periods = _filter_years(data.periods(view), from_fy, to_fy)
    rows = []
    for code in statement_metrics(statement):
        definition = METRICS[code]
        rows.append(
            StatementRow(
                line_item=LineItemOut(
                    metric=code,
                    display_name=definition.display_name,
                    unit_kind=definition.unit_kind,
                    period_type=definition.period_type,
                    description=definition.description,
                ),
                cells=[_cell(data.value(code, period, view)) for period in periods],
            )
        )
    notes = [
        "Values are normalized SEC XBRL facts; select a value to see the filings it came from.",
        f"Values are in the company's reporting currency ({data.reporting_currency or 'none'}). "
        "Values reported only in another currency are shown as such and never converted.",
    ]
    if view == "ttm" and statement != "balance_sheet":
        notes.append(
            "Trailing twelve months: the sum of the four fiscal quarters ending at each period. "
            "Per-share amounts have no TTM value."
        )
    if statement == "balance_sheet" and view != "annual":
        notes.append("Balances are at each period end; Q4 is the fiscal year-end balance.")
    return StatementTable(
        cik=company.cik,
        statement=statement,
        view=view,
        currency=data.reporting_currency,
        periods=[_period_out(data, p, view) for p in periods],
        rows=rows,
        notes=notes,
    )


# --------------------------------------------------------------------------- metrics


def _series(metric_id: str, results: list[MetricResultOut]) -> MetricSeries:
    definition = METRIC_DEFINITIONS[metric_id]
    return MetricSeries(
        metric_id=metric_id,
        display_name=definition.display_name,
        category=definition.category.value,
        unit=definition.unit.value,
        display_format=definition.display_format.value,
        formula=definition.formula,
        results=results,
    )


def company_metrics(
    session: Session,
    cik: str,
    view: View,
    metrics: str | None = None,
    from_fy: int | None = None,
    to_fy: int | None = None,
) -> CompanyMetrics:
    metric_ids = parse_metric_ids(metrics)
    company = _company(session, cik)
    data = load_financials(session, company.cik)
    periods = _filter_years(data.periods(view), from_fy, to_fy)
    return CompanyMetrics(
        cik=company.cik,
        view=view,
        currency=data.reporting_currency,
        methodology_version=METHODOLOGY_VERSION,
        periods=[_period_out(data, p, view) for p in periods],
        metrics=[
            _series(
                metric_id,
                [result_out(calculate(data, metric_id, p, view), p) for p in periods],
            )
            for metric_id in metric_ids
        ],
    )


# --------------------------------------------------------------------------- comparisons


def parse_ciks(value: str) -> list[str]:
    raw = [item.strip() for item in value.split(",") if item.strip()]
    ciks: list[str] = []
    for item in raw:
        try:
            ciks.append(normalize_cik(item))
        except ValueError as exc:
            raise InvalidRequestError(f"'{item}' is not a valid SEC CIK.") from exc
    if len(set(ciks)) != len(ciks):
        raise InvalidRequestError("Each company may be listed only once.")
    if not MIN_COMPARED <= len(ciks) <= MAX_COMPARED:
        raise InvalidRequestError(
            f"Compare between {MIN_COMPARED} and {MAX_COMPARED} companies; got {len(ciks)}."
        )
    return ciks


def _day_of_year(mmdd: str) -> int | None:
    try:
        month, day = int(mmdd[:2]), int(mmdd[2:4])
        return date(2001, month, min(day, 28) if month == 2 else day).timetuple().tm_yday
    except (ValueError, IndexError):
        return None


def fiscal_year_ends_differ(first: str | None, second: str | None) -> bool | None:
    """True when two MMDD fiscal year ends are more than 31 days apart (around the year)."""
    a, b = _day_of_year(first or ""), _day_of_year(second or "")
    if a is None or b is None:
        return None
    distance = abs(a - b)
    return min(distance, 365 - distance) > ALIGNMENT_TOLERANCE_DAYS


def _sort_key(period: PeriodKey) -> tuple[int, int]:
    return (period.fiscal_year, 0 if period.fiscal_period == "FY" else int(period.fiscal_period[1]))


def comparison(
    session: Session,
    ciks_param: str,
    view: View,
    metrics: str | None = None,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
) -> Comparison:
    metric_ids = parse_metric_ids(metrics)
    ciks = parse_ciks(ciks_param)
    if view == "annual":
        if fiscal_period not in (None, "FY"):
            raise InvalidRequestError("The annual view compares fiscal years (fiscal_period FY).")
    elif fiscal_period == "FY":
        raise InvalidRequestError("Quarterly and TTM views compare a fiscal quarter (Q1–Q4).")
    if (fiscal_year is None) != (fiscal_period is None) and view != "annual":
        raise InvalidRequestError("Give both fiscal_year and fiscal_period, or neither.")

    companies: list[Company] = []
    for cik in ciks:
        company = session.get(Company, cik)
        if company is None:
            raise NotFoundError(f"No company with CIK {cik} is registered.")
        companies.append(company)
    data = {c.cik: load_financials(session, c.cik) for c in companies}
    warnings: list[AlignmentWarning] = []

    if fiscal_year is not None:
        period = PeriodKey(fiscal_year, "FY" if view == "annual" else str(fiscal_period))
    else:
        available = [set(data[c.cik].periods(view)) for c in companies]
        common = set.intersection(*available)
        if common:
            period = max(common, key=_sort_key)
        else:
            union = set.union(*available)
            if not union:
                raise NotFoundError(
                    "None of these companies has normalized financial data to compare."
                )
            period = max(union, key=_sort_key)
            warnings.append(
                AlignmentWarning(
                    code="no_common_period",
                    message="These companies have no fiscal period in common; showing the "
                    f"most recent period of any of them ({period.label}).",
                    ciks=ciks,
                )
            )

    compared: list[ComparedCompany] = []
    missing: list[str] = []
    for company in companies:
        financials = data[company.cik]
        has_period = period in set(financials.periods(view))
        if not has_period:
            missing.append(company.cik)
        compared.append(
            ComparedCompany(
                cik=company.cik,
                name=company.name,
                fiscal_year_end=company.fiscal_year_end,
                currency=financials.reporting_currency,
                period=_period_out(financials, period, view) if has_period else None,
            )
        )
    if missing:
        warnings.append(
            AlignmentWarning(
                code="period_missing",
                message=f"No data for {period.label} for some companies; their metrics are "
                "unavailable for this period.",
                ciks=missing,
            )
        )
    warnings.extend(_alignment_warnings(compared))
    return Comparison(
        view=view,
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        methodology_version=METHODOLOGY_VERSION,
        companies=compared,
        metrics=[
            ComparisonMetric(
                metric_id=metric_id,
                display_name=METRIC_DEFINITIONS[metric_id].display_name,
                category=METRIC_DEFINITIONS[metric_id].category.value,
                unit=METRIC_DEFINITIONS[metric_id].unit.value,
                display_format=METRIC_DEFINITIONS[metric_id].display_format.value,
                results=[
                    ComparisonResult(
                        cik=company.cik,
                        result=result_out(
                            calculate(data[company.cik], metric_id, period, view), period
                        ),
                    )
                    for company in companies
                ],
            )
            for metric_id in metric_ids
        ],
        alignment_warnings=warnings,
    )


def _alignment_warnings(compared: Sequence[ComparedCompany]) -> list[AlignmentWarning]:
    warnings: list[AlignmentWarning] = []
    year_ends = [c for c in compared if c.fiscal_year_end]
    differing = {
        c.cik
        for c in year_ends
        for other in year_ends
        if fiscal_year_ends_differ(c.fiscal_year_end, other.fiscal_year_end)
    }
    if differing:
        detail = ", ".join(f"{c.cik}: {c.fiscal_year_end}" for c in year_ends)
        warnings.append(
            AlignmentWarning(
                code="fiscal_year_ends_differ",
                message="Fiscal years end more than 31 days apart (MMDD "
                f"{detail}), so the same fiscal period covers different months.",
                ciks=sorted(differing),
            )
        )
    ends = [(c.cik, c.period.period_end) for c in compared if c.period and c.period.period_end]
    if ends:
        earliest = min(end for _, end in ends)
        latest = max(end for _, end in ends)
        if (latest - earliest).days > ALIGNMENT_TOLERANCE_DAYS:
            warnings.append(
                AlignmentWarning(
                    code="period_ends_differ",
                    message=f"The compared periods end between {earliest.isoformat()} and "
                    f"{latest.isoformat()}.",
                    ciks=[cik for cik, _ in ends],
                )
            )
    currencies = {c.currency for c in compared if c.currency}
    if len(currencies) > 1:
        warnings.append(
            AlignmentWarning(
                code="currencies_differ",
                message="Companies report in different currencies ("
                f"{', '.join(sorted(currencies))}). Ratios are unit-free, but currency "
                "amounts are not converted and must not be compared directly.",
                ciks=[c.cik for c in compared if c.currency],
            )
        )
    return warnings
