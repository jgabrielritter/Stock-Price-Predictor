"""Idempotent persistence for SEC ingestion (PostgreSQL upserts, batched).

Every write is keyed by a deterministic natural key, so running the same ingestion twice
changes nothing except retrieval timestamps. Raw facts are never updated except for SEC's
reassignable ``frame`` attribute.
"""

from __future__ import annotations

import gzip
import hashlib
from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, TypeVar

from sqlalchemy import delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ingestion.sec.client import SecDocument, filing_document_url, filing_index_url
from app.ingestion.sec.parsers import (
    CompanyProfile,
    ConceptInfo,
    FilingRecord,
    RawFact,
    TickerRecord,
)
from app.models import (
    Company,
    CompanyIdentifier,
    NormalizedFact,
    NormalizedFactSource,
    SecFiling,
    SecRawFact,
    SecSourceDocument,
    SecTickerMapEntry,
    ValidationResult,
    XbrlConcept,
)
from app.reference.sec_mappings import MAPPING_VERSION, mapped_concepts
from app.transforms.sec_normalization import SELECTION_POLICY, FactInput, Observation
from app.validation.sec_rules import ValidationRecord

BATCH_SIZE = 2000
T = TypeVar("T")


def chunks[T](items: Sequence[T], size: int = BATCH_SIZE) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def natural_key(*parts: object) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


# --------------------------------------------------------------------------- documents


def store_document(
    session: Session, document: SecDocument, document_type: str, cik: str | None, run_id: int
) -> int:
    key = natural_key(document_type, document.url, document.sha256)
    stmt = insert(SecSourceDocument).values(
        natural_key=key,
        document_type=document_type,
        cik=cik,
        url=document.url,
        sha256=document.sha256,
        byte_size=len(document.content),
        content_encoding="gzip",
        payload=gzip.compress(document.content, compresslevel=6, mtime=0),
        http_last_modified=document.last_modified,
        first_retrieved_at=document.retrieved_at,
        last_retrieved_at=document.retrieved_at,
        first_ingestion_run_id=run_id,
        last_ingestion_run_id=run_id,
    )
    upsert = stmt.on_conflict_do_update(
        index_elements=[SecSourceDocument.natural_key],
        set_={
            "last_retrieved_at": stmt.excluded.last_retrieved_at,
            "last_ingestion_run_id": stmt.excluded.last_ingestion_run_id,
            "http_last_modified": stmt.excluded.http_last_modified,
        },
    ).returning(SecSourceDocument.id)
    return int(session.execute(upsert).scalar_one())


def load_document_payload(session: Session, document_id: int) -> bytes:
    payload = session.scalar(
        select(SecSourceDocument.payload).where(SecSourceDocument.id == document_id)
    )
    if payload is None:
        raise LookupError(f"source document {document_id} does not exist")
    return gzip.decompress(payload)


# --------------------------------------------------------------------------- ticker map


def upsert_ticker_map(
    session: Session, records: Sequence[TickerRecord], document_id: int, now: datetime
) -> int:
    keys: list[str] = []
    for batch in chunks(records):
        rows = []
        for r in batch:
            key = natural_key(r.cik, r.ticker, r.exchange)
            keys.append(key)
            rows.append(
                {
                    "natural_key": key,
                    "cik": r.cik,
                    "ticker": r.ticker,
                    "exchange": r.exchange,
                    "company_name": r.name,
                    "is_current": True,
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "source_document_id": document_id,
                }
            )
        stmt = insert(SecTickerMapEntry).values(rows)
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[SecTickerMapEntry.natural_key],
                set_={
                    "company_name": stmt.excluded.company_name,
                    "is_current": True,
                    "last_seen_at": stmt.excluded.last_seen_at,
                    "source_document_id": stmt.excluded.source_document_id,
                },
            )
        )
    # Entries absent from the latest map are kept as history, marked not current.
    session.execute(
        update(SecTickerMapEntry)
        .where(SecTickerMapEntry.last_seen_at < now, SecTickerMapEntry.is_current.is_(True))
        .values(is_current=False)
    )
    return len(keys)


# --------------------------------------------------------------------------- companies


