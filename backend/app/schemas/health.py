from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ConfigurationIssueOut(BaseModel):
    setting: str = Field(description="Environment variable name. Values are never returned.")
    severity: Literal["warning", "error"]
    message: str
    required_for: str


class ConfigurationStatus(BaseModel):
    status: Literal["complete", "incomplete"]
    issues: list[ConfigurationIssueOut]


class ApiHealth(BaseModel):
    """Liveness of the API process only. It says nothing about the database or data."""

    status: Literal["ok"]
    service: str
    version: str
    methodology_version: str
    environment: str
    build_sha: str | None
    checked_at: datetime
    configuration: ConfigurationStatus
    scope_note: str


DatabaseHealthStatus = Literal[
    "healthy", "not_configured", "unavailable", "migrations_pending", "schema_mismatch"
]


class DatabaseConnectivity(BaseModel):
    configured: bool
    reachable: bool | None = Field(description="null when the database is not configured")
    latency_ms: float | None
    server_version: str | None
    error: str | None = Field(description="Error class only; connection details are not exposed")


class MigrationStatus(BaseModel):
    current_revision: str | None
    head_revision: str | None
    up_to_date: bool | None = Field(description="null when the database could not be checked")


class DatabaseHealth(BaseModel):
    status: DatabaseHealthStatus
    detail: str
    checked_at: datetime
    database: DatabaseConnectivity
    migrations: MigrationStatus
