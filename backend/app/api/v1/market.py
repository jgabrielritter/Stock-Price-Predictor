from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SessionDep, require_local_features
from app.core.errors import DatabaseNotConfiguredError
from app.schemas.common import LOCAL_ONLY_RESPONSE, NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.market import PriceHistory, PriceImportRequest, PriceImportResult, SecurityList
from app.services import market as service

router = APIRouter(tags=["market data"], dependencies=[Depends(require_local_features)])
SymbolPath = Annotated[str, Path(min_length=1, max_length=16, examples=["SPY"])]
RESPONSES = {**PROBLEM_RESPONSES, **LOCAL_ONLY_RESPONSE}


def _factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] | None = request.app.state.session_factory
    if factory is None:
        raise DatabaseNotConfiguredError("DATABASE_URL is not set.")
    return factory


@router.get(
    "/securities",
    response_model=SecurityList,
    responses=RESPONSES,
    summary="Recorded securities with their stored price coverage per source",
)
def list_securities(session: SessionDep) -> SecurityList:
    return service.list_securities(session)


@router.get(
    "/securities/{symbol}/prices",
    response_model=PriceHistory,
    responses={**RESPONSES, **NOT_FOUND_RESPONSE},
    summary="Stored daily prices for one security from one source",
)
def get_prices(
    symbol: SymbolPath,
    session: SessionDep,
    source: Annotated[
        str | None,
        Query(pattern=r"^[a-z0-9_]{2,64}$", description="Default: the valuation source"),
    ] = None,
    start: date | None = None,
    end: date | None = None,
) -> PriceHistory:
    return service.price_history(session, symbol, source, start, end)


@router.post(
    "/prices/imports",
    response_model=PriceImportResult,
    status_code=201,
    responses=RESPONSES,
    summary="Import a CSV of daily prices you supply (stored as user-provided, run-tracked)",
)
def import_prices(
    body: PriceImportRequest, factory: Annotated[sessionmaker[Session], Depends(_factory)]
) -> PriceImportResult:
    return service.import_csv(factory, body)
