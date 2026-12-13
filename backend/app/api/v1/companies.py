from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query

from app.api.deps import SessionDep, SettingsDep
from app.schemas.analytics import CompanyMetrics, StatementTable, View
from app.schemas.common import NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.companies import (
    CompanyPage,
    CompanyProfile,
    DataQualityReport,
    FactLineage,
    FactPage,
    FilingPage,
    Frequency,
    Statement,
)
from app.services import analytics
from app.services import companies as service

router = APIRouter(prefix="/companies", tags=["companies"])

# 1-10 digits, optionally prefixed with CIK; padded to 10 digits by the service.
CikPath = Annotated[
    str,
    Path(
        pattern=r"^(?:CIK|cik)?[0-9]{1,10}$",
        description="SEC CIK; unpadded input such as 320193 is accepted",
    ),
]
Page = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=200)]
RESPONSES = {**PROBLEM_RESPONSES, **NOT_FOUND_RESPONSE}


@router.get(
    "",
    response_model=CompanyPage,
    responses=PROBLEM_RESPONSES,
    summary="Search registered companies by name, ticker (current or historical) or CIK",
)
def list_companies(
    session: SessionDep,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    sort: Literal["name", "cik", "latest_filing_date", "last_ingested"] = "name",
    page: Page = 1,
    page_size: PageSize = 50,
) -> CompanyPage:
    return service.list_companies(session, q=q, sort=sort, page=page, page_size=page_size)


@router.get(
    "/{cik}",
    response_model=CompanyProfile,
    responses=RESPONSES,
    summary="Company profile, identifiers, latest filings and data availability",
)
def get_company(cik: CikPath, session: SessionDep, settings: SettingsDep) -> CompanyProfile:
    return service.get_company(session, cik, settings)


@router.get(
    "/{cik}/filings",
    response_model=FilingPage,
    responses=RESPONSES,
    summary="Filings of a company, newest first",
)
def list_filings(
    cik: CikPath,
    session: SessionDep,
    form: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9 /\-]{1,20}$")] = None,
    filed_from: date | None = None,
    filed_to: date | None = None,
    report_from: date | None = None,
    report_to: date | None = None,
    page: Page = 1,
    page_size: PageSize = 50,
) -> FilingPage:
    return service.list_filings(
        session,
        cik,
        page=page,
        page_size=page_size,
        form=form,
        filed_from=filed_from,
        filed_to=filed_to,
        report_from=report_from,
        report_to=report_to,
    )


@router.get(
    "/{cik}/facts",
    response_model=FactPage,
    responses=RESPONSES,
    summary="Normalized financial observations (current normalization version)",
)
def list_facts(
    cik: CikPath,
    session: SessionDep,
    metric: Annotated[str | None, Query(pattern=r"^[a-z0-9_]{1,64}$")] = None,
    statement: Statement | None = None,
    fiscal_year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] | None = None,
    frequency: Frequency | None = None,
    filed_from: date | None = None,
    filed_to: date | None = None,
    period_end_from: date | None = None,
    period_end_to: date | None = None,
    page: Page = 1,
    page_size: PageSize = 100,
) -> FactPage:
    return service.list_facts(
        session,
        cik,
        page=page,
        page_size=page_size,
        metric=metric,
        statement=statement,
        fiscal_year=fiscal_year,
        fiscal_period=fiscal_period,
        frequency=frequency,
        filed_from=filed_from,
        filed_to=filed_to,
        period_end_from=period_end_from,
        period_end_to=period_end_to,
    )


@router.get(
    "/{cik}/facts/{fact_id}/source",
    response_model=FactLineage,
    responses=RESPONSES,
    summary="Original SEC facts, filings and derivation behind one normalized value",
)
def get_fact_source(
    cik: CikPath, fact_id: Annotated[int, Path(ge=1)], session: SessionDep
) -> FactLineage:
    return service.get_fact_lineage(session, cik, fact_id)


@router.get(
    "/{cik}/data-quality",
    response_model=DataQualityReport,
    responses=RESPONSES,
    summary="Validation results, unmapped concepts, missing metrics and completeness",
)
def get_data_quality(cik: CikPath, session: SessionDep, settings: SettingsDep) -> DataQualityReport:
    return service.data_quality(session, cik, settings)


FiscalYear = Annotated[int | None, Query(ge=1900, le=2200)]
MetricList = Annotated[
    str | None,
    Query(
        pattern=r"^[a-z0-9_,]{1,600}$",
        description="Comma-separated metric ids, or 'all' (default)",
    ),
]


@router.get(
    "/{cik}/statements/{statement}",
    response_model=StatementTable,
    responses=RESPONSES,
    summary="Income statement, balance sheet or cash flow statement by period",
)
def get_statement(
    cik: CikPath,
    statement: Statement,
    session: SessionDep,
    view: View = "annual",
    from_fy: FiscalYear = None,
    to_fy: FiscalYear = None,
) -> StatementTable:
    return analytics.statement_table(session, cik, statement, view, from_fy, to_fy)


@router.get(
    "/{cik}/metrics",
    response_model=CompanyMetrics,
    responses=RESPONSES,
    summary="Financial ratios by period, each with its status, reason and inputs",
)
def get_company_metrics(
    cik: CikPath,
    session: SessionDep,
    view: View = "annual",
    metrics: MetricList = None,
    from_fy: FiscalYear = None,
    to_fy: FiscalYear = None,
) -> CompanyMetrics:
    return analytics.company_metrics(session, cik, view, metrics, from_fy, to_fy)
