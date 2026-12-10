"""Company registry, filings, normalized facts, lineage and data quality (DB -> schema)."""

from __future__ import annotations

import contextlib
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.ingestion.sec.client import companyfacts_url
from app.ingestion.sec.parsers import normalize_cik
from app.models import (
    Company,
    CompanyIdentifier,
    NormalizedFact,
    NormalizedFactSource,
    SecFiling,
    SecRawFact,
    SecSourceDocument,
    ValidationResult,
    XbrlConcept,
)
from app.reference.sec_mappings import (
    CONCEPT_MAPPINGS,
    MAPPING_VERSION,
    METRICS,
    NORMALIZATION_VERSION,
    STATEMENTS,
    excluded_concepts,
    mapped_concepts,
)
from app.schemas.companies import (
    CompanyPage,
    CompanyProfile,
    CompanySummary,
    ConceptMappingOut,
    DataQualityReport,
    FactLineage,
    FactPage,
    FactSourceRef,
    FilingOut,
    FilingPage,
    Freshness,
    IdentifierOut,
    LineageEntry,
    MappingRegistry,
    MetricAvailability,
    MetricDefinitionRef,
    NormalizationHistoryEntry,
    NormalizedFactOut,
    RawFactOut,
    SourceDocumentRef,
    StatementAvailability,
    UnmappedConcept,
)
from app.schemas.pipeline import ValidationResultOut

SEC_ATTRIBUTION = "Source: U.S. Securities and Exchange Commission, EDGAR"
CompanySort = Literal["name", "cik", "latest_filing_date", "last_ingested"]
UNMAPPED_LIMIT = 100


def to_number(value: Decimal | None) -> int | float | None:
    """JSON number without rounding: integers stay integers, others become float."""
    if value is None:
        return None
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def parse_cik_param(value: str) -> str:
    try:
        return normalize_cik(value)
    except ValueError as exc:
        raise NotFoundError(f"'{value}' is not a valid SEC CIK.") from exc


def _company(session: Session, cik: str) -> Company:
    company = session.get(Company, parse_cik_param(cik))
    if company is None:
        raise NotFoundError(f"No company with CIK {parse_cik_param(cik)} is registered.")
    return company


def _freshness(company: Company, settings: Settings) -> Freshness:
    retrieved = company.facts_retrieved_at
    stale = retrieved is None or datetime.now(UTC) - retrieved > timedelta(
        days=settings.sec_facts_max_age_days
    )
    return Freshness(
        metadata_retrieved_at=company.metadata_retrieved_at,
        facts_retrieved_at=retrieved,
        latest_filing_date=company.latest_filing_date,
        latest_period_end=company.latest_period_end,
        is_stale=stale,
    )


# --------------------------------------------------------------------------- companies


def list_companies(
    session: Session,
    *,
    q: str | None,
    sort: CompanySort,
    page: int,
    page_size: int,
) -> CompanyPage:
    filing_counts = (
        select(SecFiling.cik, func.count().label("n")).group_by(SecFiling.cik).subquery()
    )
    fact_counts = (
        select(NormalizedFact.cik, func.count().label("n"))
        .where(NormalizedFact.normalization_version == NORMALIZATION_VERSION)
        .group_by(NormalizedFact.cik)
        .subquery()
    )
    query = (
        select(
            Company,
            func.coalesce(filing_counts.c.n, 0),
            func.coalesce(fact_counts.c.n, 0),
        )
        .outerjoin(filing_counts, filing_counts.c.cik == Company.cik)
        .outerjoin(fact_counts, fact_counts.c.cik == Company.cik)
    )
    if q:
        term = q.strip()
        pattern = f"%{term}%"
        conditions = [
            Company.name.ilike(pattern),
            Company.tickers.contains([term.upper()]),
            Company.cik.in_(
                select(CompanyIdentifier.cik).where(CompanyIdentifier.value.ilike(pattern))
            ),
        ]
        with contextlib.suppress(ValueError):
            conditions.append(Company.cik == normalize_cik(term))
        query = query.where(or_(*conditions))
    orders: dict[str, list[Any]] = {
        "name": [Company.name.asc()],
        "cik": [Company.cik.asc()],
        "latest_filing_date": [Company.latest_filing_date.desc().nulls_last(), Company.name],
        "last_ingested": [
            Company.last_successful_ingestion_at.desc().nulls_last(),
            Company.name,
        ],
    }
    order = orders[sort]
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.execute(
        query.order_by(*order).offset((page - 1) * page_size).limit(page_size)
    )
    return CompanyPage(
        page=page,
        page_size=page_size,
        total=total,
        items=[_summary(company, filings, facts) for company, filings, facts in rows],
    )


