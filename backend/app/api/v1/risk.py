from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SessionDep, require_local_features, require_local_or_demo_portfolio
from app.core.errors import DatabaseNotConfiguredError
from app.schemas.common import LOCAL_ONLY_RESPONSE, NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.risk import (
    CorrelationMatrix,
    PortfolioRisk,
    RateImportRequest,
    RateImportResult,
    RateSeriesList,
    SecurityRisk,
)
from app.services import reference_rates as rates_service
from app.services import risk as service

# Local only, except portfolio risk for a demo portfolio, which a shared deployment serves.
router = APIRouter(tags=["risk analytics"])
LOCAL = [Depends(require_local_features)]
RESPONSES = {**PROBLEM_RESPONSES, **LOCAL_ONLY_RESPONSE}
RESPONSES_WITH_404 = {**RESPONSES, **NOT_FOUND_RESPONSE}
Window = Annotated[
    int,
    Query(
        ge=60,
        le=2520,
        description="Daily return observations (252 ≈ one year). At least 60 are needed for "
        "any measure.",
    ),
]
End = Annotated[date | None, Query(description="Last date of the window (default: latest)")]


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise DatabaseNotConfiguredError("DATABASE_URL is not set.")
    return factory


@router.get(
    "/risk/securities/{symbol}",
    dependencies=LOCAL,
    response_model=SecurityRisk,
    responses=RESPONSES_WITH_404,
    summary="Historical risk measures for one security",
)
def security_risk(
    symbol: Annotated[str, Path(min_length=1, max_length=16, examples=["SPY"])],
    session: SessionDep,
    window: Window = 252,
    benchmark: Annotated[str, Query(min_length=1, max_length=16)] = service.DEFAULT_BENCHMARK,
    end: End = None,
) -> SecurityRisk:
    return service.security_risk(session, symbol, window, benchmark, end)


@router.get(
    "/risk/portfolios/{portfolio_id}",
    dependencies=[Depends(require_local_or_demo_portfolio)],
    response_model=PortfolioRisk,
    responses=RESPONSES_WITH_404,
    summary="Historical risk and concentration for one portfolio",
)
def portfolio_risk(
    portfolio_id: Annotated[int, Path(ge=1)],
    session: SessionDep,
    window: Window = 252,
    end: End = None,
) -> PortfolioRisk:
    return service.portfolio_risk(session, portfolio_id, window, end)


@router.get(
    "/risk/correlation",
    dependencies=LOCAL,
    response_model=CorrelationMatrix,
    responses=RESPONSES_WITH_404,
    summary="Pairwise return correlations for 2 to 10 securities",
)
def correlation(
    session: SessionDep,
    symbols: Annotated[
        str,
        Query(
            min_length=3,
            max_length=200,
            description="Comma-separated symbols",
            examples=["SPY,QQQ,TLT"],
        ),
    ],
    window: Window = 252,
    end: End = None,
) -> CorrelationMatrix:
    items = [s for s in (part.strip() for part in symbols.split(",")) if s]
    return service.correlation_matrix(session, items, window, end)


@router.get(
    "/reference-rates",
    dependencies=LOCAL,
    response_model=RateSeriesList,
    responses=RESPONSES,
    summary="Stored reference-rate series (the risk-free rate) per source",
)
def list_rates(session: SessionDep) -> RateSeriesList:
    return rates_service.list_rates(session)


@router.post(
    "/reference-rates/imports",
    dependencies=LOCAL,
    response_model=RateImportResult,
    status_code=201,
    responses=RESPONSES,
    summary="Import a CSV of daily rates you supply (stored as user-provided, run-tracked)",
)
def import_rates(
    body: RateImportRequest, factory: Annotated[sessionmaker[Session], Depends(_factory)]
) -> RateImportResult:
    return rates_service.import_csv(factory, body)
