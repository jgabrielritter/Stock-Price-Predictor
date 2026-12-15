"""Price import and refresh, run in-process against SYNTHETIC prices (no provider access)."""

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
from app.market_data.provider import MarketDataProvider
from app.market_data.tiingo import build_tiingo_client
from tests.conftest import make_settings
from tests.price_helpers import (
    FAKE_TIINGO_KEY,
    SYNTHETIC_BENCHMARK,
    SYNTHETIC_STOCK,
    FakeTiingo,
    price_csv,
    synthetic_closes,
    tiingo_rows,
)

ROWS = synthetic_closes(date(2024, 1, 2), ["10.00", "10.50", "10.25", "11.00"])


@pytest.fixture
def url(db: Engine, migrated_database: str) -> str:
    return migrated_database


def run(url: str, *argv: str, provider: Any = None, **settings: Any) -> tuple[int, Any]:
    out = io.StringIO()
    factory = None
    if provider is not None:
        chosen: MarketDataProvider = provider

        def factory(_: Settings) -> MarketDataProvider:
            return chosen

    code = cli.main(
        ["prices", *argv, "--json"],
        settings=make_settings(database_url=url, **settings),
        stdout=out,
        price_provider_factory=factory,
    )
    output = out.getvalue()
    return code, json.loads(output) if output else None


def write(tmp_path: Path, content: str, name: str = "synthetic.csv") -> str:
    path = tmp_path / name
    path.write_text(content)
    return str(path)


def import_csv(url: str, path: str, symbol: str = SYNTHETIC_STOCK, *extra: str) -> tuple[int, Any]:
    return run(url, "import-csv", "--symbol", symbol, "--currency", "USD", "--file", path, *extra)


def query(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(text(sql), params))


def test_csv_import_stores_labelled_prices_and_a_run(url: str, db: Engine, tmp_path: Path) -> None:
    code, (summary,) = import_csv(
        url, write(tmp_path, price_csv(ROWS)), SYNTHETIC_STOCK, "--name", "Synthetic A"
    )
    assert code == cli.EXIT_SUCCEEDED
    assert summary["status"] == "succeeded"
    assert summary["source"] == "price_csv_import"
    assert (summary["rows_received"], summary["rows_inserted"]) == (4, 4)
    assert summary["first_date"] == "2024-01-02" and summary["last_date"] == "2024-01-05"
    prices = query(
        db,
        "SELECT p.price_date, p.close, p.currency, p.validation_status, d.code, p.ingestion_run_id"
        " FROM market_prices p JOIN data_sources d ON d.id = p.data_source_id ORDER BY 1",
    )
    assert (prices[0][1], prices[0][4]) == (Decimal("10.000000"), "price_csv_import")
    assert {r[5] for r in prices} == {summary["run_id"]}
    (security,) = query(db, "SELECT symbol, name, currency, security_type FROM securities")
    assert tuple(security) == (SYNTHETIC_STOCK, "Synthetic A", "USD", "other")
    (run_row,) = query(
        db,
        "SELECT status, run_type, records_processed, api_requests, execution_metadata"
        " FROM ingestion_runs",
    )
    assert run_row[:4] == ("succeeded", "price_import", 4, 0)
    metadata = run_row[4]
    assert metadata["parameters"]["file_name"] == "synthetic.csv"
    assert len(metadata["parameters"]["file_sha256"]) == 64
    assert "/" not in metadata["parameters"]["file_name"]  # no local paths recorded


def test_reimport_counts_unchanged_and_corrected_rows(url: str, db: Engine, tmp_path: Path) -> None:
    path = write(tmp_path, price_csv(ROWS))
    import_csv(url, path)
    _, (again,) = import_csv(url, path)
    assert (again["rows_inserted"], again["rows_updated"], again["rows_unchanged"]) == (0, 0, 4)
    corrected = list(ROWS)
    corrected[1] = (corrected[1][0], Decimal("10.40"))
    _, (fixed,) = import_csv(url, write(tmp_path, price_csv(corrected), "fixed.csv"))
    assert (fixed["rows_updated"], fixed["rows_unchanged"]) == (1, 3)
    (close,) = query(db, "SELECT close FROM market_prices WHERE price_date = '2024-01-03'")
    assert close[0] == Decimal("10.400000")


