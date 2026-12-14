from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import PageMeta

RunStatus = Literal["running", "succeeded", "partial", "failed"]
RunType = Literal[
    "company_ingest",
    "metadata_refresh",
    "facts_refresh",
    "reprocess",
    "ticker_map_refresh",
    "price_import",
    "price_refresh",
    "rate_import",
    "rate_refresh",
]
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
    run_type: RunType | None
    duration_seconds: float | None = Field(description="null while the run is in progress")
    companies_processed: int
    companies_failed: int
    filings_processed: int
    raw_facts_retrieved: int = Field(description="Facts read from SEC, including duplicates")
    raw_facts_inserted: int = Field(description="Facts stored for the first time")
    normalized_facts_created: int
    records_skipped: int = Field(
        description="Exact duplicates and facts already stored by an earlier run"
    )
    validation_warnings: int
    validation_failures: int
    api_requests: int


class ValidationResultOut(BaseModel):
    id: int
    validation_type: str
    status: ValidationStatus
    affected_records: int
    message: str
    details: dict[str, Any]
    created_at: datetime
    cik: str | None = None
    subject_type: str | None = None


class IngestionRunDetail(IngestionRunOut):
    validation_results: list[ValidationResultOut]


class IngestionRunPage(PageMeta):
    items: list[IngestionRunOut]