def upsert_company(session: Session, profile: CompanyProfile, now: datetime) -> bool:
    """Insert or update current company metadata. Returns True when the row was created."""
    values = {
        "cik": profile.cik,
        "name": profile.name,
        "entity_type": profile.entity_type,
        "sic_code": profile.sic_code,
        "sic_description": profile.sic_description,
        "fiscal_year_end": profile.fiscal_year_end,
        "state_of_incorporation": profile.state_of_incorporation,
        "tickers": profile.tickers,
        "exchanges": profile.exchanges,
        "entity_metadata": profile.metadata,
        "metadata_retrieved_at": now,
    }
    stmt = insert(Company).values(**values)
    upsert = stmt.on_conflict_do_update(
        index_elements=[Company.cik],
        set_={k: stmt.excluded[k] for k in values if k != "cik"} | {"updated_at": func.now()},
    ).returning(text("(xmax = 0)"))
    created = bool(session.execute(upsert).scalar_one())
    _record_identifiers(session, profile, now)
    return created


def _record_identifiers(session: Session, profile: CompanyProfile, now: datetime) -> None:
    rows: list[dict[str, Any]] = []
    for index, ticker in enumerate(profile.tickers):
        exchange = profile.exchanges[index] if index < len(profile.exchanges) else None
        rows.append(_identifier(profile.cik, "ticker", ticker, exchange, "sec_submissions", now))
    rows.append(_identifier(profile.cik, "name", profile.name, None, "sec_submissions", now))
    for former in profile.former_names:
        row = _identifier(
            profile.cik, "name", former.name, None, "sec_submissions_former_names", now
        )
        row.update(valid_from=former.valid_from, valid_to=former.valid_to, is_current=False)
        rows.append(row)
    stmt = insert(CompanyIdentifier).values(rows)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[CompanyIdentifier.natural_key],
            set_={
                "last_seen_at": stmt.excluded.last_seen_at,
                "is_current": stmt.excluded.is_current,
                "valid_from": stmt.excluded.valid_from,
                "valid_to": stmt.excluded.valid_to,
            },
        )
    )
    # Tickers and names no longer reported by submissions remain as history, not current.
    session.execute(
        update(CompanyIdentifier)
        .where(
            CompanyIdentifier.cik == profile.cik,
            CompanyIdentifier.source == "sec_submissions",
            CompanyIdentifier.last_seen_at < now,
            CompanyIdentifier.is_current.is_(True),
        )
        .values(is_current=False)
    )


def _identifier(
    cik: str, kind: str, value: str, exchange: str | None, source: str, now: datetime
) -> dict[str, Any]:
    return {
        "natural_key": natural_key(cik, kind, value, exchange, source),
        "cik": cik,
        "identifier_type": kind,
        "value": value,
        "exchange": exchange,
        "source": source,
        "valid_from": None,
        "valid_to": None,
        "is_current": True,
        "first_seen_at": now,
        "last_seen_at": now,
    }


# --------------------------------------------------------------------------- filings


def _archive_url(cik: str, accession: str, primary_document: str | None) -> str:
    if primary_document:
        return filing_document_url(cik, accession, primary_document)
    return filing_index_url(cik, accession)


def upsert_filings(session: Session, cik: str, filings: Sequence[FilingRecord], run_id: int) -> int:
    """Upsert filings listed in submissions. Returns the number of newly created rows."""
    created = 0
    for batch in chunks(filings):
        rows = [
            {
                "cik": cik,
                "accession_number": f.accession_number,
                "form": f.form,
                "filing_date": f.filing_date,
                "report_date": f.report_date,
                "acceptance_datetime": f.acceptance_datetime,
                "primary_document": f.primary_document,
                "primary_document_description": f.primary_document_description,
                "is_amendment": f.is_amendment,
                "is_xbrl": f.is_xbrl,
                "is_inline_xbrl": f.is_inline_xbrl,
                "archive_url": _archive_url(cik, f.accession_number, f.primary_document),
                "record_source": "submissions",
                "filing_metadata": f.metadata,
                "first_ingestion_run_id": run_id,
            }
            for f in batch
        ]
        stmt = insert(SecFiling).values(rows)
        updatable = [
            k for k in rows[0] if k not in {"cik", "accession_number", "first_ingestion_run_id"}
        ]
        upsert = stmt.on_conflict_do_update(
            index_elements=[SecFiling.cik, SecFiling.accession_number],
            set_={k: stmt.excluded[k] for k in updatable} | {"updated_at": func.now()},
        ).returning(text("(xmax = 0)"))
        created += sum(1 for inserted in session.execute(upsert).scalars() if inserted)
    return created


