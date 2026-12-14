"""Securities, daily prices and corporate actions (Phase 4).

Design notes (full detail in docs/DATA_DICTIONARY.md and docs/FINANCIAL_METHODOLOGY.md §4):

* ``securities.symbol`` is the user-facing key; ``id`` is the stable foreign key. ``currency`` is
  null until a price source states it. FinSight never assumes a currency.
* ``market_prices`` keeps one row per security, trading date **and data source**. Prices from
  different sources are never blended: readers pick one source per security.
* Prices are stored **unadjusted** (``open``/``high``/``low``/``close``) with the source's
  ``adj_close`` alongside. A row that fails a hard check (non-positive price, high < low, close
  or open outside [low, high]) is never stored; the failure is a validation result.
* ``corporate_actions`` holds splits and cash dividends reported by a price source. They are
  used to explain large price moves; portfolio splits and dividends come from the ledger.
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
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SYMBOL_PATTERN = r"^[A-Z0-9][A-Z0-9.\-]{0,15}$"
SECURITY_TYPES = ("stock", "etf", "fund", "other")
PRICE_VALIDATION_STATUSES = ("valid", "warning")
CORPORATE_ACTION_TYPES = ("split", "cash_dividend")

PRICE = Numeric(20, 6)


class Security(Base):
    __tablename__ = "securities"
    __table_args__ = (
        CheckConstraint(f"symbol ~ '{SYMBOL_PATTERN}'", name="symbol_format"),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "security_type IN ('stock', 'etf', 'fund', 'other')", name="security_type_allowed"
        ),
        CheckConstraint("cik IS NULL OR cik ~ '^[0-9]{10}$'", name="cik_format"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str | None] = mapped_column(Text)
    exchange: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str | None] = mapped_column(Text)
    security_type: Mapped[str] = mapped_column(Text, server_default="other")
    cik: Mapped[str | None] = mapped_column(
        Text, ForeignKey("companies.cik", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MarketPrice(Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        CheckConstraint("close > 0", name="close_positive"),
        CheckConstraint(
            "(open IS NULL OR open > 0) AND (high IS NULL OR high > 0) "
            "AND (low IS NULL OR low > 0) AND (adj_close IS NULL OR adj_close > 0)",
            name="prices_positive",
        ),
        CheckConstraint("high IS NULL OR low IS NULL OR high >= low", name="high_at_least_low"),
        CheckConstraint(
            "(high IS NULL OR close <= high) AND (low IS NULL OR close >= low)",
            name="close_within_range",
        ),
        CheckConstraint(
            "open IS NULL OR ((high IS NULL OR open <= high) AND (low IS NULL OR open >= low))",
            name="open_within_range",
        ),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_non_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "validation_status IN ('valid', 'warning')", name="validation_status_allowed"
        ),
        Index("ix_market_prices_source_date", "data_source_id", "price_date"),
    )

    security_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="CASCADE"), primary_key=True
    )
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    data_source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("data_sources.id", ondelete="RESTRICT"), primary_key=True
    )
    open: Mapped[Decimal | None] = mapped_column(PRICE)
    high: Mapped[Decimal | None] = mapped_column(PRICE)
    low: Mapped[Decimal | None] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    adj_close: Mapped[Decimal | None] = mapped_column(PRICE)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(Text, server_default="valid")
    ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CorporateAction(Base):
    __tablename__ = "corporate_actions"
    __table_args__ = (
        CheckConstraint("action_type IN ('split', 'cash_dividend')", name="action_type_allowed"),
        CheckConstraint(
            "(action_type = 'split' AND split_ratio IS NOT NULL AND split_ratio > 0 "
            "AND split_ratio <> 1 AND cash_amount IS NULL) OR "
            "(action_type = 'cash_dividend' AND cash_amount IS NOT NULL AND cash_amount > 0 "
            "AND split_ratio IS NULL)",
            name="values_match_type",
        ),
        Index(
            "uq_corporate_actions_identity",
            "security_id",
            "data_source_id",
            "action_type",
            "ex_date",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    security_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="CASCADE")
    )
    data_source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("data_sources.id", ondelete="RESTRICT")
    )
    action_type: Mapped[str] = mapped_column(Text)
    ex_date: Mapped[date] = mapped_column(Date)
    # New shares per old share (2-for-1 is 2; 1-for-10 reverse split is 0.1).
    split_ratio: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    # Cash per share, in the security's currency.
    cash_amount: Mapped[Decimal | None] = mapped_column(PRICE)
    ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