def test_bad_rows_are_excluded_and_the_run_is_partial(url: str, db: Engine, tmp_path: Path) -> None:
    content = "date,high,low,close\n2024-01-02,11,9,10\n2024-01-03,9,11,10\n2024-01-04,11,9,0\n"
    code, (summary,) = import_csv(url, write(tmp_path, content))
    assert code == cli.EXIT_PARTIAL
    assert summary["status"] == "partial"
    assert (summary["rows_stored"], summary["rows_excluded"]) == (1, 2)
    assert query(db, "SELECT count(*) FROM market_prices")[0][0] == 1
    (result,) = query(
        db,
        "SELECT status, affected_records, details, security_id FROM validation_results"
        " WHERE validation_type = 'price_row_rejected'",
    )
    assert result[0] == "failed" and result[1] == 2
    assert result[2]["reasons"] == {
        "high_below_low": 1,
        "price_not_positive": 1,
        "close_outside_range": 1,  # a close of 0 is also below the low of 9
    }
    assert result[3] is not None


def test_every_row_rejected_is_a_failed_run(url: str, db: Engine, tmp_path: Path) -> None:
    code, (summary,) = import_csv(url, write(tmp_path, "date,close\n2024-01-02,-5\n"))
    assert code == cli.EXIT_FAILED
    assert summary["status"] == "failed"
    assert query(db, "SELECT count(*) FROM market_prices")[0][0] == 0


