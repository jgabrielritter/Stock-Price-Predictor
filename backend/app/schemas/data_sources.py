from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.pipeline import RunStatus


class LastRun(BaseModel):
    id: int
    status: RunStatus
    started_at: datetime
    completed_at: datetime | None


class RecordCounts(BaseModel):
    companies: int
    filings: int
    raw_facts: int
    normalized_facts: int
    ticker_map_entries: int


class RunError(BaseModel):
    run_id: int
    status: RunStatus
    completed_at: datetime | None
    error_summary: str


class OpenValidationIssues(BaseModel):
    warning: int
    failed: int
    companies_affected: int


class SourceFreshness(BaseModel):
    latest_period_end: date | None
    oldest_facts_retrieved_at: datetime | None
    newest_facts_retrieved_at: datetime | None
    stale_companies: int = Field(
        description="Registered companies whose financial facts were retrieved more than "
        "SEC_FACTS_MAX_AGE_DAYS ago"
    )
    companies_without_facts: int = Field(
        description="Registered companies with no retrieved financial facts (SEC has no "
        "companyfacts for them, or facts were never requested). Not counted as stale."
    )
    max_age_days: int


class PriceCounts(BaseModel):
    securities: int = Field(description="Securities with at least one price from this source")
    prices: int
    first_date: date | None
    last_date: date | None
    warning_rows: int = Field(description="Stored rows flagged by a validation warning")


class RateCounts(BaseModel):
    series: list[str] = Field(description="Series codes with at least one stored observation")
    observations: int
    first_date: date | None
    last_date: date | None
    warning_rows: int = Field(description="Stored rows flagged by a validation warning")


class DataSourceStatus(BaseModel):
    ingestion: Literal["not_implemented", "disabled", "ready"] = Field(
        description=(
            "not_implemented: no ingestion job exists yet in this build. disabled: a job exists "
            "but the source is switched off. ready: a job exists and the source is enabled."
        )
    )
    configuration: Literal["complete", "incomplete"]
    configuration_messages: list[str]
    data_available: bool = Field(
        description="True if at least one run has succeeded or stored records exist for the source."
    )
    last_run: LastRun | None
    last_successful_run_at: datetime | None
    retrieval_health: Literal["unknown", "ok", "degraded", "failing"] = Field(
        description="From the latest completed run only: unknown (no completed run), ok "
        "(succeeded), degraded (partial), failing (failed). Reaching the FinSight API says "
        "nothing about the provider."
    )
    retrieval_health_reason: str
    last_attempted_retrieval_at: datetime | None = Field(
        description="Start of the latest run that contacted the provider"
    )
    last_successful_retrieval_at: datetime | None = Field(
        description="Latest time a provider document was retrieved successfully"
    )
    record_counts: RecordCounts | None = Field(
        description="Stored records; null for sources without stored data tables"
    )
    open_validation_issues: OpenValidationIssues | None
    freshness: SourceFreshness | None
    price_counts: PriceCounts | None = Field(
        default=None, description="Stored prices; null for sources that are not price sources"
    )
    rate_counts: RateCounts | None = Field(
        default=None,
        description="Stored reference rates; null for sources that are not rate sources",
    )
    recent_errors: list[RunError]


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