def _summary(company: Company, filing_count: int, fact_count: int) -> CompanySummary:
    return CompanySummary(
        cik=company.cik,
        name=company.name,
        tickers=list(company.tickers),
        exchanges=list(company.exchanges),
        sic_code=company.sic_code,
        sic_description=company.sic_description,
        fiscal_year_end=company.fiscal_year_end,
        filing_count=filing_count,
        normalized_fact_count=fact_count,
        latest_filing_date=company.latest_filing_date,
        latest_period_end=company.latest_period_end,
        last_ingestion_status=company.last_ingestion_status,
        last_successful_ingestion_at=company.last_successful_ingestion_at,
        facts_retrieved_at=company.facts_retrieved_at,
    )


def get_company(session: Session, cik: str, settings: Settings) -> CompanyProfile:
    company = _company(session, cik)
    filing_count = (
        session.scalar(
            select(func.count()).select_from(SecFiling).where(SecFiling.cik == company.cik)
        )
        or 0
    )
    facts = _current_facts(session, company.cik)
    identifiers = session.scalars(
        select(CompanyIdentifier)
        .where(CompanyIdentifier.cik == company.cik)
        .order_by(
            CompanyIdentifier.identifier_type,
            CompanyIdentifier.is_current.desc(),
            CompanyIdentifier.value,
        )
    ).all()
    latest = list_filings(session, company.cik, page=1, page_size=5)
    summary = _summary(company, filing_count, len(facts))
    return CompanyProfile(
        **summary.model_dump(),
        entity_type=company.entity_type,
        state_of_incorporation=company.state_of_incorporation,
        entity_metadata=company.entity_metadata,
        reporting_taxonomies=company.reporting_taxonomies,
        normalization_version=company.normalization_version,
        metadata_retrieved_at=company.metadata_retrieved_at,
        identifiers=[
            IdentifierOut(
                identifier_type=i.identifier_type,
                value=i.value,
                exchange=i.exchange,
                source=i.source,
                is_current=i.is_current,
                valid_from=i.valid_from,
                valid_to=i.valid_to,
                first_seen_at=i.first_seen_at,
                last_seen_at=i.last_seen_at,
            )
            for i in identifiers
        ],
        latest_filings=latest.items,
        statements=_statement_availability(facts),
        freshness=_freshness(company, settings),
        sec_company_url=(
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=" + company.cik
        ),
    )


def _current_facts(session: Session, cik: str) -> list[NormalizedFact]:
    return list(
        session.scalars(
            select(NormalizedFact).where(
                NormalizedFact.cik == cik,
                NormalizedFact.normalization_version == NORMALIZATION_VERSION,
            )
        )
    )


def _statement_availability(facts: list[NormalizedFact]) -> list[StatementAvailability]:
    by_metric: dict[str, list[NormalizedFact]] = defaultdict(list)
    for fact in facts:
        if fact.value is not None:
            by_metric[fact.metric].append(fact)
    result = []
    for statement in STATEMENTS:
        codes = [m.code for m in METRICS.values() if m.statement == statement]
        available = [c for c in codes if by_metric.get(c)]
        rows = [f for c in codes for f in by_metric.get(c, [])]
        result.append(
            StatementAvailability(
                statement=statement,
                metrics_total=len(codes),
                metrics_available=available,
                metrics_missing=[c for c in codes if c not in available],
                observation_count=len(rows),
                latest_period_end=max((f.period_end for f in rows), default=None),
            )
        )
    return result


