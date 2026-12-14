"""Forecasting (Phase 6). Every forecast is an estimate, labelled with its model, training
window, as-of date, baseline comparison and limitations.

Values are JSON numbers (double precision): they are computed estimates, not reported amounts.
Fundamentals are in USD; returns are H-day log returns (0.01 ≈ +1 %).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.forecasting.scenarios import GROWTH_LIMIT_PP
from app.schemas.market import PriceSourceRef

Target = Literal["revenue", "net_income", "log_return"]
Role = Literal["model", "baseline"]
Scenario = Literal["base", "bull", "bear"]
VerdictStatus = Literal["beats_baselines", "does_not_beat_baseline", "not_enough_evaluation"]
STATEMENT = "Estimate, not a reported figure, a guarantee or investment advice."


# ---------------------------------------------------------------------------- catalog


class ForecasterInfo(BaseModel):
    name: str
    role: Role
    description: str
    min_observations: int = Field(
        description="Fewest observations the forecaster needs (quarters, or daily returns at "
        "the default horizon)"
    )


class TargetInfo(BaseModel):
    target: Target
    label: str
    subject: Literal["company", "security"]
    unit: str
    frequency: Literal["quarterly", "daily"]
    horizon_unit: Literal["quarters", "trading_days"]
    horizons: list[int] = Field(description="Allowed horizons")
    default_horizon: int
    scenarios: bool = Field(description="True when bull and bear scenarios apply")
    models: list[ForecasterInfo]
    baselines: list[ForecasterInfo]


class ForecastCatalog(BaseModel):
    statement: str = STATEMENT
    targets: list[TargetInfo]


# ---------------------------------------------------------------------------- create


class ForecastRunCreate(BaseModel):
    target: Target
    cik: str | None = Field(
        default=None, max_length=10, description="Company CIK (revenue and net_income)"
    )
    symbol: str | None = Field(
        default=None, min_length=1, max_length=16, description="Security symbol (log_return)"
    )
    model: str = Field(min_length=1, max_length=64)
    horizon: int = Field(ge=1, description="Quarters (1–8) or trading days (5, 21 or 63)")
    as_of: date | None = Field(
        default=None,
        description="Point-in-time cutoff: only filings accepted, or prices dated, on or before "
        "this date are used (default: today)",
    )
    bull_growth_pp: float = Field(
        default=5.0,
        ge=-GROWTH_LIMIT_PP,
        le=GROWTH_LIMIT_PP,
        description="Bull scenario: growth adjustment in percentage points per year",
    )
    bear_growth_pp: float = Field(
        default=-5.0,
        ge=-GROWTH_LIMIT_PP,
        le=GROWTH_LIMIT_PP,
        description="Bear scenario: growth adjustment in percentage points per year",
    )

    @model_validator(mode="after")
    def _one_subject(self) -> Self:
        if self.target == "log_return":
            if self.symbol is None or self.cik is not None:
                raise ValueError("A log_return forecast needs a symbol and no cik.")
        elif self.cik is None or self.symbol is not None:
            raise ValueError(f"A {self.target} forecast needs a cik and no symbol.")
        if self.bear_growth_pp > self.bull_growth_pp:
            raise ValueError("The bear adjustment cannot be above the bull adjustment.")
        return self


# ---------------------------------------------------------------------------- run


class SubjectRef(BaseModel):
    kind: Literal["company", "security"]
    cik: str | None
    symbol: str | None
    name: str | None


class HistoryPoint(BaseModel):
    label: str
    period_end: date
    value: float


class ForecastInputs(BaseModel):
    history: list[HistoryPoint] = Field(
        description="The series the model was trained on: quarterly values in the as-of "
        "vintage, or past non-overlapping H-day log returns ending on the last price"
    )
    vintages: int | None = Field(
        description="Distinct filing dates replayed for point-in-time backtest origins"
    )
    restated_periods: list[str] = Field(
        default_factory=list,
        description="Quarters whose value in the as-of vintage differs from when first filed",
    )
    fiscal_year_end: str | None = None
    price_basis: Literal["adjusted_close", "close"] | None = None
    price_source: PriceSourceRef | None = None
    last_price_date: date | None = None


class ForecastPointOut(BaseModel):
    step: int
    target_label: str
    target_period_end: date | None = Field(
        description="Expected period end (quarters) or last price date + horizon (None for "
        "returns: trading days are not calendar days)"
    )
    point: float
    lower: float | None = Field(description="Empirical interval low (None: too few errors)")
    upper: float | None


class ForecastSeries(BaseModel):
    series: str
    role: Role
    scenario: Scenario
    description: str
    points: list[ForecastPointOut]


class Evaluation(BaseModel):
    series: str
    role: Role
    forecasts: int
    origins: int
    mae: float | None
    rmse: float | None
    bias: float | None = Field(description="Mean of forecast − actual")
    mase: float | None
    mape: float | None
    mape_note: str | None


class VerdictOut(BaseModel):
    status: VerdictStatus
    detail: str
    not_beaten: list[str]


class BacktestRecordOut(BaseModel):
    series: str
    origin_label: str
    target_label: str
    step: int
    forecast: float
    actual: float


class SensitivityRowOut(BaseModel):
    growth_pp: float
    final_value: float = Field(description="The last step of the horizon")
    total: float = Field(description="The sum over the horizon")


class RealizedPoint(BaseModel):
    series: str
    role: Role
    step: int
    target_label: str
    point: float
    actual: float
    error: float = Field(description="point − actual")


class Assumptions(BaseModel):
    bull_growth_pp: float | None
    bear_growth_pp: float | None
    interval_level: float


class ForecastRunSummary(BaseModel):
    id: int
    target: Target
    subject: SubjectRef
    model: str
    horizon: int
    horizon_unit: Literal["quarters", "trading_days"]
    as_of: date
    train_start: date
    train_end: date
    verdict: VerdictStatus
    created_at: datetime
    statement: str = STATEMENT


class ForecastRunList(BaseModel):
    items: list[ForecastRunSummary]


class ForecastRunDetail(ForecastRunSummary):
    model_version: str
    model_description: str
    unit: str
    frequency: Literal["quarterly", "daily"]
    observations: int
    params: dict[str, float | int | str]
    assumptions: Assumptions
    inputs: ForecastInputs
    series: list[ForecastSeries]
    evaluations: list[Evaluation]
    verdict_detail: VerdictOut
    backtest: list[BacktestRecordOut]
    sensitivity: list[SensitivityRowOut] | None = Field(
        description="One-way table of the model path under growth adjustments (fundamentals)"
    )
    realized: list[RealizedPoint] = Field(
        description="Forecast steps whose actual is now known, compared with current data"
    )
    limitations: list[str]
    methodology: str


# ---------------------------------------------------------------------------- accuracy


class AccuracyRow(BaseModel):
    target: Target
    series: str
    role: Role
    runs: int
    realized: int = Field(description="Forecast steps with a known actual")
    mae: float | None
    bias: float | None


class ForecastAccuracy(BaseModel):
    statement: str = (
        "Realized errors of stored forecasts against current data. Few realized steps say "
        "little about future accuracy."
    )
    items: list[AccuracyRow]
