"""Database constraints on reference_rate_observations (test-only SYNTHETIC rows)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.models.data_source import find_secret_like_keys


def insert(db: Engine, **values: Any) -> None:
    row = {"series": "SYNTHRF", "obs_date": "2024-01-02", "value": "5.24", "status": "valid",
           "source": "rate_csv_import", **values}  # fmt: skip
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO reference_rate_observations (series_code, obs_date, data_source_id,"
                " value_percent, validation_status, retrieved_at) SELECT :series, :obs_date,"
                " id, :value, :status, now() FROM data_sources WHERE code = :source"
            ),
            row,
        )


def test_one_row_per_series_date_and_source(db: Engine) -> None:
    insert(db)
    insert(db, source="fred")
    with pytest.raises(IntegrityError):
        insert(db)


@pytest.mark.parametrize(
    "values",
    [
        {"value": "30.0001"},
        {"value": "-5.0001"},
        {"series": "dtb3"},
        {"series": "BAD-CODE"},
        {"status": "failed"},
    ],
)
def test_invalid_rows_are_refused(db: Engine, values: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        insert(db, **values)


def test_rate_sources_are_registered_without_secrets(db: Engine) -> None:
    with db.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT code, source_type, enabled, configuration FROM data_sources"
                " WHERE source_type = 'reference_rates' ORDER BY code"
            )
        ).all()
    assert [(r[0], r[1], r[2]) for r in rows] == [
        ("fred", "reference_rates", True),
        ("rate_csv_import", "reference_rates", True),
    ]
    fred, csv = rows[0][3], rows[1][3]
    assert fred["required_settings"] == ["FRED_API_KEY"]
    assert fred["attribution"] == (
        "Source: Board of Governors of the Federal Reserve System via FRED"
    )
    assert csv["user_provided"] is True
    assert find_secret_like_keys(fred) == []
    assert find_secret_like_keys(csv) == []