def test_malformed_file_stores_nothing_and_starts_no_run(
    url: str, db: Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = import_csv(url, write(tmp_path, "date,close,extra\n2024-01-02,1,x\n"))
    assert code == cli.EXIT_FAILED
    assert "unknown column 'extra'" in capsys.readouterr().err
    assert query(db, "SELECT count(*) FROM ingestion_runs")[0][0] == 0


def test_currency_is_never_mixed_for_one_security(url: str, db: Engine, tmp_path: Path) -> None:
    path = write(tmp_path, price_csv(ROWS))
    import_csv(url, path)
    code, (summary,) = run(
        url, "import-csv", "--symbol", SYNTHETIC_STOCK, "--currency", "EUR", "--file", path
    )
    assert code == cli.EXIT_FAILED
    assert "does not mix currencies" in summary["error_summary"]
    assert {r[0] for r in query(db, "SELECT currency FROM market_prices")} == {"USD"}


def test_refresh_without_configuration_makes_no_request_and_no_run(
    url: str, db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = run(url, "refresh", "--symbol", SYNTHETIC_BENCHMARK)
    assert code == cli.EXIT_CONFIGURATION
    assert "MARKET_DATA_PROVIDER" in capsys.readouterr().err
    assert query(db, "SELECT count(*) FROM ingestion_runs")[0][0] == 0


def tiingo_settings() -> dict[str, Any]:
    return {"market_data_provider": "tiingo", "tiingo_api_key": FAKE_TIINGO_KEY}


def test_refresh_from_fake_tiingo_keeps_sources_apart(url: str, db: Engine, tmp_path: Path) -> None:
    import_csv(url, write(tmp_path, price_csv(ROWS)), SYNTHETIC_BENCHMARK)
    rows = tiingo_rows(ROWS)
    rows[2]["divCash"] = 0.1
    calls = FakeTiingo({SYNTHETIC_BENCHMARK: rows})
    provider = build_tiingo_client(
        make_settings(**tiingo_settings()), transport=httpx.MockTransport(calls)
    )
    code, (summary,) = run(
        url,
        "refresh",
        "--symbol",
        SYNTHETIC_BENCHMARK,
        "--start",
        "2024-01-01",
        provider=provider,
        **tiingo_settings(),
    )
    assert code == cli.EXIT_SUCCEEDED, summary
    provider = build_tiingo_client(  # the CLI closes the provider it was given
        make_settings(**tiingo_settings()), transport=httpx.MockTransport(calls)
    )
    code, (later,) = run(
        url, "refresh", "--symbol", SYNTHETIC_BENCHMARK, provider=provider, **tiingo_settings()
    )
    assert later["rows_unchanged"] == 4
    assert summary["source"] == "tiingo"
    assert summary["api_requests"] == 2
    # A later refresh with no --start re-fetches from the earliest date stored *from Tiingo*
    # (so re-adjusted closes replace every stored day). CSV rows for the symbol do not count.
    assert calls.requests[3].url.params["startDate"] == "2024-01-02"
    by_source = query(
        db,
        "SELECT d.code, count(*) FROM market_prices p JOIN data_sources d"
        " ON d.id = p.data_source_id GROUP BY d.code ORDER BY d.code",
    )
    assert [tuple(r) for r in by_source] == [("price_csv_import", 4), ("tiingo", 4)]
    (action,) = query(db, "SELECT action_type, ex_date, cash_amount FROM corporate_actions")
    assert tuple(action) == ("cash_dividend", date(2024, 1, 4), Decimal("0.100000"))


def test_provider_failure_is_a_failed_run_with_no_prices(url: str, db: Engine) -> None:
    calls = FakeTiingo(responses=[httpx.Response(429)] * 5)
    provider = build_tiingo_client(
        make_settings(**tiingo_settings(), tiingo_max_retries=0),
        transport=httpx.MockTransport(calls),
    )
    code, (summary,) = run(
        url,
        "refresh",
        "--symbol",
        SYNTHETIC_BENCHMARK,
        "--start",
        "2024-01-01",
        provider=provider,
        **tiingo_settings(),
    )
    assert code == cli.EXIT_FAILED
    assert "rate limit" in summary["error_summary"]
    (run_row,) = query(db, "SELECT status, api_requests, error_summary FROM ingestion_runs")
    assert run_row[0] == "failed" and run_row[1] == 1
    assert FAKE_TIINGO_KEY not in run_row[2]
    assert query(db, "SELECT count(*) FROM market_prices")[0][0] == 0


def test_status_lists_coverage_per_source(url: str, tmp_path: Path) -> None:
    import_csv(url, write(tmp_path, price_csv(ROWS)))
    code, data = run(url, "status")
    assert code == cli.EXIT_SUCCEEDED
    assert data["coverage"] == [
        {
            "symbol": SYNTHETIC_STOCK,
            "source": "price_csv_import",
            "prices": 4,
            "first": "2024-01-02",
            "last": "2024-01-05",
        }
    ]
    assert {s["code"] for s in data["sources"]} == {"demo_synthetic", "price_csv_import", "tiingo"}


def test_e2e_seed_prices_are_stored_as_user_provided_synthetic_rows(db: Engine) -> None:
    from tests.e2e_seed import SYNTHETIC_PRICES, seed_prices

    seed_prices(db)
    with db.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT s.symbol, d.code, count(*), min(p.price_date), max(p.close) "
                "FROM market_prices p JOIN securities s ON s.id = p.security_id "
                "JOIN data_sources d ON d.id = p.data_source_id GROUP BY 1, 2 ORDER BY 1"
            )
        ).all()
    assert [(r[0], r[1], r[2], r[3]) for r in rows] == [
        (symbol, "price_csv_import", 5, date(2024, 1, 2)) for symbol in sorted(SYNTHETIC_PRICES)
    ]
    assert {r[0]: r[4] for r in rows} == {"SYNTH-A": Decimal("110"), "SYNTH-IDX": Decimal("420")}
    assert all(symbol.startswith("SYNTH") for symbol in SYNTHETIC_PRICES)
