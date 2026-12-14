"""Reference rates and risk analytics (Phase 5). PlainDecimal fields are exact decimal strings.

Risk values are rounded to 10 decimal places. Every risk response carries the window, the
frequency, the benchmark and the risk-free series it used, and the statement "Historical
measures; not a forecast."
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import PlainDecimal
from app.schemas.market import FindingOut, PriceSourceRef
from app.schemas.pipeline import RunStatus

MeasureStatus = Literal["available", "unavailable"]
STATEMENT = "Historical measures; not a forecast."


# ---------------------------------------------------------------------------- reference rates


class RateSourceRef(BaseModel):
    code: str
    source_name: str
    user_provided: bool = Field(
        description="True for rates the owner supplied (CSV import). FinSight has not verified "
        "them against the publisher."
    )
    attribution: str | None


class RateSeriesCoverage(BaseModel):
    series_code: str
    source: RateSourceRef
    observations: int
    first_date: date
    last_date: date
    latest_value_percent: PlainDecimal = Field(description="Percent per year, as published")
    warnings: int = Field(description="Stored rows flagged by a validation warning")
    used_for_risk: bool = Field(
        description="True for the one source per series that risk analytics reads: the source "
        "with the most recent observation (ties: the earlier-registered source)"
    )


class RateSeriesList(BaseModel):
    risk_free_series: str = Field(description="The series Sharpe ratios and beta use")
    items: list[RateSeriesCoverage]


class RateImportRequest(BaseModel):
    series: str = Field(default="DTB3", min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_]+$")
    csv: str = Field(
        min_length=1,
        max_length=5 * 1024 * 1024,
        description="The file content: a date column (date or observation_date) and a value "
        "column (value, rate, value_percent or the series code), in percent per year. An "
        "empty cell or '.' means no value for that date.",
    )
    file_name: str | None = Field(
        default=None, max_length=255, description="Recorded on the run for traceability"
    )


class RateImportResult(BaseModel):
    run_id: int
    status: RunStatus
    source: str
    series: str
    rows_received: int
    rows_missing: int = Field(description="Dates listed without a value; not stored")
    rows_stored: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int
    rows_excluded: int
    first_date: date | None
    last_date: date | None
    validation_warnings: int
    validation_failures: int
    error_summary: str | None
    findings: list[FindingOut]


# ---------------------------------------------------------------------------- risk


class RiskMeasure(BaseModel):
    status: MeasureStatus
    value: PlainDecimal | None
    observations: int = Field(description="Daily return observations the value is based on")
    reason: str | None = Field(
        description="Why the measure is unavailable: insufficient_data, no_risk_free_rate, "
        "no_benchmark_prices, currency_mismatch, zero_variance, or the portfolio's own reason"
    )
    detail: str | None


class DrawdownOut(BaseModel):
    measure: RiskMeasure
    peak_date: date | None
    trough_date: date | None
    recovered_on: date | None = Field(description="First later date back at the peak, if any")


class DownsideOut(BaseModel):
    status: MeasureStatus
    observations: int
    reason: str | None
    detail: str | None
    worst_day: PlainDecimal | None
    worst_day_date: date | None
    worst_21_day: PlainDecimal | None = Field(
        description="Worst return over 21 consecutive observations"
    )
    worst_21_day_end: date | None
    quantile_5: PlainDecimal | None = Field(
        description="Historical 5% quantile of daily simple returns (linear interpolation)"
    )


class RiskWindow(BaseModel):
    requested_observations: int = Field(description="Daily returns asked for (window)")
    observations: int = Field(description="Daily returns actually in the window")
    start: date | None = Field(description="Date of the first level (the base of the first return)")
    end: date | None
    frequency: Literal["daily"] = "daily"


class BenchmarkRef(BaseModel):
    symbol: str
    basis: Literal["adjusted_close", "close"] | None
    source: PriceSourceRef | None
    reason: str | None = Field(description="Why beta and correlation are unavailable, if so")


class RiskFreeRef(BaseModel):
    series: str
    source: RateSourceRef | None
    mean_annual_percent: PlainDecimal | None = Field(
        description="Average rate over the window's return dates, percent per year"
    )
    conversion: str


class RiskWarning(BaseModel):
    code: str
    message: str


class ReturnMeasures(BaseModel):
    volatility: RiskMeasure = Field(description="Annualized, from daily log returns")
    max_drawdown: DrawdownOut
    sharpe: RiskMeasure
    beta: RiskMeasure
    correlation: RiskMeasure = Field(description="With the benchmark, daily simple returns")
    downside: DownsideOut


class SecurityRisk(BaseModel):
    symbol: str
    currency: str | None
    price_basis: Literal["adjusted_close", "close"] | None
    price_source: PriceSourceRef | None
    window: RiskWindow
    benchmark: BenchmarkRef
    risk_free: RiskFreeRef
    measures: ReturnMeasures
    warnings: list[RiskWarning]
    statement: str = STATEMENT
    methodology: str


class ConcentrationOut(BaseModel):
    status: MeasureStatus
    reason: str | None
    detail: str | None
    hhi: PlainDecimal | None = Field(description="Herfindahl–Hirschman index, Σ weight²")
    effective_n: PlainDecimal | None = Field(description="1 / HHI")
    top_1: PlainDecimal | None
    top_1_name: str | None
    top_5: PlainDecimal | None


class HoldingWeight(BaseModel):
    symbol: str
    market_value: PlainDecimal
    weight: PlainDecimal = Field(description="Share of priced holdings' market value (no cash)")
    sic_code: str | None
    division: str | None
    division_name: str | None


class SectorWeight(BaseModel):
    division: str
    division_name: str
    weight: PlainDecimal


class SectorConcentrationOut(BaseModel):
    concentration: ConcentrationOut
    divisions: list[SectorWeight]
    unclassified_weight: PlainDecimal
    classification: str


class PortfolioRisk(BaseModel):
    portfolio_id: int
    base_currency: str
    as_of: date | None = Field(description="Holdings date for concentration (the window end)")
    window: RiskWindow
    benchmark: BenchmarkRef | None
    risk_free: RiskFreeRef
    measures: ReturnMeasures
    concentration: ConcentrationOut
    sector_concentration: SectorConcentrationOut
    holdings: list[HoldingWeight]
    price_sources: list[PriceSourceRef]
    warnings: list[RiskWarning]
    statement: str = STATEMENT
    methodology: str


class CorrelationCell(BaseModel):
    a: str
    b: str
    status: MeasureStatus
    value: PlainDecimal | None
    observations: int
    reason: str | None


class CorrelationMatrix(BaseModel):
    symbols: list[str]
    window: RiskWindow
    cells: list[CorrelationCell] = Field(description="Every unordered pair once, a < b")
    price_sources: list[PriceSourceRef]
    warnings: list[RiskWarning]
    statement: str = STATEMENT
    methodology: str
