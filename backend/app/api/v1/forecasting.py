from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from app.api.deps import SessionDep, require_local_features
from app.schemas.common import LOCAL_ONLY_RESPONSE, NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.forecasting import (
    ForecastAccuracy,
    ForecastCatalog,
    ForecastRunCreate,
    ForecastRunDetail,
    ForecastRunList,
    Target,
)
from app.services import forecasting as service

router = APIRouter(
    prefix="/forecasts", tags=["forecasting"], dependencies=[Depends(require_local_features)]
)
RESPONSES = {**PROBLEM_RESPONSES, **LOCAL_ONLY_RESPONSE}
RESPONSES_WITH_404 = {**RESPONSES, **NOT_FOUND_RESPONSE}
RunId = Annotated[int, Path(ge=1)]


@router.get(
    "/models",
    response_model=ForecastCatalog,
    responses=RESPONSES,
    summary="Forecast targets, models, baselines and allowed horizons",
)
def models() -> ForecastCatalog:
    return service.catalog()


@router.post(
    "/runs",
    response_model=ForecastRunDetail,
    status_code=201,
    responses=RESPONSES_WITH_404,
    summary="Run a model with its baselines, walk-forward, and store the forecast",
)
def create_run(body: ForecastRunCreate, session: SessionDep) -> ForecastRunDetail:
    return service.create_run(session, body)


@router.get(
    "/runs", response_model=ForecastRunList, responses=RESPONSES_WITH_404, summary="Stored runs"
)
def list_runs(
    session: SessionDep,
    target: Target | None = None,
    cik: Annotated[str | None, Query(max_length=10)] = None,
    symbol: Annotated[str | None, Query(min_length=1, max_length=16)] = None,
) -> ForecastRunList:
    return service.list_runs(session, target, cik, symbol)


@router.get(
    "/runs/{run_id}",
    response_model=ForecastRunDetail,
    responses=RESPONSES_WITH_404,
    summary="One run: forecasts, evaluation, scenarios, sensitivity and realized errors",
)
def get_run(run_id: RunId, session: SessionDep) -> ForecastRunDetail:
    return service.get_run(session, run_id)


@router.delete(
    "/runs/{run_id}",
    status_code=204,
    response_class=Response,
    responses=RESPONSES_WITH_404,
    summary="Delete a stored run",
)
def delete_run(run_id: RunId, session: SessionDep) -> Response:
    service.delete_run(session, run_id)
    return Response(status_code=204)


@router.get(
    "/accuracy",
    response_model=ForecastAccuracy,
    responses=RESPONSES,
    summary="Realized errors of stored forecasts, per target and series",
)
def accuracy(session: SessionDep, target: Target | None = None) -> ForecastAccuracy:
    return service.accuracy(session, target)
