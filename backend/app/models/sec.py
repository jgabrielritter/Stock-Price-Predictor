"""SEC EDGAR company registry, filings, raw facts and normalized facts (Phase 2).

Design notes (full detail in docs/DATA_DICTIONARY.md and docs/SEC_INGESTION.md):

* ``companies.cik`` (10-digit, zero-padded text) is the primary key. Tickers and names are
  history rows in ``company_identifiers`` and never identify a company.
* Each retrieved SEC document is stored once per distinct content hash in
  ``sec_source_documents`` (gzip-compressed exact bytes). Raw facts point at the document they
  were first read from instead of copying the payload into every row.
* ``sec_raw_facts`` is append-only. Re-ingestion inserts only facts not seen before (identity:
  ``fact_key``). Only SEC's ``frame`` attribute, which SEC reassigns between filings, is updated.
* ``normalized_facts`` are derived rows keyed by ``natural_key`` (includes the normalization
  version). Lineage to raw facts lives in ``normalized_fact_sources``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

CIK_CHECK = "cik ~ '^[0-9]{10}$'"
ACCESSION_CHECK = "accession_number ~ '^[0-9]{10}-[0-9]{2}-[0-9]{6}$'"


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint(CIK_CHECK, name="cik_format"),
        CheckConstraint(
            "fiscal_year_end IS NULL OR fiscal_year_end ~ '^[0-9]{4}$'",
            name="fiscal_year_end_format",
        ),
        CheckConstraint("jsonb_typeof(tickers) = 'array'", name="tickers_is_array"),
        CheckConstraint("jsonb_typeof(exchanges) = 'array'", name="exchanges_is_array"),
        CheckConstraint("jsonb_typeof(entity_metadata) = 'object'", name="metadata_is_object"),
        CheckConstraint(
            "last_ingestion_status IS NULL OR last_ingestion_status IN "
            "('succeeded', 'partial', 'failed')",
            name="last_ingestion_status_allowed",
        ),
    )

    cik: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(Text)
    sic_code: Mapped[str | None] = mapped_column(Text)
    sic_description: Mapped[str | None] = mapped_column(Text)
    fiscal_year_end: Mapped[str | None] = mapped_column(Text)
    state_of_incorporation: Mapped[str | None] = mapped_column(Text)
    tickers: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    exchanges: Mapped[list[str | None]] = mapped_column(JSONB, server_default="[]")
    entity_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    reporting_taxonomies: Mapped[list[str] | None] = mapped_column(JSONB)
    latest_filing_date: Mapped[date | None] = mapped_column(Date)
    latest_period_end: Mapped[date | None] = mapped_column(Date)
    metadata_retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    facts_retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    facts_sha256: Mapped[str | None] = mapped_column(Text)
    normalization_version: Mapped[str | None] = mapped_column(Text)
    last_ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    last_ingestion_status: Mapped[str | None] = mapped_column(Text)
    last_successful_ingestion_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CompanyIdentifier(Base):
    """History of tickers and names observed for a company. Rows are never deleted."""

    __tablename__ = "company_identifiers"
    __table_args__ = (
        CheckConstraint("identifier_type IN ('ticker', 'name')", name="identifier_type_allowed"),
        CheckConstraint(
            "source IN ('sec_submissions', 'sec_submissions_former_names', "
            "'sec_company_tickers_exchange')",
            name="source_allowed",
        ),
        Index("ix_company_identifiers_value", "value"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    natural_key: Mapped[str] = mapped_column(Text, unique=True)
    cik: Mapped[str] = mapped_column(
        Text, ForeignKey("companies.cik", ondelete="CASCADE"), index=True
    )
    identifier_type: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    exchange: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, server_default="true")
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SecTickerMapEntry(Base):
    """SEC company_tickers_exchange.json reference map (all listed companies, not ingested)."""

    __tablename__ = "sec_ticker_map"
    __table_args__ = (
        CheckConstraint(CIK_CHECK, name="cik_format"),
        Index("ix_sec_ticker_map_ticker", "ticker"),
        Index("ix_sec_ticker_map_cik", "cik"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    natural_key: Mapped[str] = mapped_column(Text, unique=True)
    cik: Mapped[str] = mapped_column(Text)
    ticker: Mapped[str] = mapped_column(Text)
    exchange: Mapped[str | None] = mapped_column(Text)
    company_name: Mapped[str] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, server_default="true")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_document_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sec_source_documents.id", ondelete="SET NULL")
    )


class SecSourceDocument(Base):
    __tablename__ = "sec_source_documents"
    __table_args__ = (
        CheckConstraint(
            "document_type IN ('submissions', 'submissions_page', 'companyfacts', "
            "'company_tickers_exchange')",
            name="document_type_allowed",
        ),
        CheckConstraint("cik IS NULL OR cik ~ '^[0-9]{10}$'", name="cik_format"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("byte_size >= 0", name="byte_size_non_negative"),
        Index("ix_sec_source_documents_cik_type", "cik", "document_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    natural_key: Mapped[str] = mapped_column(Text, unique=True)
    document_type: Mapped[str] = mapped_column(Text)
    cik: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    byte_size: Mapped[int] = mapped_column(BigInteger)
    content_encoding: Mapped[str] = mapped_column(Text, server_default="gzip")
    payload: Mapped[bytes] = mapped_column(LargeBinary)
    http_last_modified: Mapped[str | None] = mapped_column(Text)
    first_retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    last_ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )


class SecFiling(Base):
    __tablename__ = "sec_filings"
    __table_args__ = (
        CheckConstraint(ACCESSION_CHECK, name="accession_format"),
        CheckConstraint(
            "record_source IN ('submissions', 'companyfacts')", name="record_source_allowed"
        ),
        CheckConstraint("jsonb_typeof(filing_metadata) = 'object'", name="metadata_is_object"),
        Index("uq_sec_filings_cik_accession", "cik", "accession_number", unique=True),
        Index("ix_sec_filings_cik_filing_date", "cik", "filing_date"),
        Index("ix_sec_filings_form", "form"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    cik: Mapped[str] = mapped_column(Text, ForeignKey("companies.cik", ondelete="RESTRICT"))
    accession_number: Mapped[str] = mapped_column(Text)
    form: Mapped[str] = mapped_column(Text)
    filing_date: Mapped[date] = mapped_column(Date)
    report_date: Mapped[date | None] = mapped_column(Date)
    acceptance_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    primary_document: Mapped[str | None] = mapped_column(Text)
    primary_document_description: Mapped[str | None] = mapped_column(Text)
    is_amendment: Mapped[bool] = mapped_column(Boolean)
    is_xbrl: Mapped[bool | None] = mapped_column(Boolean)
    is_inline_xbrl: Mapped[bool | None] = mapped_column(Boolean)
    archive_url: Mapped[str] = mapped_column(Text)
    record_source: Mapped[str] = mapped_column(Text)
    filing_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    first_ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class XbrlConcept(Base):
    """Label and description SEC publishes for each concept (stored once, not per fact)."""

    __tablename__ = "xbrl_concepts"
    __table_args__ = (
        Index("uq_xbrl_concepts_taxonomy_concept", "taxonomy", "concept", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    taxonomy: Mapped[str] = mapped_column(Text)
    concept: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SecRawFact(Base):
    __tablename__ = "sec_raw_facts"
    __table_args__ = (
        CheckConstraint(CIK_CHECK, name="cik_format"),
        CheckConstraint(ACCESSION_CHECK, name="accession_format"),
        CheckConstraint("period_start IS NULL OR period_start <= period_end", name="period_order"),
        CheckConstraint("fact_key ~ '^[0-9a-f]{64}$'", name="fact_key_format"),
        Index("ix_sec_raw_facts_cik_concept", "cik", "taxonomy", "concept"),
        Index("ix_sec_raw_facts_cik_period_end", "cik", "period_end"),
        Index("ix_sec_raw_facts_filing_id", "filing_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fact_key: Mapped[str] = mapped_column(Text, unique=True)
    cik: Mapped[str] = mapped_column(Text, ForeignKey("companies.cik", ondelete="RESTRICT"))
    filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sec_filings.id", ondelete="RESTRICT")
    )
    accession_number: Mapped[str] = mapped_column(Text)
    taxonomy: Mapped[str] = mapped_column(Text)
    concept: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    fiscal_period: Mapped[str | None] = mapped_column(Text)
    form: Mapped[str] = mapped_column(Text)
    filed_date: Mapped[date] = mapped_column(Date)
    frame: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    source_document_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sec_source_documents.id", ondelete="RESTRICT")
    )
    first_ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class NormalizedFact(Base):
    __tablename__ = "normalized_facts"
    __table_args__ = (
        CheckConstraint(CIK_CHECK, name="cik_format"),
        CheckConstraint(
            "statement IN ('income_statement', 'balance_sheet', 'cash_flow_statement')",
            name="statement_allowed",
        ),
        CheckConstraint("period_type IN ('duration', 'instant')", name="period_type_allowed"),
        CheckConstraint(
            "frequency IN ('annual', 'quarterly', 'year_to_date', 'point_in_time')",
            name="frequency_allowed",
        ),
        CheckConstraint("fiscal_period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4')", name="fiscal_period"),
        CheckConstraint(
            "(period_type = 'instant') = (period_start IS NULL)", name="instant_has_no_start"
        ),
        CheckConstraint("period_start IS NULL OR period_start <= period_end", name="period_order"),
        CheckConstraint(
            "validation_status IN ('valid', 'warning', 'invalid')",
            name="validation_status_allowed",
        ),
        CheckConstraint(
            "value IS NOT NULL OR validation_status = 'invalid'", name="null_value_only_invalid"
        ),
        CheckConstraint("jsonb_typeof(validation_messages) = 'array'", name="messages_is_array"),
        Index("ix_normalized_facts_cik_metric", "cik", "metric", "period_end"),
        Index("ix_normalized_facts_cik_version", "cik", "normalization_version"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    natural_key: Mapped[str] = mapped_column(Text, unique=True)
    cik: Mapped[str] = mapped_column(Text, ForeignKey("companies.cik", ondelete="RESTRICT"))
    metric: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)
    period_type: Mapped[str] = mapped_column(Text)
    frequency: Mapped[str] = mapped_column(Text)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    fiscal_period: Mapped[str] = mapped_column(Text)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    unit: Mapped[str] = mapped_column(Text)
    currency: Mapped[str | None] = mapped_column(Text)
    value: Mapped[Decimal | None] = mapped_column(Numeric)
    derivation: Mapped[str] = mapped_column(Text)
    concept: Mapped[str | None] = mapped_column(Text)
    selected_filing_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sec_filings.id", ondelete="RESTRICT")
    )
    selected_accession: Mapped[str | None] = mapped_column(Text)
    selected_filed_date: Mapped[date | None] = mapped_column(Date)
    first_reported_accession: Mapped[str | None] = mapped_column(Text)
    first_reported_value: Mapped[Decimal | None] = mapped_column(Numeric)
    is_restated: Mapped[bool] = mapped_column(Boolean, server_default="false")
    restatement_type: Mapped[str] = mapped_column(Text, server_default="none")
    observation_count: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    distinct_value_count: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    selection_policy: Mapped[str] = mapped_column(Text)
    normalization_version: Mapped[str] = mapped_column(Text)
    mapping_version: Mapped[str] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(Text)
    validation_messages: Mapped[list[dict[str, str]]] = mapped_column(JSONB, server_default="[]")
    derivation_details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    ingestion_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ingestion_runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NormalizedFactSource(Base):
    __tablename__ = "normalized_fact_sources"
    __table_args__ = (
        CheckConstraint(
            "role IN ('selected', 'alternative', 'minuend', 'subtrahend', 'component')",
            name="role_allowed",
        ),
        Index("ix_normalized_fact_sources_raw_fact_id", "raw_fact_id"),
    )

    normalized_fact_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("normalized_facts.id", ondelete="CASCADE"), primary_key=True
    )
    raw_fact_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sec_raw_facts.id", ondelete="RESTRICT"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Text, primary_key=True)