def ensure_filings_for_facts(
    session: Session, cik: str, facts: Iterable[RawFact], run_id: int
) -> dict[str, int]:
    """Create minimal filing rows for accessions only seen in companyfacts; map accn -> id."""
    seen: dict[str, RawFact] = {}
    for fact in facts:
        current = seen.get(fact.accession_number)
        if current is None or fact.filed_date < current.filed_date:
            seen[fact.accession_number] = fact
    rows = [
        {
            "cik": cik,
            "accession_number": accn,
            "form": f.form,
            "filing_date": f.filed_date,
            "is_amendment": f.form.endswith("/A"),
            "archive_url": filing_index_url(cik, accn),
            "record_source": "companyfacts",
            "filing_metadata": {},
            "first_ingestion_run_id": run_id,
        }
        for accn, f in seen.items()
    ]
    for batch in chunks(rows):
        session.execute(
            insert(SecFiling)
            .values(list(batch))
            .on_conflict_do_nothing(index_elements=[SecFiling.cik, SecFiling.accession_number])
        )
    return filing_ids(session, cik)


def filing_ids(session: Session, cik: str) -> dict[str, int]:
    rows = session.execute(
        select(SecFiling.accession_number, SecFiling.id).where(SecFiling.cik == cik)
    )
    return {accession: filing_id for accession, filing_id in rows}  # noqa: C416


# --------------------------------------------------------------------------- facts


def upsert_concepts(session: Session, concepts: Sequence[ConceptInfo]) -> None:
    unique = {(c.taxonomy, c.concept): c for c in concepts}
    rows = [
        {
            "taxonomy": c.taxonomy,
            "concept": c.concept,
            "label": c.label,
            "description": c.description,
        }
        for c in unique.values()
    ]
    for batch in chunks(rows):
        stmt = insert(XbrlConcept).values(list(batch))
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[XbrlConcept.taxonomy, XbrlConcept.concept],
                set_={"label": stmt.excluded.label, "description": stmt.excluded.description},
                where=(XbrlConcept.label.is_distinct_from(stmt.excluded.label))
                | (XbrlConcept.description.is_distinct_from(stmt.excluded.description)),
            )
        )


def insert_raw_facts(
    session: Session,
    facts: Sequence[RawFact],
    filing_id_by_accession: dict[str, int],
    document_id: int,
    run_id: int,
) -> int:
    """Insert facts not stored before. Returns the number of new rows.

    One statement executed with many parameter sets: SQLAlchemy compiles it once and sends
    multi-row batches ("insertmanyvalues"), instead of compiling a statement with tens of
    thousands of bound parameters for every batch.
    """
    stmt = insert(SecRawFact)
    upsert = stmt.on_conflict_do_update(
        index_elements=[SecRawFact.fact_key],
        set_={"frame": stmt.excluded.frame},
        where=SecRawFact.frame.is_distinct_from(stmt.excluded.frame),
    ).returning(text("(xmax = 0)"))
    connection = session.connection()
    inserted = 0
    for batch in chunks(facts):
        rows = [
            {
                "fact_key": f.fact_key,
                "cik": f.cik,
                "filing_id": filing_id_by_accession[f.accession_number],
                "accession_number": f.accession_number,
                "taxonomy": f.taxonomy,
                "concept": f.concept,
                "unit": f.unit,
                "value": f.value,
                "period_start": f.period_start,
                "period_end": f.period_end,
                "fiscal_year": f.fiscal_year,
                "fiscal_period": f.fiscal_period,
                "form": f.form,
                "filed_date": f.filed_date,
                "frame": f.frame,
                "extra": f.extra,
                "source_document_id": document_id,
                "first_ingestion_run_id": run_id,
            }
            for f in batch
        ]
        inserted += sum(1 for new in connection.execute(upsert, rows).scalars() if new)
    return inserted


def load_fact_inputs(session: Session, cik: str) -> list[FactInput]:
    """Stored raw facts of mapped concepts only (bounded memory)."""
    pairs = sorted(mapped_concepts())
    rows = session.execute(
        select(
            SecRawFact.id,
            SecRawFact.taxonomy,
            SecRawFact.concept,
            SecRawFact.unit,
            SecRawFact.value,
            SecRawFact.period_start,
            SecRawFact.period_end,
            SecRawFact.accession_number,
            SecRawFact.form,
            SecRawFact.filed_date,
            SecRawFact.filing_id,
        ).where(
            SecRawFact.cik == cik,
            tuple_(SecRawFact.taxonomy, SecRawFact.concept).in_(pairs),
        )
    ).all()
    return [FactInput(*row) for row in rows]


