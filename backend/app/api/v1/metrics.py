from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.analytics.financial_metrics import (
    METRIC_DEFINITIONS,
    MetricCategory,
    get_metric_definition,
)
from app.core.errors import NotFoundError
from app.core.version import METHODOLOGY_VERSION
from app.schemas.common import NOT_FOUND_RESPONSE
from app.schemas.metrics import MetricDefinitionList, MetricDefinitionOut

router = APIRouter(prefix="/metrics", tags=["metrics"])

DEFINITIONS_NOTE = (
    "Definitions only; no values are returned by this endpoint. Values for an ingested "
    "company are at /api/v1/companies/{cik}/metrics and /api/v1/comparisons."
)


@router.get(
    "/definitions",
    response_model=MetricDefinitionList,
    summary="Financial metric definitions (formulas, inputs, limitations)",
)
def list_metric_definitions(
    category: Annotated[MetricCategory | None, Query()] = None,
) -> MetricDefinitionList:
    items = [
        MetricDefinitionOut.from_definition(definition)
        for definition in METRIC_DEFINITIONS.values()
        if category is None or definition.category == category
    ]
    return MetricDefinitionList(
        methodology_version=METHODOLOGY_VERSION,
        count=len(items),
        note=DEFINITIONS_NOTE,
        items=items,
    )


@router.get(
    "/definitions/{metric_id}",
    response_model=MetricDefinitionOut,
    responses=NOT_FOUND_RESPONSE,
    summary="One metric definition",
)
def get_metric(
    metric_id: Annotated[str, Path(pattern=r"^[a-z0-9_]{1,64}$")],
) -> MetricDefinitionOut:
    definition = get_metric_definition(metric_id)
    if definition is None:
        raise NotFoundError(f"No metric is defined with id '{metric_id}'.")
    return MetricDefinitionOut.from_definition(definition)
