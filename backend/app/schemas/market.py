"""Securities and stored prices. PlainDecimal fields are serialized as exact decimal strings."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import PlainDecimal
from app.schemas.pipeline import RunStatus

SecurityType = Literal["stock", "etf", "fund", "other"]


class PriceSourceRef(BaseModel):
    code: str
    source_name: str
    user_provided: bool = Field(
        description="True for prices the owner supplied (CSV import). FinSight has not verified "
        "them against any market."
    )
    attribution: str | None
    adjustment_basis: str | None


class PriceCoverage(BaseModel):
    source: PriceSourceRef
    prices: int
    first_date: date
    last_date: date
    latest_close: PlainDecimal
    warnings: int = Field(description="Stored rows flagged by a validation warning")


class SecurityOut(BaseModel):
    symbol: str
    name: str | None
    exchange: str | None
    currency: str | None = Field(description="null until a price source states it")
    security_type: SecurityType
    coverage: list[PriceCoverage]
    valuation_source: str | None = Field(
        description="The one source used to value this security: the source with the most "
        "recent price (ties: the earlier-registered source). Sources are never blended."
    )


class SecurityList(BaseModel):
    items: list[SecurityOut]


class PriceRow(BaseModel):
    date: date
    open: PlainDecimal | None
    high: PlainDecimal | None
    low: PlainDecimal | None
    close: PlainDecimal = Field(description="Unadjusted close, as traded")
    adj_close: PlainDecimal | None = Field(description="The source's own adjusted close")
    volume: int | None
    validation_status: Literal["valid", "warning"]


class PriceHistory(BaseModel):
    symbol: str
    currency: str
    source: PriceSourceRef
    available_sources: list[str]
    prices: list[PriceRow]


class PriceImportRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=16, examples=["SPY"])
    currency: str = Field(
        pattern=r"^[A-Za-z]{3}$", description="ISO code of the prices in the file; never guessed"
    )
    csv: str = Field(
        min_length=1,
        max_length=5 * 1024 * 1024,
        description="The file content. Header row required; date and close columns required; "
        "optional open, high, low, adj_close, volume, dividend, split_ratio.",
    )
    name: str | None = Field(default=None, max_length=200)
    exchange: str | None = Field(default=None, max_length=50)
    security_type: SecurityType | None = None
    file_name: str | None = Field(
        default=None, max_length=255, description="Recorded on the run for traceability"
    )


class FindingOut(BaseModel):
    validation_type: str
    status: Literal["passed", "warning", "failed"]
    message: str
    affected_records: int


class PriceImportResult(BaseModel):
    run_id: int
    status: RunStatus
    source: str
    symbol: str
    rows_received: int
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
