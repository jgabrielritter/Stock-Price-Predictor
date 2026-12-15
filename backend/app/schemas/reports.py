"""Reports and exports (Phase 7)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.analytics import View

ReportType = Literal[
    "company_summary", "comparison", "portfolio", "security_risk", "portfolio_risk", "forecast"
]
ReportFormat = Literal["csv", "xlsx", "pdf"]

Cik = Annotated[str, Field(pattern=r"^[A-Za-z0-9]{1,13}$", examples=["0000320193"])]
Symbol = Annotated[str, Field(min_length=1, max_length=16, examples=["SPY"])]
Window = Annotated[
    int, Field(ge=60, le=2520, description="Daily return observations (252 ≈ one year)")
]


class CompanySummaryParams(BaseModel):
    type: Literal["company_summary"]
    cik: Cik
    view: View = "annual"
    periods: int = Field(default=5, ge=1, le=20, description="The latest periods to include")


class ComparisonParams(BaseModel):
    type: Literal["comparison"]
    ciks: list[Cik] = Field(min_length=2, max_length=6)
    view: View = "annual"
    fiscal_year: int | None = Field(default=None, ge=1900, le=2200)
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] | None = None


class PortfolioParams(BaseModel):
    type: Literal["portfolio"]
    portfolio_id: int = Field(ge=1)
    as_of: date | None = Field(default=None, description="Holdings date (default: latest)")


class SecurityRiskParams(BaseModel):
    type: Literal["security_risk"]
    symbol: Symbol
    window: Window = 252
    benchmark: Symbol = "SPY"
    end: date | None = None


class PortfolioRiskParams(BaseModel):
    type: Literal["portfolio_risk"]
    portfolio_id: int = Field(ge=1)
    window: Window = 252
    end: date | None = None


class ForecastParams(BaseModel):
    type: Literal["forecast"]
    run_id: int = Field(ge=1)


ReportParams = Annotated[
    CompanySummaryParams
    | ComparisonParams
    | PortfolioParams
    | SecurityRiskParams
    | PortfolioRiskParams
    | ForecastParams,
    Field(discriminator="type"),
]


class ReportCreate(BaseModel):
    format: ReportFormat
    params: ReportParams


class ReportTypeInfo(BaseModel):
    type: ReportType
    label: str
    description: str
    local_only: bool = Field(
        description="Served only when FINSIGHT_ENV is development or test (no login yet)"
    )
    formats: list[ReportFormat]


class ReportCatalog(BaseModel):
    types: list[ReportTypeInfo]
    export_policy: str


class ReportOut(BaseModel):
    id: int
    report_type: ReportType
    title: str
    subject: str
    file_format: ReportFormat
    media_type: str
    file_name: str
    size_bytes: int
    sha256: str = Field(description="SHA-256 of the stored file, hex; the download is identical")
    params: dict[str, Any]
    data_as_of: date | None
    methodology_version: str | None
    generator_version: str
    local_only: bool
    notices: list[str] = Field(description="Values withheld by licence and other omissions")
    created_at: datetime
    download_path: str = Field(description="API path of the file, e.g. /api/v1/reports/3/download")


class ReportList(BaseModel):
    items: list[ReportOut]
