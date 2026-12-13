"""Financial statements, company metrics and comparisons (Phase 3)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.companies import Number, Statement

View = Literal["annual", "quarterly", "ttm"]
CellStatus = Literal["ok", "unavailable", "invalid", "other_currency", "not_additive"]
MetricStatusOut = Literal["ok", "unavailable", "not_meaningful", "not_applicable"]


class PeriodOut(BaseModel):
    fiscal_year: int
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"]
    label: str = Field(description="e.g. FY2024 or Q2 FY2024")
    period_end: date | None = Field(
        description="Latest period end among the values shown for this period"
    )


class LineItemOut(BaseModel):
    metric: str
    display_name: str
    unit_kind: Literal["currency", "currency_per_share", "shares", "pure"]
    period_type: Literal["duration", "instant"]
    description: str


class StatementCell(BaseModel):
    status: CellStatus = Field(
        description="ok; unavailable (nothing reported); invalid (conflicting values in one "
        "filing); other_currency (reported only in a currency other than the company's "
        "reporting currency); not_additive (per-share values have no TTM sum)"
    )
    value: Number | None
    period_start: date | None
    period_end: date | None
    derivation: str | None = Field(
        description="reported, a derivation code, or ttm_sum_of_four_quarters"
    )
    fact_ids: list[int] = Field(
        description="Normalized facts behind the value; each has a source view"
    )
    is_restated: bool
    has_warning: bool


class StatementRow(BaseModel):
    line_item: LineItemOut
    cells: list[StatementCell] = Field(description="One cell per period, in period order")


class StatementTable(BaseModel):
    cik: str
    statement: Statement
    view: View
    currency: str | None = Field(description="Reporting currency of the values")
    periods: list[PeriodOut]
    rows: list[StatementRow]
    notes: list[str]


class MetricInputValueOut(BaseModel):
    line_item: str
    role: Literal["period", "period_end", "opening_balance", "prior_period"]
    status: Literal["used", "missing", "invalid", "other_currency", "not_reported", "not_additive"]
    fiscal_year: int
    fiscal_period: str
    period_end: date | None
    value: Number | None
    fact_ids: list[int]


class MetricResultOut(BaseModel):
    metric_id: str
    fiscal_year: int
    fiscal_period: str
    status: MetricStatusOut
    value: Number | None = Field(description="JSON number; see value_exact for every digit")
    value_exact: str | None = Field(
        description="The unrounded decimal result as a string (28 significant digits)"
    )
    reason: str | None = Field(
        description="Why there is no value, e.g. missing_input:revenue, zero_denominator, "
        "non_positive_average_equity, currency_mismatch, unclassified_balance_sheet"
    )
    inputs: list[MetricInputValueOut]


class MetricSeries(BaseModel):
    metric_id: str
    display_name: str
    category: str
    unit: Literal["ratio", "currency"]
    display_format: Literal["percent", "multiple", "currency"]
    formula: str
    results: list[MetricResultOut] = Field(description="One result per period, in period order")


class CompanyMetrics(BaseModel):
    cik: str
    view: View
    currency: str | None
    methodology_version: str
    periods: list[PeriodOut]
    metrics: list[MetricSeries]


class ComparedCompany(BaseModel):
    cik: str
    name: str
    fiscal_year_end: str | None = Field(description="MMDD")
    currency: str | None
    period: PeriodOut | None = Field(description="The compared period; null if not available")


class AlignmentWarning(BaseModel):
    code: Literal[
        "fiscal_year_ends_differ",
        "period_ends_differ",
        "currencies_differ",
        "period_missing",
        "no_common_period",
    ]
    message: str
    ciks: list[str]


class ComparisonResult(BaseModel):
    cik: str
    result: MetricResultOut


class ComparisonMetric(BaseModel):
    metric_id: str
    display_name: str
    category: str
    unit: Literal["ratio", "currency"]
    display_format: Literal["percent", "multiple", "currency"]
    results: list[ComparisonResult] = Field(description="One per company, in request order")


class Comparison(BaseModel):
    view: View
    fiscal_year: int
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"]
    methodology_version: str
    companies: list[ComparedCompany]
    metrics: list[ComparisonMetric]
    alignment_warnings: list[AlignmentWarning]
