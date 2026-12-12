from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import SessionDep
from app.schemas.analytics import Comparison, View
from app.schemas.common import NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.services import analytics

router = APIRouter(prefix="/comparisons", tags=["comparisons"])


@router.get(
    "",
    response_model=Comparison,
    responses={**PROBLEM_RESPONSES, **NOT_FOUND_RESPONSE},
    summary="Compare 2–6 companies by fiscal period, with alignment warnings",
)
def compare(
    session: SessionDep,
    ciks: Annotated[
        str,
        Query(
            pattern=r"^[A-Za-z0-9, ]{1,120}$",
            description="Comma-separated CIKs, 2 to 6 companies",
        ),
    ],
    view: View = "annual",
    metrics: Annotated[
        str | None,
        Query(pattern=r"^[a-z0-9_,]{1,600}$", description="Metric ids, or 'all' (default)"),
    ] = None,
    fiscal_year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] | None = None,
) -> Comparison:
    return analytics.comparison(session, ciks, view, metrics, fiscal_year, fiscal_period)
