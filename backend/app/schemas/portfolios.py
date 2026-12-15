"""Portfolios, the transaction ledger, holdings and performance.

Money, quantities and returns are exact decimal strings. Returns are fractions (0.05 = 5%).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import PlainDecimal
from app.schemas.market import PriceSourceRef

CostBasisMethod = Literal["fifo", "average_cost"]
TransactionType = Literal["buy", "sell", "dividend", "deposit", "withdrawal", "fee", "split"]


class PortfolioIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    cost_basis_method: CostBasisMethod = "fifo"
    benchmark_symbol: str | None = Field(
        default=None, max_length=16, description="e.g. SPY; its prices are imported separately"
    )


class PortfolioPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    cost_basis_method: CostBasisMethod | None = None
    benchmark_symbol: str | None = Field(
        default=None, max_length=16, description="Send null to remove the benchmark"
    )


class PortfolioOut(BaseModel):
    id: int
    name: str
    description: str | None
    base_currency: str
    cost_basis_method: CostBasisMethod
    benchmark_symbol: str | None
    is_demo: bool
    read_only: bool = Field(
        default=False,
        description="True in a shared deployment, which serves demo portfolios read-only",
    )
    transaction_count: int = Field(description="Transactions that are not voided")
    first_trade_date: date | None
    created_at: datetime
    updated_at: datetime


class PortfolioList(BaseModel):
    items: list[PortfolioOut]
    read_only: bool = Field(
        default=False,
        description="True in a shared deployment: only demo portfolios are listed, and nothing "
        "can be created or changed",
    )
    owner_note: str = Field(
        description="Who the listed portfolios belong to. FinSight has no accounts yet: locally "
        "they belong to the one owner; a shared deployment lists only demo portfolios."
    )


# Which fields each type requires (R) and forbids (F). Everything else is optional.
_TYPE_FIELDS: dict[str, dict[str, str]] = {
    "buy": {"symbol": "R", "quantity": "R", "price": "R", "amount": "F", "split_ratio": "F"},
    "sell": {"symbol": "R", "quantity": "R", "price": "R", "amount": "F", "split_ratio": "F"},
    "dividend": {
        "symbol": "R",
        "amount": "R",
        "quantity": "F",
        "price": "F",
        "split_ratio": "F",
        "fees": "F",
    },
    "deposit": {
        "amount": "R",
        "symbol": "F",
        "quantity": "F",
        "price": "F",
        "split_ratio": "F",
        "fees": "F",
    },
    "withdrawal": {
        "amount": "R",
        "symbol": "F",
        "quantity": "F",
        "price": "F",
        "split_ratio": "F",
        "fees": "F",
    },
    "fee": {"amount": "R", "quantity": "F", "price": "F", "split_ratio": "F", "fees": "F"},
    "split": {
        "symbol": "R",
        "split_ratio": "R",
        "quantity": "F",
        "price": "F",
        "amount": "F",
        "fees": "F",
    },
}


class TransactionIn(BaseModel):
    txn_type: TransactionType
    trade_date: date
    symbol: str | None = Field(default=None, max_length=16)
    quantity: PlainDecimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    price: PlainDecimal | None = Field(default=None, gt=0, max_digits=20, decimal_places=6)
    fees: PlainDecimal = Field(default=Decimal(0), ge=0, max_digits=20, decimal_places=6)
    amount: PlainDecimal | None = Field(
        default=None,
        gt=0,
        description="Cash amount for dividend, deposit, withdrawal and fee. Always positive; "
        "the type gives the direction.",
        max_digits=20,
        decimal_places=6,
    )
    split_ratio: PlainDecimal | None = Field(
        default=None,
        gt=0,
        max_digits=20,
        decimal_places=10,
        description="New shares per old share: 2 for a 2-for-1 split, 0.1 for 1-for-10",
    )
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _fields_match_type(self) -> Self:
        rules = _TYPE_FIELDS[self.txn_type]
        problems: list[str] = []
        for name, rule in rules.items():
            value = getattr(self, name)
            present = value is not None and not (name == "fees" and value == 0)
            if rule == "R" and value is None:
                problems.append(f"{name} is required for {self.txn_type}")
            if rule == "F" and present:
                problems.append(f"{name} is not used for {self.txn_type}")
        if self.split_ratio is not None and self.split_ratio == 1:
            problems.append("split_ratio 1 changes nothing")
        if problems:
            raise ValueError("; ".join(problems))
        return self


class TransactionOut(BaseModel):
    id: int
    txn_type: TransactionType
    trade_date: date
    symbol: str | None
    quantity: PlainDecimal | None
    price: PlainDecimal | None
    fees: PlainDecimal
    amount: PlainDecimal | None
    split_ratio: PlainDecimal | None
    currency: str
    cash_effect: PlainDecimal = Field(
        description="Signed change in cash: buys negative, sells positive"
    )
    note: str | None
    voided_at: datetime | None
    void_reason: str | None
    created_at: datetime


class TransactionList(BaseModel):
    items: list[TransactionOut]


class VoidRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class PortfolioWarning(BaseModel):
    code: Literal[
        "unpriced_position",
        "stale_price",
        "user_provided_prices",
        "negative_cash",
        "currency_mismatch",
        "price_warnings",
        "prices_withheld",
    ]
    message: str
    symbol: str | None = None


class HoldingOut(BaseModel):
    symbol: str
    name: str | None
    quantity: PlainDecimal
    cost_basis: PlainDecimal = Field(description="Remaining basis, including buy fees")
    average_cost: PlainDecimal
    price: PlainDecimal | None = Field(description="Latest unadjusted close on or before as_of")
    price_date: date | None
    price_source: PriceSourceRef | None
    price_stale: bool = Field(description="The price is more than 7 days older than as_of")
    market_value: PlainDecimal | None = Field(
        description="null when unpriced; excluded from totals"
    )
    unrealized_pnl: PlainDecimal | None
    unrealized_return: PlainDecimal | None
    weight: PlainDecimal | None = Field(description="Share of priced market value plus cash")
    realized_pnl: PlainDecimal
    dividends: PlainDecimal


class ClosedPositionOut(BaseModel):
    symbol: str
    realized_pnl: PlainDecimal
    dividends: PlainDecimal


class HoldingsTotals(BaseModel):
    cash: PlainDecimal
    market_value: PlainDecimal = Field(description="Priced positions only")
    total_value: PlainDecimal = Field(description="Cash plus priced positions")
    cost_basis: PlainDecimal = Field(description="Of priced positions")
    unrealized_pnl: PlainDecimal
    realized_pnl: PlainDecimal
    dividends: PlainDecimal
    fees: PlainDecimal = Field(description="Buy, sell and stand-alone fees")
    deposits: PlainDecimal
    withdrawals: PlainDecimal
    unpriced_positions: int


class Holdings(BaseModel):
    portfolio_id: int
    as_of: date
    base_currency: str
    cost_basis_method: CostBasisMethod
    holdings: list[HoldingOut]
    closed_positions: list[ClosedPositionOut]
    totals: HoldingsTotals
    warnings: list[PortfolioWarning]


class PerformancePoint(BaseModel):
    date: date
    value: PlainDecimal
    net_flow: PlainDecimal = Field(description="Deposits minus withdrawals that day")
    cumulative_return: PlainDecimal = Field(description="Time-weighted, since the start")
    benchmark_cumulative_return: PlainDecimal | None


class BenchmarkOut(BaseModel):
    symbol: str
    basis: Literal["adjusted_close", "close"] | None
    total_return: PlainDecimal | None
    source: PriceSourceRef | None
    note: str = Field(
        description="An ETF's adjusted close is a total-return proxy for its index; the fund's "
        "fees make it trail the index slightly."
    )


class Performance(BaseModel):
    portfolio_id: int
    status: Literal["available", "unavailable"]
    reason: str | None = Field(
        description="Why performance is unavailable: no_transactions, missing_price, "
        "negative_cash, no_capital, negative_capital, ledger_error"
    )
    detail: str | None
    start: date | None
    end: date | None
    twr: PlainDecimal | None = Field(description="Time-weighted return over the period")
    twr_annualized: PlainDecimal | None = Field(description="Only for periods of a year or more")
    xirr: PlainDecimal | None = Field(description="Money-weighted annual return")
    xirr_note: str | None
    end_value: PlainDecimal | None
    net_external_flows: PlainDecimal | None
    benchmark: BenchmarkOut | None
    benchmark_reason: str | None
    stale_price_days: int = Field(
        description="Valuation days that used a price more than 7 days old"
    )
    points: list[PerformancePoint]
    price_sources: list[PriceSourceRef]
    methodology: str = Field(
        description="Daily valuation, chain-linked; flows at the start of the day "
        "(docs/FINANCIAL_METHODOLOGY.md §4)"
    )
