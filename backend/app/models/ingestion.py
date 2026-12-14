"""Ingestion run history and data-validation results."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.data_source import DataSource

RUN_STATUSES = ("running", "succeeded", "partial", "failed")
RUN_TYPES = (
    "company_ingest",
    "metadata_refresh",
    "facts_refresh",
    "reprocess",
    "ticker_map_refresh",
    "price_import",
    "price_refresh",
    "rate_import",
    "rate_refresh",
)
# Phase 2 counters on ingestion_runs. Each is a non-negative integer, default 0.
RUN_COUNTERS = (
    "companies_processed",
    "companies_failed",
    "filings_processed",
    "raw_facts_retrieved",
    "raw_facts_inserted",
    "normalized_facts_created",
    "records_skipped",
    "validation_warnings",
    "validation_failures",
    "api_requests",
)
VALIDATION_STATUSES = ("passed", "warning", "failed")


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')", name="status_allowed"
        ),
        CheckConstraint(
            "(status = 'running') = (completed_at IS NULL)", name="completed_at_matches_status"
        ),
        CheckConstraint(
            "completed_at IS NULL OR completed_at >= started_at", name="completed_after_started"
        ),
        CheckConstraint("records_processed >= 0", name="records_processed_non_negative"),
        CheckConstraint(
            "records_failed >= 0 AND records_failed <= records_processed",
            name="records_failed_within_processed",
        ),
        CheckConstraint(
            "error_summary IS NULL OR length(error_summary) <= 2000", name="error_summary_length"
        ),
        CheckConstraint(
            "jsonb_typeof(execution_metadata) = 'object'", name="execution_metadata_is_object"
        ),
        CheckConstraint(
            "run_type IS NULL OR run_type IN ('company_ingest', 'metadata_refresh', "
            "'facts_refresh', 'reprocess', 'ticker_map_refresh', 'price_import', "
            "'price_refresh', 'rate_import', 'rate_refresh')",
            name="run_type_allowed",
        ),
        CheckConstraint(
            " AND ".join(f"{name} >= 0" for name in RUN_COUNTERS), name="counters_non_negative"
        ),
        CheckConstraint(
            "companies_failed <= companies_processed", name="companies_failed_within_processed"
        ),
        Index("ix_ingestion_runs_started_at", text("started_at DESC")),
        Index("ix_ingestion_runs_source_started", "data_source_id", text("started_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    data_source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("data_sources.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    records_processed: Mapped[int] = mapped_column(Integer, server_default="0")
    records_failed: Mapped[int] = mapped_column(Integer, server_default="0")
    error_summary: Mapped[str | None] = mapped_column(Text)
    execution_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    run_type: Mapped[str | None] = mapped_column(Text)
    companies_processed: Mapped[int] = mapped_column(Integer, server_default="0")
    companies_failed: Mapped[int] = mapped_column(Integer, server_default="0")
    filings_processed: Mapped[int] = mapped_column(Integer, server_default="0")
    raw_facts_retrieved: Mapped[int] = mapped_column(Integer, server_default="0")
    raw_facts_inserted: Mapped[int] = mapped_column(Integer, server_default="0")
    normalized_facts_created: Mapped[int] = mapped_column(Integer, server_default="0")
    records_skipped: Mapped[int] = mapped_column(Integer, server_default="0")
    validation_warnings: Mapped[int] = mapped_column(Integer, server_default="0")
    validation_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    api_requests: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    data_source: Mapped[DataSource] = relationship()
    validation_results: Mapped[list[ValidationResult]] = relationship(
        back_populates="ingestion_run",
        order_by="ValidationResult.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ValidationResult(Base):
    __tablename__ = "validation_results"
    __table_args__ = (
        CheckConstraint("status IN ('passed', 'warning', 'failed')", name="status_allowed"),
        CheckConstraint("validation_type ~ '^[a-z0-9_]{2,64}$'", name="validation_type_format"),
        CheckConstraint("affected_records >= 0", name="affected_records_non_negative"),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_is_object"),
        Index("ix_validation_results_type_status", "validation_type", "status"),
        Index("ix_validation_results_cik_status", "cik", "status"),
        Index("ix_validation_results_security_status", "security_id", "status"),
        CheckConstraint(
            "subject_type IS NULL OR subject_type IN ('company', 'filing', 'raw_fact', "
            "'normalized_fact', 'source_document', 'security', 'market_price', "
            "'reference_rate')",
            name="subject_type_allowed",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ingestion_run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="CASCADE"), index=True
    )
    validation_type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    affected_records: Mapped[int] = mapped_column(Integer, server_default="0")
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    cik: Mapped[str | None] = mapped_column(Text, ForeignKey("companies.cik", ondelete="CASCADE"))
    subject_type: Mapped[str | None] = mapped_column(Text)
    security_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("securities.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    ingestion_run: Mapped[IngestionRun] = relationship(back_populates="validation_results")