def has_raw_facts(session: Session, cik: str) -> bool:
    return session.scalar(select(SecRawFact.id).where(SecRawFact.cik == cik).limit(1)) is not None


# --------------------------------------------------------------------------- normalized


def observation_key(cik: str, obs: Observation, version: str) -> str:
    return natural_key(
        cik, obs.metric, obs.frequency, obs.period_start, obs.period_end, obs.unit, version
    )


def _decimal(value: Decimal | None) -> Decimal | None:
    return value


def replace_normalized_facts(
    session: Session,
    cik: str,
    observations: Sequence[Observation],
    version: str,
    run_id: int,
) -> tuple[int, int]:
    """Upsert this version's observations for a company; drop rows the version no longer
    produces. Returns (created, total)."""
    keys: list[str] = []
    created = 0
    for batch in chunks(observations, 500):
        rows = []
        for obs in batch:
            key = observation_key(cik, obs, version)
            keys.append(key)
            rows.append(
                {
                    "natural_key": key,
                    "cik": cik,
                    "metric": obs.metric,
                    "statement": obs.statement,
                    "period_type": obs.period_type,
                    "frequency": obs.frequency,
                    "fiscal_year": obs.fiscal_year,
                    "fiscal_period": obs.fiscal_period,
                    "period_start": obs.period_start,
                    "period_end": obs.period_end,
                    "unit": obs.unit,
                    "currency": obs.currency,
                    "value": _decimal(obs.value),
                    "derivation": obs.derivation,
                    "concept": obs.concept,
                    "selected_filing_id": obs.selected_filing_id,
                    "selected_accession": obs.selected_accession,
                    "selected_filed_date": obs.selected_filed_date,
                    "first_reported_accession": obs.first_reported_accession,
                    "first_reported_value": obs.first_reported_value,
                    "is_restated": obs.is_restated,
                    "restatement_type": obs.restatement_type,
                    "observation_count": obs.observation_count,
                    "distinct_value_count": obs.distinct_value_count,
                    "selection_policy": SELECTION_POLICY,
                    "normalization_version": version,
                    "mapping_version": MAPPING_VERSION,
                    "validation_status": obs.validation_status,
                    "validation_messages": obs.validation_messages,
                    "derivation_details": obs.derivation_details,
                    "ingestion_run_id": run_id,
                }
            )
        stmt = insert(NormalizedFact).values(rows)
        updatable = [k for k in rows[0] if k not in {"natural_key", "cik", "ingestion_run_id"}]
        upsert = stmt.on_conflict_do_update(
            index_elements=[NormalizedFact.natural_key],
            set_={k: stmt.excluded[k] for k in updatable} | {"updated_at": func.now()},
        ).returning(NormalizedFact.id, text("(xmax = 0)"))
        result = session.execute(upsert).all()
        ids = [row[0] for row in result]
        created += sum(1 for row in result if row[1])
        session.execute(
            delete(NormalizedFactSource).where(NormalizedFactSource.normalized_fact_id.in_(ids))
        )
        source_rows = [
            {"normalized_fact_id": fact_id, "raw_fact_id": raw_id, "role": role}
            for fact_id, obs in zip(ids, batch, strict=True)
            for raw_id, role in dict.fromkeys(obs.sources)
        ]
        for source_batch in chunks(source_rows):
            session.execute(
                insert(NormalizedFactSource).values(list(source_batch)).on_conflict_do_nothing()
            )
    stale = delete(NormalizedFact).where(
        NormalizedFact.cik == cik, NormalizedFact.normalization_version == version
    )
    if keys:
        stale = stale.where(NormalizedFact.natural_key.not_in(keys))
    session.execute(stale)
    return created, len(keys)


# --------------------------------------------------------------------------- validation


def record_validations(
    session: Session, run_id: int, records: Iterable[ValidationRecord]
) -> tuple[int, int]:
    rows = [
        ValidationResult(
            ingestion_run_id=run_id,
            validation_type=r.validation_type,
            status=r.status,
            affected_records=r.affected_records,
            message=r.message[:2000],
            details=r.details,
            cik=r.cik,
            subject_type=r.subject_type,
        )
        for r in records
    ]
    session.add_all(rows)
    warnings = sum(1 for r in rows if r.status == "warning")
    failures = sum(1 for r in rows if r.status == "failed")
    return warnings, failures
