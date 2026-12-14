"""Shared response shapes."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, PlainSerializer


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """RFC 9457 problem details. Served with media type application/problem+json."""

    type: str = Field(examples=["urn:finsight:problem:not-found"])
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None
    request_id: str | None = None
    errors: list[ValidationIssue] | None = None
    problems: list[str] | None = Field(
        default=None, description="Every problem found in a rejected price or rate file, with lines"
    )


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int


PROBLEM_RESPONSES: dict[int | str, dict[str, object]] = {
    422: {"model": Problem, "description": "Invalid request parameters"},
    503: {"model": Problem, "description": "Database not configured or unavailable"},
}
NOT_FOUND_RESPONSE: dict[int | str, dict[str, object]] = {
    404: {"model": Problem, "description": "Resource not found"}
}
LOCAL_ONLY_RESPONSE: dict[int | str, dict[str, object]] = {
    403: {
        "model": Problem,
        "description": "Portfolio, price, rate and risk features are off outside a development "
        "or test environment (no login exists yet)",
    }
}
CONFLICT_RESPONSE: dict[int | str, dict[str, object]] = {
    409: {"model": Problem, "description": "Conflicts with the current state"}
}


# Exact decimals go over the wire as plain strings. ``str(Decimal)`` would switch to scientific
# notation for zero or very small values at high precision ("0E-10", "1.2E-7"); this never does.
PlainDecimal = Annotated[
    Decimal, PlainSerializer(lambda value: format(value, "f"), return_type=str, when_used="json")
]
