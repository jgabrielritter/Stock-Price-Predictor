"""Stored forecast runs (Phase 6): estimates, never facts.

* ``forecast_runs``: one run of one model for one target, with everything needed to read it
  later: the as-of date (the point-in-time cutoff), the training window, the inputs it saw, the
  walk-forward backtest, the baseline verdict and the limitations.
* ``forecast_points``: the forecast path of the model and of every mandatory baseline, with the
  empirical interval where the backtest supports one, plus the owner's bull and bear scenarios.
* ``forecast_evaluations``: out-of-sample metrics per series (the model and each baseline) over
  the same backtest origins.

Values are double precision: they are computed estimates, not reported amounts. A failed run is
never stored; the request fails with the reason instead.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

TARGETS = ("revenue", "net_income", "log_return")
VERDICTS = ("beats_baselines", "does_not_beat_baseline", "not_enough_evaluation")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    __table_args__ = (
        CheckConstraint(_in("target", TARGETS), name="target_allowed"),
        CheckConstraint(_in("verdict", VERDICTS), name="verdict_allowed"),
        CheckConstraint("frequency IN ('quarterly', 'daily')", name="frequency_allowed"),
        CheckConstraint(
            "(target = 'log_return' AND security_id IS NOT NULL AND cik IS NULL) OR "
            "(target <> 'log_return' AND cik IS NOT NULL AND security_id IS NULL)",
            name="subject_matches_target",
        ),
        CheckConstraint("horizon >= 1", name="horizon_positive"),
        CheckConstraint("train_start <= train_end AND train_end <= as_of", name="window_order"),
        Index("ix_forecast_runs_cik", "cik"),
        Index("ix_forecast_runs_security_id", "security_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    target: Mapped[str] = mapped_column(Text)
    cik: Mapped[str | None] = mapped_column(Text, ForeignKey("companies.cik", ondelete="CASCADE"))
    security_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="CASCADE")
    )
    model_name: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    frequency: Mapped[str] = mapped_column(Text)
    horizon: Mapped[int] = mapped_column(SmallInteger)
    unit: Mapped[str] = mapped_column(Text)
    as_of: Mapped[date] = mapped_column(Date)
    train_start: Mapped[date] = mapped_column(Date)
    train_end: Mapped[date] = mapped_column(Date)
    observations: Mapped[int] = mapped_column(Integer)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    assumptions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    verdict: Mapped[str] = mapped_column(Text)
    verdict_detail: Mapped[str] = mapped_column(Text)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    backtest: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    limitations: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ForecastPoint(Base):
    __tablename__ = "forecast_points"
    __table_args__ = (
        CheckConstraint("scenario IN ('base', 'bull', 'bear')", name="scenario_allowed"),
        CheckConstraint("step >= 1", name="step_positive"),
        CheckConstraint(
            "(lower IS NULL AND upper IS NULL) OR lower <= upper",
            name="interval_ordered",
        ),
    )

    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("forecast_runs.id", ondelete="CASCADE"), primary_key=True
    )
    series: Mapped[str] = mapped_column(Text, primary_key=True)
    scenario: Mapped[str] = mapped_column(Text, primary_key=True)
    step: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    role: Mapped[str] = mapped_column(Text)
    target_label: Mapped[str] = mapped_column(Text)
    target_period_end: Mapped[date | None] = mapped_column(Date)
    point: Mapped[float] = mapped_column(Double)
    lower: Mapped[float | None] = mapped_column(Double)
    upper: Mapped[float | None] = mapped_column(Double)


class ForecastEvaluation(Base):
    __tablename__ = "forecast_evaluations"
    __table_args__ = (CheckConstraint("forecasts >= 0 AND origins >= 0", name="counts_valid"),)

    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("forecast_runs.id", ondelete="CASCADE"), primary_key=True
    )
    series: Mapped[str] = mapped_column(Text, primary_key=True)
    role: Mapped[str] = mapped_column(Text)
    forecasts: Mapped[int] = mapped_column(Integer)
    origins: Mapped[int] = mapped_column(Integer)
    mae: Mapped[float | None] = mapped_column(Double)
    rmse: Mapped[float | None] = mapped_column(Double)
    bias: Mapped[float | None] = mapped_column(Double)
    mase: Mapped[float | None] = mapped_column(Double)
    mape: Mapped[float | None] = mapped_column(Double)
    mape_note: Mapped[str | None] = mapped_column(Text)
