"""The database itself enforces the ingestion invariants, not just the application."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.conftest import insert_run


@pytest.mark.parametrize(
    "values",
    [
        {"status": "running"},  # running must not have completed_at
        {"status": "succeeded", "completed_at": None},  # finished runs need completed_at
        {"status": "done"},
        {"records_failed": 11, "records_processed": 10},
        {"records_processed": -1, "records_failed": 0},
        {"completed_at": "2025-12-31T00:00:00Z"},  # before started_at
        {"execution_metadata": "[]"},
    ],
)
def test_invalid_runs_are_rejected(db, values) -> None:
    with pytest.raises(IntegrityError):
        insert_run(db, **values)


def test_data_source_with_runs_cannot_be_deleted(db) -> None:
    insert_run(db)
    with pytest.raises(IntegrityError), db.begin() as connection:
        connection.execute(text("DELETE FROM data_sources WHERE code = 'sec_edgar'"))


def test_validation_results_cascade_with_their_run(db) -> None:
    run_id = insert_run(db)
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO validation_results (ingestion_run_id, validation_type, status,"
                " message) VALUES (:id, 'period_sanity', 'passed', 'ok')"
            ),
            {"id": run_id},
        )
        connection.execute(text("DELETE FROM ingestion_runs WHERE id = :id"), {"id": run_id})
        remaining = connection.execute(text("SELECT count(*) FROM validation_results")).scalar()
    assert remaining == 0


@pytest.mark.parametrize("status", ["ok", "PASSED"])
def test_validation_status_is_constrained(db, status) -> None:
    run_id = insert_run(db)
    with pytest.raises(IntegrityError), db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO validation_results (ingestion_run_id, validation_type, status,"
                " message) VALUES (:id, 'period_sanity', :status, 'x')"
            ),
            {"id": run_id, "status": status},
        )


def test_sec_edgar_seed_contains_no_credentials(db) -> None:
    with db.connect() as connection:
        config = connection.execute(
            text("SELECT configuration FROM data_sources WHERE code = 'sec_edgar'")
        ).scalar_one()
    from app.models.data_source import find_secret_like_keys

    assert find_secret_like_keys(config) == []
