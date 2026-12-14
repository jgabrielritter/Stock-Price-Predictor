"""Rate import and refresh, run in-process against SYNTHETIC rates (no FRED access)."""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, text

from app import cli
from app.core.config import Settings
from app.reference_rates.fred import build_fred_client
from app.reference_rates.provider import RateProvider
from tests.conftest import make_settings
from tests.rate_helpers import (
    FAKE_FRED_KEY,
    SYNTHETIC_SERIES,
    FakeFred,
    rate_csv,
    synthetic_rates,
)

ROWS = synthetic_rates(date(2024, 1, 2), ["5.24", "5.25", None, "5.20"])


@pytest.fixture
def url(db: Engine, migrated_database: str) -> str:
    return migrated_database


def run(url: str, *argv: str, provider: Any = None, **settings: Any) -> tuple[int, Any]:
    out = io.StringIO()
    factory = None
    if provider is not None:
        chosen: RateProvider = provider

        def factory(_: Settings) -> RateProvider:
            return chosen

    code = cli.main(
        ["rates", *argv, "--json"],
        settings=make_settings(database_url=url, **settings),
        stdout=out,
        rate_provider_factory=factory,
    )
    output = out.getvalue()
    return code, json.loads(output) if output else None


def write(tmp_path: Path, content: str) -> str:
    path = tmp_path / "synthetic-rates.csv"
    path.write_text(content)
    return str(path)


def import_csv(url: str, path: str, series: str = SYNTHETIC_SERIES) -> tuple[int, Any]:
    return run(url, "import-csv", "--series", series, "--file", path)


def query(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(text(sql), params))


def test_csv_import_stores_labelled_rates_and_a_run(url: str, db: Engine, tmp_path: Path) -> None:
    code, result = import_csv(url, write(tmp_path, rate_csv(ROWS)))
    assert code == 0
    summary = result[0]
    assert summary["status"] == "succeeded"
    assert summary["source"] == "rate_csv_import"
    assert summary["series"] == SYNTHETIC_SERIES
    assert (summary["rows_received"], summary["rows_missing"], summary["rows_stored"]) == (4, 1, 3)
    rows = query(
        db,
        "SELECT r.obs_date, r.value_percent, s.code FROM reference_rate_observations r"
        " JOIN data_sources s ON s.id = r.data_source_id ORDER BY r.obs_date",
    )
    assert [(r[0], r[1], r[2]) for r in rows] == [
        (date(2024, 1, 2), Decimal("5.2400"), "rate_csv_import"),
        (date(2024, 1, 3), Decimal("5.2500"), "rate_csv_import"),
        (date(2024, 1, 5), Decimal("5.2000"), "rate_csv_import"),
    ]
    (run_row,) = query(
        db,
        "SELECT run_type, status, records_processed, records_skipped, execution_metadata"
        " FROM ingestion_runs",
    )
    assert run_row[:4] == ("rate_import", "succeeded", 4, 1)
    assert run_row[4]["dates_without_value"] == ["2024-01-04"]
    assert run_row[4]["parameters"]["file_name"] == "synthetic-rates.csv"
    assert len(run_row[4]["parameters"]["file_sha256"]) == 64


def test_reimport_counts_unchanged_and_corrected_rows(url: str, db: Engine, tmp_path: Path) -> None:
    import_csv(url, write(tmp_path, rate_csv(ROWS)))
    corrected = [(d, "5.26" if v == "5.25" else v) for d, v in ROWS]
    _, result = import_csv(url, write(tmp_path, rate_csv(corrected)))
    assert (result[0]["rows_updated"], result[0]["rows_unchanged"]) == (1, 2)


def test_implausible_rows_are_excluded_and_the_run_is_partial(
    url: str, db: Engine, tmp_path: Path
) -> None:
    rows = synthetic_rates(date(2024, 1, 2), ["5.24", "524", "5.25"])
    code, result = import_csv(url, write(tmp_path, rate_csv(rows)))
    assert code == 4
    assert result[0]["status"] == "partial"
    assert result[0]["rows_excluded"] == 1
    findings = query(
        db,
        "SELECT validation_type, status, subject_type, details->>'series'"
        " FROM validation_results ORDER BY validation_type",
    )
    # Synthetic 2024 dates are also stale relative to the run date: reported, not filled in.
    assert [tuple(f) for f in findings] == [
        ("rate_row_rejected", "failed", "reference_rate", SYNTHETIC_SERIES),
        ("stale_latest_rate", "warning", "reference_rate", SYNTHETIC_SERIES),
    ]
    assert query(db, "SELECT count(*) FROM reference_rate_observations")[0][0] == 2


def test_every_value_rejected_is_a_failed_run(url: str, db: Engine, tmp_path: Path) -> None:
    rows = synthetic_rates(date(2024, 1, 2), ["524", "99"])
    code, result = import_csv(url, write(tmp_path, rate_csv(rows)))
    assert code == 1
    assert result[0]["status"] == "failed"
    assert query(db, "SELECT count(*) FROM reference_rate_observations")[0][0] == 0


