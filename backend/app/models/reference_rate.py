"""Reference interest-rate observations (Phase 5): the risk-free rate used by Sharpe and beta.

* One row per series, observation date **and data source**. Rates from different sources are
  never blended; the risk service reads one source per series.
* ``value_percent`` is the rate as published, in percent per year (DTB3 5.24 means 5.24 %).
  A day the source reports without a value (FRED's ``.``) is not stored: missing is never zero.
* A value outside the plausible range fails a hard check and is never stored.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SERIES_CODE_PATTERN = r"^[A-Z0-9_]{1,32}$"
# Percent per year. Wide enough for any U.S. bill yield on record (the 1981 peak was about 17 %);
# anything outside is a typo or a unit error.
RATE_MIN_PERCENT = Decimal("-5")
RATE_MAX_PERCENT = Decimal("30")


class ReferenceRateObservation(Base):
    __tablename__ = "reference_rate_observations"
    __table_args__ = (
        CheckConstraint(f"series_code ~ '{SERIES_CODE_PATTERN}'", name="series_code_format"),
        CheckConstraint(
            f"value_percent BETWEEN {RATE_MIN_PERCENT} AND {RATE_MAX_PERCENT}",
            name="value_plausible",
        ),
        CheckConstraint(
            "validation_status IN ('valid', 'warning')", name="validation_status_allowed"
        ),
        Index("ix_reference_rate_observations_source_date", "data_source_id", "obs_date"),
    )

    series_code: Mapped[str] = mapped_column(Text, primary_key=True)
    obs_date: Mapped[date] = mapped_column(Date, primary_key=True)
    data_source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("data_sources.id", ondelete="RESTRICT"), primary_key=True
    )
    value_percent: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    validation_status: Mapped[str] = mapped_column(Text, server_default="valid")
    ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
