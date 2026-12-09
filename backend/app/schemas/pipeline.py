from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.schemas.common import PageMeta

RunStatus = Literal["running", "succeeded", "partial", "failed"]
ValidationStatus = Literal["passed", "warning", "failed"]


class IngestionRunOut(BaseModel):
    id: int
    data_source_id: int
    data_source_code: str
    status: RunStatus
    started_at: datetime
    completed_at: datetime | None
    records_processed: int
    records_failed: int
    error_summary: str | None
    execution_metadata: dict[str, Any]


class ValidationResultOut(BaseModel):
    id: int
    validation_type: str
    status: ValidationStatus
    affected_records: int
    message: str
    details: dict[str, Any]
    created_at: datetime


class IngestionRunDetail(IngestionRunOut):
    validation_results: list[ValidationResultOut]


class IngestionRunPage(PageMeta):
    items: list[IngestionRunOut]
