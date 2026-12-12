"""The SEC tables enforce their own invariants: keys, foreign keys and check constraints."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import insert_run
from tests.sec_helpers import DEVICES, make_pipeline

RAW_FACT_COLUMNS = (
    "fact_key, cik, filing_id, accession_number, taxonomy, concept, unit, value, period_start, "
    "period_end, fiscal_year, fiscal_period, form, filed_date, frame, extra, source_document_id, "
    "first_ingestion_run_id, ingested_at"
)
COMPANY = (
    "INSERT INTO companies (cik, name, tickers, exchanges, entity_metadata) "
    "VALUES (:cik, 'Synthetic Co', '[]', '[]', '{}')"
)


def execute(engine: Engine, sql: str, **params: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text(sql), params)


@pytest.mark.parametrize("cik", ["123", "00000000001", "ABCDEFGHIJ"])
def test_company_cik_must_be_ten_digits(db: Engine, cik: str) -> None:
    with pytest.raises(IntegrityError):
        execute(db, COMPANY, cik=cik)


def test_company_cik_is_unique(db: Engine) -> None:
    execute(db, COMPANY, cik="0000000001")
    with pytest.raises(IntegrityError):
        execute(db, COMPANY, cik="0000000001")


def test_filing_requires_registered_company_and_unique_accession(db: Engine) -> None:
    filing = (
        "INSERT INTO sec_filings (cik, accession_number, form, filing_date, is_amendment, "
        "archive_url, record_source) VALUES (:cik, '0000000001-24-000001', '10-K', "
        "'2024-02-01', false, 'https://www.sec.gov/Archives/x', 'submissions')"
    )
    with pytest.raises(IntegrityError):
        execute(db, filing, cik="0000000001")
    execute(db, COMPANY, cik="0000000001")
    execute(db, filing, cik="0000000001")
    with pytest.raises(IntegrityError):
        execute(db, filing, cik="0000000001")


def test_raw_facts_are_unique_and_companies_with_facts_cannot_be_deleted(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError, match="fact_key"):
        execute(
            db,
            # Every column except the surrogate id: only the fact_key unique index can fail.
            f"INSERT INTO sec_raw_facts ({RAW_FACT_COLUMNS}) "
            f"SELECT {RAW_FACT_COLUMNS} FROM sec_raw_facts LIMIT 1",
        )
    with pytest.raises(IntegrityError):
        execute(db, "DELETE FROM companies WHERE cik = :cik", cik=DEVICES)


def test_raw_fact_rejects_unknown_source_document(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError):
        execute(db, "UPDATE sec_raw_facts SET source_document_id = 999999999")


def test_normalized_value_may_be_null_only_when_invalid(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError):
        execute(
            db,
            "UPDATE normalized_facts SET value = NULL WHERE validation_status = 'valid'",
        )


@pytest.mark.parametrize(
    "assignment",
    [
        "validation_status = 'great'",
        "frequency = 'monthly'",
        "period_start = period_end + 1",
    ],
)
def test_normalized_fact_checks(db: Engine, assignment: str) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError):
        execute(
            db,
            f"UPDATE normalized_facts SET {assignment} WHERE id = "
            "(SELECT min(id) FROM normalized_facts WHERE period_start IS NOT NULL)",
        )


def test_instant_facts_have_no_start_date(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError):
        execute(
            db,
            "UPDATE normalized_facts SET period_start = period_end - 90 WHERE id = "
            "(SELECT min(id) FROM normalized_facts WHERE period_type = 'instant')",
        )


def test_lineage_rows_cascade_with_normalized_fact(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with db.begin() as connection:
        fact_id = connection.execute(
            text("SELECT normalized_fact_id FROM normalized_fact_sources LIMIT 1")
        ).scalar_one()
        connection.execute(text("DELETE FROM normalized_facts WHERE id = :id"), {"id": fact_id})
        remaining = connection.execute(
            text("SELECT count(*) FROM normalized_fact_sources WHERE normalized_fact_id = :id"),
            {"id": fact_id},
        ).scalar_one()
    assert remaining == 0


def test_raw_fact_referenced_by_lineage_cannot_be_deleted(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with pytest.raises(IntegrityError):
        execute(
            db,
            "DELETE FROM sec_raw_facts WHERE id = "
            "(SELECT raw_fact_id FROM normalized_fact_sources LIMIT 1)",
        )


@pytest.mark.parametrize(
    "assignment",
    [
        "run_type = 'made_up'",
        "companies_processed = 1, companies_failed = 2",
        "raw_facts_inserted = -1",
    ],
)
def test_ingestion_run_phase_2_checks(db: Engine, assignment: str) -> None:
    run_id = insert_run(db)
    with pytest.raises(IntegrityError):
        execute(
            db,
            f"UPDATE ingestion_runs SET {assignment} WHERE id = :id",
            id=run_id,
        )


def test_source_document_type_is_constrained(db: Engine) -> None:
    with pytest.raises(IntegrityError):
        execute(
            db,
            "INSERT INTO sec_source_documents (natural_key, document_type, url, sha256, "
            "payload, byte_size) VALUES ('k', 'press_release', 'https://www.sec.gov/x', "
            "repeat('a', 64), '\\x00', 1)",
        )


def test_failed_transaction_leaves_no_partial_rows(db: Engine) -> None:
    with pytest.raises(IntegrityError), db.begin() as connection:
        connection.execute(text(COMPANY), {"cik": "0000000005"})
        connection.execute(text(COMPANY), {"cik": "0000000005"})
    with db.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM companies")).scalar_one() == 0