def test_malformed_file_stores_nothing_and_starts_no_run(
    url: str, db: Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = import_csv(url, write(tmp_path, "date,value\n2024-01-02,five\n"))
    assert code == 1
    assert "The rate file was rejected" in capsys.readouterr().err
    assert query(db, "SELECT count(*) FROM ingestion_runs")[0][0] == 0


def test_refresh_without_a_key_makes_no_request_and_no_run(
    url: str, db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = run(url, "refresh")
    assert code == 3
    assert "FRED_API_KEY" in capsys.readouterr().err
    assert query(db, "SELECT count(*) FROM ingestion_runs")[0][0] == 0


def test_refresh_from_fake_fred_keeps_sources_apart(url: str, db: Engine, tmp_path: Path) -> None:
    import_csv(url, write(tmp_path, rate_csv(ROWS)))
    fake = FakeFred({SYNTHETIC_SERIES: synthetic_rates(date(2024, 1, 2), ["5.30", ".", "5.31"])})
    provider = build_fred_client(
        make_settings(fred_api_key=FAKE_FRED_KEY), transport=httpx.MockTransport(fake)
    )
    code, result = run(url, "refresh", "--series", SYNTHETIC_SERIES, provider=provider)
    assert code == 0
    assert result[0]["run_type"] == "rate_refresh"
    assert result[0]["source"] == "fred"
    assert result[0]["api_requests"] == 1
    # The default start is the earliest stored date for that series from FRED, or ~5 years back.
    assert fake.requests[0].url.params["observation_start"] < "2024-01-02"
    rows = query(
        db,
        "SELECT s.code, count(*) FROM reference_rate_observations r"
        " JOIN data_sources s ON s.id = r.data_source_id GROUP BY s.code ORDER BY s.code",
    )
    assert [tuple(r) for r in rows] == [("fred", 2), ("rate_csv_import", 3)]


def test_provider_failure_is_a_failed_run_with_no_rates(url: str, db: Engine) -> None:
    fake = FakeFred(responses=[httpx.Response(400, json={"error_message": "no"})])
    provider = build_fred_client(
        make_settings(fred_api_key=FAKE_FRED_KEY), transport=httpx.MockTransport(fake)
    )
    code, result = run(url, "refresh", "--start", "2024-01-01", provider=provider)
    assert code == 1
    assert result[0]["status"] == "failed"
    assert result[0]["series"] == "DTB3"
    assert "HTTP 400" in result[0]["error_summary"]
    assert query(db, "SELECT count(*) FROM reference_rate_observations")[0][0] == 0
    (stored,) = query(db, "SELECT status, error_summary FROM ingestion_runs")
    assert stored[0] == "failed"
    assert FAKE_FRED_KEY not in stored[1]


def test_status_lists_coverage_per_source(url: str, tmp_path: Path) -> None:
    import_csv(url, write(tmp_path, rate_csv(ROWS)))
    code, data = run(url, "status")
    assert code == 0
    assert {s["code"] for s in data["sources"]} == {"rate_csv_import", "fred"}
    assert data["coverage"] == [
        {
            "series": SYNTHETIC_SERIES,
            "source": "rate_csv_import",
            "observations": 3,
            "first": "2024-01-02",
            "last": "2024-01-05",
        }
    ]


def test_e2e_seed_risk_data_gives_available_measures_from_user_provided_rows(db: Engine) -> None:
    """The risk e2e flow depends on these SYNTHETIC series covering a full measure window."""
    from sqlalchemy.orm import Session

    from app.services.risk import security_risk
    from tests.e2e_seed import RISK_DAYS, RISK_FREE_SERIES, RISK_SERIES, seed_risk_data

    seed_risk_data(db)
    with db.connect() as connection:
        prices = connection.execute(
            text(
                "SELECT s.symbol, d.code, count(*) FROM market_prices p "
                "JOIN securities s ON s.id = p.security_id "
                "JOIN data_sources d ON d.id = p.data_source_id GROUP BY 1, 2 ORDER BY 1"
            )
        ).all()
        rates = connection.execute(
            text(
                "SELECT r.series_code, d.code, count(*) FROM reference_rate_observations r "
                "JOIN data_sources d ON d.id = r.data_source_id GROUP BY 1, 2"
            )
        ).all()
    assert [tuple(r) for r in prices] == [
        (symbol, "price_csv_import", RISK_DAYS) for symbol in sorted(RISK_SERIES)
    ]
    # One date carries no value and is not stored.
    assert [tuple(r) for r in rates] == [(RISK_FREE_SERIES, "rate_csv_import", RISK_DAYS - 1)]

    with Session(db) as session:
        risk = security_risk(session, "FXDV", 252, "SYNTH-MKT", None)
    assert risk.window.observations == RISK_DAYS - 1
    assert risk.risk_free.source is not None and risk.risk_free.source.user_provided
    for measure in (risk.measures.volatility, risk.measures.sharpe, risk.measures.beta):
        assert measure.status == "available", measure.reason
    assert risk.measures.beta.value is not None and 1.3 < float(risk.measures.beta.value) < 1.7
