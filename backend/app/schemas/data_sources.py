from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.pipeline import RunStatus


class LastRun(BaseModel):
    id: int
    status: RunStatus
    started_at: datetime
    completed_at: datetime | None


class DataSourceStatus(BaseModel):
    ingestion: Literal["not_implemented", "disabled", "ready"] = Field(
        description=(
            "not_implemented: no ingestion job exists yet in this build. disabled: a job exists "
            "but the source is switched off. ready: a job exists and the source is enabled."
        )
    )
    configuration: Literal["complete", "incomplete"]
    configuration_messages: list[str]
    data_available: bool = Field(description="True only if at least one run has succeeded.")
    last_run: LastRun | None
    last_successful_run_at: datetime | None


class DataSourceOut(BaseModel):
    id: int
    code: str
    provider: str
    source_name: str
    source_type: str
    enabled: bool
    configuration: dict[str, Any] = Field(
        description="Non-secret metadata only. Credentials are never stored here."
    )
    created_at: datetime
    updated_at: datetime
    status: DataSourceStatus


class DataSourceList(BaseModel):
    items: list[DataSourceOut]
