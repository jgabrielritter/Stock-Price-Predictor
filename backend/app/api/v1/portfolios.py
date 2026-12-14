from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response

from app.api.deps import SessionDep, require_local_features
from app.schemas.common import (
    CONFLICT_RESPONSE,
    LOCAL_ONLY_RESPONSE,
    NOT_FOUND_RESPONSE,
    PROBLEM_RESPONSES,
)
from app.schemas.portfolios import (
    Holdings,
    Performance,
    PortfolioIn,
    PortfolioList,
    PortfolioOut,
    PortfolioPatch,
    TransactionIn,
    TransactionList,
    TransactionOut,
    VoidRequest,
)
from app.services import portfolios as service

router = APIRouter(
    prefix="/portfolios", tags=["portfolios"], dependencies=[Depends(require_local_features)]
)
PortfolioId = Annotated[int, Path(ge=1)]
RESPONSES = {**PROBLEM_RESPONSES, **LOCAL_ONLY_RESPONSE, **NOT_FOUND_RESPONSE}


@router.get("", response_model=PortfolioList, responses=RESPONSES, summary="All portfolios")
def list_portfolios(session: SessionDep) -> PortfolioList:
    return service.list_portfolios(session)


@router.post(
    "",
    response_model=PortfolioOut,
    status_code=201,
    responses={**RESPONSES, **CONFLICT_RESPONSE},
    summary="Create a portfolio",
)
def create_portfolio(body: PortfolioIn, session: SessionDep) -> PortfolioOut:
    return service.create_portfolio(session, body)


@router.get("/{portfolio_id}", response_model=PortfolioOut, responses=RESPONSES)
def get_portfolio(portfolio_id: PortfolioId, session: SessionDep) -> PortfolioOut:
    return service.get_portfolio(session, portfolio_id)


@router.patch(
    "/{portfolio_id}",
    response_model=PortfolioOut,
    responses={**RESPONSES, **CONFLICT_RESPONSE},
    summary="Rename, or change the cost basis method or benchmark",
)
def update_portfolio(
    portfolio_id: PortfolioId, body: PortfolioPatch, session: SessionDep
) -> PortfolioOut:
    return service.update_portfolio(session, portfolio_id, body)


@router.delete(
    "/{portfolio_id}",
    status_code=204,
    response_class=Response,
    responses=RESPONSES,
    summary="Delete a portfolio and its ledger",
)
def delete_portfolio(portfolio_id: PortfolioId, session: SessionDep) -> Response:
    service.delete_portfolio(session, portfolio_id)
    return Response(status_code=204)


@router.get(
    "/{portfolio_id}/transactions",
    response_model=TransactionList,
    responses=RESPONSES,
    summary="The ledger in replay order (trade date, then entry order)",
)
def list_transactions(
    portfolio_id: PortfolioId, session: SessionDep, include_voided: bool = True
) -> TransactionList:
    return service.list_transactions(session, portfolio_id, include_voided=include_voided)


@router.post(
    "/{portfolio_id}/transactions",
    response_model=TransactionOut,
    status_code=201,
    responses=RESPONSES,
    summary="Record a transaction (refused if the ledger would no longer replay)",
)
def add_transaction(
    portfolio_id: PortfolioId, body: TransactionIn, session: SessionDep
) -> TransactionOut:
    return service.add_transaction(session, portfolio_id, body)


@router.post(
    "/{portfolio_id}/transactions/{transaction_id}/void",
    response_model=TransactionOut,
    responses={**RESPONSES, **CONFLICT_RESPONSE},
    summary="Void a transaction. It stays in the ledger, marked void; re-enter a correction.",
)
def void_transaction(
    portfolio_id: PortfolioId,
    transaction_id: Annotated[int, Path(ge=1)],
    body: VoidRequest,
    session: SessionDep,
) -> TransactionOut:
    return service.void_transaction(session, portfolio_id, transaction_id, body)


@router.get(
    "/{portfolio_id}/holdings",
    response_model=Holdings,
    responses=RESPONSES,
    summary="Positions, cash and P&L at the latest close on or before as_of (default today)",
)
def get_holdings(
    portfolio_id: PortfolioId, session: SessionDep, as_of: date | None = None
) -> Holdings:
    return service.holdings(session, portfolio_id, as_of)


@router.get(
    "/{portfolio_id}/performance",
    response_model=Performance,
    responses=RESPONSES,
    summary="Daily value, time-weighted return, XIRR and benchmark comparison",
)
def get_performance(
    portfolio_id: PortfolioId, session: SessionDep, end: date | None = None
) -> Performance:
    return service.portfolio_performance(session, portfolio_id, end)
