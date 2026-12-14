"""Portfolios and their transaction ledger (Phase 4).

The ledger is the source of truth: holdings, cash, cost basis and performance are recomputed
from it on every read and never stored. Rows are append-mostly: a mistaken transaction is
voided (``voided_at`` set) and re-entered, so the history of what was recorded is kept.

There is no ``owner_id`` yet. Phase 4 runs with one implicit owner and the API refuses portfolio
features outside a development or test environment (docs/ARCHITECTURE.md §13). Accounts arrive
in a later phase, together with the owner column.

Amounts are stored unsigned; the transaction type gives the direction (docs/DATA_DICTIONARY.md).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

COST_BASIS_METHODS = ("fifo", "average_cost")
TRANSACTION_TYPES = ("buy", "sell", "dividend", "deposit", "withdrawal", "fee", "split")

MONEY = Numeric(20, 6)
QUANTITY = Numeric(24, 8)

# One rule per transaction type: which columns must be present, which must be absent.
_TYPE_RULES = (
    "(txn_type IN ('buy', 'sell') AND security_id IS NOT NULL AND quantity > 0 "
    "AND price > 0 AND amount IS NULL AND split_ratio IS NULL)",
    "(txn_type = 'dividend' AND security_id IS NOT NULL AND amount > 0 AND quantity IS NULL "
    "AND price IS NULL AND split_ratio IS NULL AND fees = 0)",
    "(txn_type IN ('deposit', 'withdrawal') AND security_id IS NULL AND amount > 0 "
    "AND quantity IS NULL AND price IS NULL AND split_ratio IS NULL AND fees = 0)",
    "(txn_type = 'fee' AND amount > 0 AND quantity IS NULL AND price IS NULL "
    "AND split_ratio IS NULL AND fees = 0)",
    "(txn_type = 'split' AND security_id IS NOT NULL AND split_ratio > 0 AND split_ratio <> 1 "
    "AND quantity IS NULL AND price IS NULL AND amount IS NULL AND fees = 0)",
)


class Portfolio(Base):
    __tablename__ = "portfolios"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 100", name="name_length"),
        CheckConstraint("base_currency = 'USD'", name="base_currency_supported"),
        CheckConstraint(
            "cost_basis_method IN ('fifo', 'average_cost')", name="cost_basis_method_allowed"
        ),
        CheckConstraint(
            "description IS NULL OR length(description) <= 500", name="description_length"
        ),
        Index("uq_portfolios_name", text("lower(name)"), unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    base_currency: Mapped[str] = mapped_column(Text, server_default="USD")
    cost_basis_method: Mapped[str] = mapped_column(Text, server_default="fifo")
    benchmark_security_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="SET NULL")
    )
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PortfolioTransaction(Base):
    __tablename__ = "portfolio_transactions"
    __table_args__ = (
        CheckConstraint(
            "txn_type IN ('buy', 'sell', 'dividend', 'deposit', 'withdrawal', 'fee', 'split')",
            name="txn_type_allowed",
        ),
        CheckConstraint(" OR ".join(_TYPE_RULES), name="columns_match_type"),
        CheckConstraint("fees >= 0", name="fees_non_negative"),
        CheckConstraint("currency = 'USD'", name="currency_supported"),
        CheckConstraint("note IS NULL OR length(note) <= 500", name="note_length"),
        CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)", name="void_reason_matches_voided"
        ),
        CheckConstraint(
            "void_reason IS NULL OR length(void_reason) BETWEEN 1 AND 500",
            name="void_reason_length",
        ),
        Index("ix_portfolio_transactions_ledger", "portfolio_id", "trade_date", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("portfolios.id", ondelete="CASCADE")
    )
    txn_type: Mapped[str] = mapped_column(Text)
    trade_date: Mapped[date] = mapped_column(Date)
    security_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY)
    price: Mapped[Decimal | None] = mapped_column(MONEY)
    fees: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    split_ratio: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    currency: Mapped[str] = mapped_column(Text, server_default="USD")
    note: Mapped[str | None] = mapped_column(Text)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