# --------------------------------------------------------------------------- filings


def list_filings(
    session: Session,
    cik: str,
    *,
    page: int,
    page_size: int,
    form: str | None = None,
    filed_from: date | None = None,
    filed_to: date | None = None,
    report_from: date | None = None,
    report_to: date | None = None,
) -> FilingPage:
    company = _company(session, cik)
    query = select(SecFiling).where(SecFiling.cik == company.cik)
    if form:
        query = query.where(SecFiling.form == form.upper())
    if filed_from:
        query = query.where(SecFiling.filing_date >= filed_from)
    if filed_to:
        query = query.where(SecFiling.filing_date <= filed_to)
    if report_from:
        query = query.where(SecFiling.report_date >= report_from)
    if report_to:
        query = query.where(SecFiling.report_date <= report_to)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    filings = session.scalars(
        query.order_by(SecFiling.filing_date.desc(), SecFiling.accession_number.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    counts = _raw_counts(session, [f.id for f in filings])
    return FilingPage(
        page=page,
        page_size=page_size,
        total=total,
        items=[_filing_out(f, counts.get(f.id, 0)) for f in filings],
    )


def _raw_counts(session: Session, filing_ids: list[int]) -> dict[int, int]:
    if not filing_ids:
        return {}
    rows = session.execute(
        select(SecRawFact.filing_id, func.count())
        .where(SecRawFact.filing_id.in_(filing_ids))
        .group_by(SecRawFact.filing_id)
    )
    return {filing_id: count for filing_id, count in rows}  # noqa: C416


def _filing_out(filing: SecFiling, raw_fact_count: int) -> FilingOut:
    return FilingOut(
        id=filing.id,
        accession_number=filing.accession_number,
        form=filing.form,
        filing_date=filing.filing_date,
        report_date=filing.report_date,
        acceptance_datetime=filing.acceptance_datetime,
        primary_document=filing.primary_document,
        primary_document_description=filing.primary_document_description,
        is_amendment=filing.is_amendment,
        is_xbrl=filing.is_xbrl,
        is_inline_xbrl=filing.is_inline_xbrl,
        archive_url=filing.archive_url,
        record_source=filing.record_source,
        raw_fact_count=raw_fact_count,
    )


# --------------------------------------------------------------------------- facts


def list_facts(
    session: Session,
    cik: str,
    *,
    page: int,
    page_size: int,
    metric: str | None = None,
    statement: str | None = None,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
    frequency: str | None = None,
    filed_from: date | None = None,
    filed_to: date | None = None,
    period_end_from: date | None = None,
    period_end_to: date | None = None,
) -> FactPage:
    company = _company(session, cik)
    query = select(NormalizedFact).where(
        NormalizedFact.cik == company.cik,
        NormalizedFact.normalization_version == NORMALIZATION_VERSION,
    )
    if metric:
        if metric not in METRICS:
            raise NotFoundError(f"'{metric}' is not a standardized metric.")
        query = query.where(NormalizedFact.metric == metric)
    if statement:
        query = query.where(NormalizedFact.statement == statement)
    if fiscal_year is not None:
        query = query.where(NormalizedFact.fiscal_year == fiscal_year)
    if fiscal_period:
        query = query.where(NormalizedFact.fiscal_period == fiscal_period)
    if frequency:
        query = query.where(NormalizedFact.frequency == frequency)
    if filed_from:
        query = query.where(NormalizedFact.selected_filed_date >= filed_from)
    if filed_to:
        query = query.where(NormalizedFact.selected_filed_date <= filed_to)
    if period_end_from:
        query = query.where(NormalizedFact.period_end >= period_end_from)
    if period_end_to:
        query = query.where(NormalizedFact.period_end <= period_end_to)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    facts = session.scalars(
        query.order_by(
            NormalizedFact.period_end.desc(),
            NormalizedFact.statement,
            NormalizedFact.metric,
            NormalizedFact.frequency,
            NormalizedFact.id,
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    filings = _filings_by_id(session, [f.selected_filing_id for f in facts])
    return FactPage(
        page=page,
        page_size=page_size,
        total=total,
        normalization_version=NORMALIZATION_VERSION,
        items=[_fact_out(f, filings.get(f.selected_filing_id or 0)) for f in facts],
    )


def _filings_by_id(session: Session, ids: list[int | None]) -> dict[int, SecFiling]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {f.id: f for f in session.scalars(select(SecFiling).where(SecFiling.id.in_(wanted)))}


def _fact_out(fact: NormalizedFact, filing: SecFiling | None) -> NormalizedFactOut:
    definition = METRICS.get(fact.metric)
    return NormalizedFactOut(
        id=fact.id,
        metric=fact.metric,
        metric_display_name=definition.display_name if definition else fact.metric,
        statement=fact.statement,
        period_type=fact.period_type,
        frequency=fact.frequency,
        fiscal_year=fact.fiscal_year,
        fiscal_period=fact.fiscal_period,
        period_start=fact.period_start,
        period_end=fact.period_end,
        unit=fact.unit,
        currency=fact.currency,
        value=to_number(fact.value),
        derivation=fact.derivation,
        concept=fact.concept,
        is_restated=fact.is_restated,
        restatement_type=fact.restatement_type,
        observation_count=fact.observation_count,
        validation_status=fact.validation_status,
        validation_messages=list(fact.validation_messages),
        normalization_version=fact.normalization_version,
        source=FactSourceRef(
            accession_number=fact.selected_accession,
            form=filing.form if filing else None,
            filed_date=fact.selected_filed_date,
            filing_url=filing.archive_url if filing else None,
        ),
    )


def get_fact_lineage(session: Session, cik: str, fact_id: int) -> FactLineage:
    company = _company(session, cik)
    fact = session.scalars(
        select(NormalizedFact).where(
            NormalizedFact.id == fact_id, NormalizedFact.cik == company.cik
        )
    ).first()
    if fact is None:
        raise NotFoundError(f"Normalized fact {fact_id} does not exist for CIK {company.cik}.")
    sources = session.execute(
        select(NormalizedFactSource.role, SecRawFact, SecFiling, SecSourceDocument)
        .join(SecRawFact, SecRawFact.id == NormalizedFactSource.raw_fact_id)
        .join(SecFiling, SecFiling.id == SecRawFact.filing_id)
        .join(SecSourceDocument, SecSourceDocument.id == SecRawFact.source_document_id)
        .where(NormalizedFactSource.normalized_fact_id == fact.id)
        .order_by(SecRawFact.filed_date.desc(), SecRawFact.id)
    ).all()
    labels = _labels(session, {(raw.taxonomy, raw.concept) for _, raw, _, _ in sources})
    role_order = {"selected": 0, "minuend": 1, "subtrahend": 2, "component": 3, "alternative": 4}
    lineage = sorted(
        (
            LineageEntry(
                role=role,
                raw_fact=_raw_out(raw, doc, labels.get((raw.taxonomy, raw.concept))),
                filing=_filing_out(filing, 0),
            )
            for role, raw, filing, doc in sources
        ),
        key=lambda e: role_order.get(e.role, 9),
    )
    history = session.scalars(
        select(NormalizedFact)
        .where(
            NormalizedFact.cik == fact.cik,
            NormalizedFact.metric == fact.metric,
            NormalizedFact.frequency == fact.frequency,
            NormalizedFact.period_end == fact.period_end,
            NormalizedFact.unit == fact.unit,
            NormalizedFact.id != fact.id,
        )
        .order_by(NormalizedFact.updated_at.desc())
    ).all()
    filing = session.get(SecFiling, fact.selected_filing_id) if fact.selected_filing_id else None
    return FactLineage(
        fact=_fact_out(fact, filing),
        selection_policy=fact.selection_policy,
        derivation_details=fact.derivation_details,
        first_reported_value=to_number(fact.first_reported_value),
        first_reported_accession=fact.first_reported_accession,
        lineage=lineage,
        normalization_history=[
            NormalizationHistoryEntry(
                id=h.id,
                normalization_version=h.normalization_version,
                value=to_number(h.value),
                derivation=h.derivation,
                validation_status=h.validation_status,
                updated_at=h.updated_at,
            )
            for h in history
        ],
        attribution=SEC_ATTRIBUTION,
    )


def _labels(session: Session, pairs: set[tuple[str, str]]) -> dict[tuple[str, str], str | None]:
    if not pairs:
        return {}
    rows = session.execute(
        select(XbrlConcept.taxonomy, XbrlConcept.concept, XbrlConcept.label).where(
            tuple_(XbrlConcept.taxonomy, XbrlConcept.concept).in_(sorted(pairs))
        )
    )
    return {(t, c): label for t, c, label in rows}


def _raw_out(raw: SecRawFact, doc: SecSourceDocument, label: str | None) -> RawFactOut:
    value = to_number(raw.value)
    return RawFactOut(
        id=raw.id,
        taxonomy=raw.taxonomy,
        concept=raw.concept,
        concept_label=label,
        unit=raw.unit,
        value=value if value is not None else 0,
        period_start=raw.period_start,
        period_end=raw.period_end,
        filing_fiscal_year=raw.fiscal_year,
        filing_fiscal_period=raw.fiscal_period,
        form=raw.form,
        filed_date=raw.filed_date,
        accession_number=raw.accession_number,
        frame=raw.frame,
        extra=raw.extra,
        ingested_at=raw.ingested_at,
        source_document=SourceDocumentRef(
            id=doc.id,
            document_type=doc.document_type,
            url=doc.url or companyfacts_url(raw.cik),
            sha256=doc.sha256,
            first_retrieved_at=doc.first_retrieved_at,
            last_retrieved_at=doc.last_retrieved_at,
        ),
    )


# --------------------------------------------------------------------------- data quality


def data_quality(session: Session, cik: str, settings: Settings) -> DataQualityReport:
    company = _company(session, cik)
    facts = _current_facts(session, company.cik)
    concept_counts = session.execute(
        select(SecRawFact.taxonomy, SecRawFact.concept, func.count())
        .where(SecRawFact.cik == company.cik)
        .group_by(SecRawFact.taxonomy, SecRawFact.concept)
    )
    mapped = mapped_concepts()
    excluded = excluded_concepts()
    raw_total = mapped_total = 0
    unmapped: list[tuple[str, str, int]] = []
    for taxonomy, concept, count in concept_counts:
        raw_total += count
        if (taxonomy, concept) in mapped:
            mapped_total += count
        else:
            unmapped.append((taxonomy, concept, count))
    unmapped.sort(key=lambda u: (-u[2], u[0], u[1]))
    labels = _labels(session, {(t, c) for t, c, _ in unmapped[:UNMAPPED_LIMIT]})

    by_metric: dict[str, list[NormalizedFact]] = defaultdict(list)
    for fact in facts:
        by_metric[fact.metric].append(fact)
    metrics = []
    for definition in METRICS.values():
        rows = by_metric.get(definition.code, [])
        with_value = [r for r in rows if r.value is not None]
        metrics.append(
            MetricAvailability(
                metric=definition.code,
                display_name=definition.display_name,
                statement=definition.statement,
                status="available" if with_value else "unavailable",
                observation_count=len(rows),
                annual_count=sum(
                    1
                    for r in rows
                    if r.frequency == "annual"
                    or (r.frequency == "point_in_time" and r.fiscal_period == "FY")
                ),
                quarterly_count=sum(
                    1 for r in rows if r.frequency in ("quarterly", "point_in_time")
                ),
                latest_period_end=max((r.period_end for r in with_value), default=None),
                warning_count=sum(1 for r in rows if r.validation_status == "warning"),
                invalid_count=sum(1 for r in rows if r.validation_status == "invalid"),
            )
        )
    statuses = Counter(f.validation_status for f in facts)
    run_id = company.last_ingestion_run_id
    results = (
        session.scalars(
            select(ValidationResult)
            .where(
                ValidationResult.ingestion_run_id == run_id,
                ValidationResult.cik == company.cik,
            )
            .order_by(ValidationResult.id)
        ).all()
        if run_id
        else []
    )
    missing = [m.metric for m in metrics if m.status == "unavailable"]
    notes = [
        "Unavailable means no qualifying SEC fact was found; it is never treated as zero.",
        "Unmapped concepts are kept as raw facts. Excluded concepts are deliberately not mapped "
        "because their accounting meaning differs from the standardized metric.",
        "Only facts SEC publishes in companyfacts are ingested; dimensional (segment) facts are "
        "not part of that dataset.",
    ]
    if company.facts_retrieved_at is None:
        notes.insert(0, "No company facts have been retrieved for this company yet.")
    return DataQualityReport(
        cik=company.cik,
        normalization_version=NORMALIZATION_VERSION,
        mapping_version=MAPPING_VERSION,
        raw_fact_count=raw_total,
        mapped_raw_fact_count=mapped_total,
        unmapped_raw_fact_count=raw_total - mapped_total,
        normalized_fact_count=len(facts),
        observation_status={
            "valid": statuses["valid"],
            "warning": statuses["warning"],
            "invalid": statuses["invalid"],
        },
        completeness=(
            round(sum(1 for m in metrics if m.status == "available") / len(metrics), 4)
            if raw_total
            else None
        ),
        metrics=metrics,
        missing_metrics=missing,
        statements=_statement_availability(facts),
        unmapped_concepts=[
            UnmappedConcept(
                taxonomy=t,
                concept=c,
                label=labels.get((t, c)),
                fact_count=n,
                status="excluded" if (t, c) in excluded else "unmapped",
                reason=excluded.get((t, c)),
            )
            for t, c, n in unmapped[:UNMAPPED_LIMIT]
        ],
        unmapped_concept_total=len(unmapped),
        latest_run_id=run_id,
        validation_results=[
            ValidationResultOut(
                id=r.id,
                validation_type=r.validation_type,
                status=r.status,
                affected_records=r.affected_records,
                message=r.message,
                details=r.details,
                created_at=r.created_at,
                cik=r.cik,
                subject_type=r.subject_type,
            )
            for r in results
        ],
        freshness=_freshness(company, settings),
        notes=notes,
    )


# --------------------------------------------------------------------------- reference


def mapping_registry() -> MappingRegistry:
    return MappingRegistry(
        mapping_version=MAPPING_VERSION,
        normalization_version=NORMALIZATION_VERSION,
        metrics=[
            MetricDefinitionRef(
                code=m.code,
                display_name=m.display_name,
                statement=m.statement,
                period_type=m.period_type,
                unit_kind=m.unit_kind,
                additive=m.additive,
                description=m.description,
                derivation=m.derivation,
            )
            for m in METRICS.values()
        ],
        mappings=[
            ConceptMappingOut(
                metric=m.metric,
                taxonomy=m.taxonomy,
                concept=m.concept,
                priority=m.priority,
                status=m.status,
                accounting_meaning=m.accounting_meaning,
                applicability_notes=m.applicability_notes,
                mapping_version=m.mapping_version,
            )
            for m in CONCEPT_MAPPINGS
        ],
    )
