"""Company registry, filings, normalized facts, lineage and data-quality responses."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import PageMeta
from app.schemas.pipeline import ValidationResultOut

Number = int | float
Frequency = Literal["annual", "quarterly", "year_to_date", "point_in_time"]
Statement = Literal["income_statement", "balance_sheet", "cash_flow_statement"]
ObservationStatus = Literal["valid", "warning", "invalid"]


class Freshness(BaseModel):
    data_source: Literal["sec_edgar"] = "sec_edgar"
    metadata_retrieved_at: datetime | None
    facts_retrieved_at: datetime | None
    latest_filing_date: date | None
    latest_period_end: date | None
    is_stale: bool = Field(
        description="True when facts were retrieved more than SEC_FACTS_MAX_AGE_DAYS ago. False "
        "when no facts were ever retrieved: see facts_retrieved_at."
    )


class CompanySummary(BaseModel):
    cik: str = Field(description="10-digit zero-padded SEC Central Index Key")
    name: str
    tickers: list[str]
    exchanges: list[str | None]
    sic_code: str | None
    sic_description: str | None
    fiscal_year_end: str | None = Field(description="MMDD")
    filing_count: int
    normalized_fact_count: int
    latest_filing_date: date | None
    latest_period_end: date | None
    last_ingestion_status: Literal["succeeded", "partial", "failed"] | None
    last_successful_ingestion_at: datetime | None
    facts_retrieved_at: datetime | None


class CompanyPage(PageMeta):
    items: list[CompanySummary]


class IdentifierOut(BaseModel):
    identifier_type: Literal["ticker", "name"]
    value: str
    exchange: str | None
    source: str
    is_current: bool
    valid_from: date | None
    valid_to: date | None
    first_seen_at: datetime
    last_seen_at: datetime


class StatementAvailability(BaseModel):
    statement: Statement
    metrics_total: int
    metrics_available: list[str]
    metrics_missing: list[str]
    observation_count: int
    latest_period_end: date | None


class FilingOut(BaseModel):
    id: int
    accession_number: str
    form: str
    filing_date: date
    report_date: date | None
    acceptance_datetime: datetime | None
    primary_document: str | None
    primary_document_description: str | None
    is_amendment: bool
    is_xbrl: bool | None
    is_inline_xbrl: bool | None
    archive_url: str
    record_source: Literal["submissions", "companyfacts"] = Field(
        description="submissions: listed in the company's submissions. companyfacts: an older "
        "filing known only from facts that cite it (form and filing date only)."
    )
    raw_fact_count: int


class FilingPage(PageMeta):
    items: list[FilingOut]


class CompanyProfile(CompanySummary):
    entity_type: str | None
    state_of_incorporation: str | None
    entity_metadata: dict[str, Any]
    reporting_taxonomies: list[str] | None
    normalization_version: str | None
    metadata_retrieved_at: datetime | None
    identifiers: list[IdentifierOut]
    latest_filings: list[FilingOut]
    statements: list[StatementAvailability]
    freshness: Freshness
    sec_company_url: str


class FactSourceRef(BaseModel):
    accession_number: str | None
    form: str | None
    filed_date: date | None
    filing_url: str | None


class NormalizedFactOut(BaseModel):
    id: int
    metric: str
    metric_display_name: str
    statement: Statement
    period_type: Literal["duration", "instant"]
    frequency: Frequency
    fiscal_year: int
    fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"]
    period_start: date | None
    period_end: date
    unit: str
    currency: str | None
    value: Number | None = Field(description="Unrounded. null only when validation is invalid.")
    derivation: str
    concept: str | None = Field(description="taxonomy:concept for reported values")
    is_restated: bool
    restatement_type: str
    observation_count: int
    validation_status: ObservationStatus
    validation_messages: list[dict[str, str]]
    normalization_version: str
    source: FactSourceRef


class FactPage(PageMeta):
    normalization_version: str
    items: list[NormalizedFactOut]


class SourceDocumentRef(BaseModel):
    id: int
    document_type: str
    url: str
    sha256: str
    first_retrieved_at: datetime
    last_retrieved_at: datetime


class RawFactOut(BaseModel):
    id: int
    taxonomy: str
    concept: str
    concept_label: str | None
    unit: str
    value: Number = Field(description="Exactly as published by SEC")
    period_start: date | None
    period_end: date
    filing_fiscal_year: int | None = Field(description="SEC fy: the filing's fiscal year label")
    filing_fiscal_period: str | None = Field(description="SEC fp: the filing's period label")
    form: str
    filed_date: date
    accession_number: str
    frame: str | None
    extra: dict[str, Any] | None
    ingested_at: datetime
    source_document: SourceDocumentRef


class LineageEntry(BaseModel):
    role: Literal["selected", "alternative", "minuend", "subtrahend", "component"]
    raw_fact: RawFactOut
    filing: FilingOut


class NormalizationHistoryEntry(BaseModel):
    id: int
    normalization_version: str
    value: Number | None
    derivation: str
    validation_status: ObservationStatus
    updated_at: datetime


class FactLineage(BaseModel):
    fact: NormalizedFactOut
    selection_policy: str
    derivation_details: dict[str, Any]
    first_reported_value: Number | None
    first_reported_accession: str | None
    lineage: list[LineageEntry]
    normalization_history: list[NormalizationHistoryEntry]
    attribution: str


class MetricAvailability(BaseModel):
    metric: str
    display_name: str
    statement: Statement
    status: Literal["available", "unavailable"]
    observation_count: int
    annual_count: int
    quarterly_count: int
    latest_period_end: date | None
    warning_count: int
    invalid_count: int


class UnmappedConcept(BaseModel):
    taxonomy: str
    concept: str
    label: str | None
    fact_count: int
    status: Literal["unmapped", "excluded"]
    reason: str | None


class DataQualityReport(BaseModel):
    cik: str
    normalization_version: str
    mapping_version: str
    raw_fact_count: int
    mapped_raw_fact_count: int
    unmapped_raw_fact_count: int
    normalized_fact_count: int
    observation_status: dict[str, int] = Field(description="valid / warning / invalid counts")
    completeness: float | None = Field(
        description="Share of standardized metrics with at least one observation (0-1); null "
        "when no facts were ingested."
    )
    metrics: list[MetricAvailability]
    missing_metrics: list[str]
    statements: list[StatementAvailability]
    unmapped_concepts: list[UnmappedConcept]
    unmapped_concept_total: int
    latest_run_id: int | None
    validation_results: list[ValidationResultOut]
    freshness: Freshness
    notes: list[str]


class MetricDefinitionRef(BaseModel):
    code: str
    display_name: str
    statement: Statement
    period_type: Literal["duration", "instant"]
    unit_kind: str
    additive: bool
    description: str
    derivation: str | None


class ConceptMappingOut(BaseModel):
    metric: str
    taxonomy: str
    concept: str
    priority: int
    status: Literal["active", "excluded"]
    accounting_meaning: str
    applicability_notes: str
    mapping_version: str


class MappingRegistry(BaseModel):
    mapping_version: str
    normalization_version: str
    metrics: list[MetricDefinitionRef]
    mappings: list[ConceptMappingOut]
