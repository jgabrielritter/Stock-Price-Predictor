from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import SessionDep
from app.schemas.common import NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.pipeline import IngestionRunDetail, IngestionRunPage, RunStatus
from app.services.pipeline import get_run, list_runs

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


@router.get(
    "/runs",
    response_model=IngestionRunPage,
    responses={**PROBLEM_RESPONSES, **NOT_FOUND_RESPONSE},
    summary="Ingestion run history, newest first",
)
def get_runs(
    session: SessionDep,
    data_source: Annotated[str | None, Query(pattern=r"^[a-z0-9_]{2,64}$")] = None,
    status: Annotated[RunStatus | None, Query()] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> IngestionRunPage:
    return list_runs(
        session, data_source=data_source, status=status, page=page, page_size=page_size
    )


@router.get(
    "/runs/{run_id}",
    response_model=IngestionRunDetail,
    responses={**PROBLEM_RESPONSES, **NOT_FOUND_RESPONSE},
    summary="One ingestion run with its validation results",
)
def get_run_detail(session: SessionDep, run_id: Annotated[int, Path(ge=1)]) -> IngestionRunDetail:
    return get_run(session, run_id)
