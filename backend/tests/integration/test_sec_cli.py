"""CLI commands and exit codes, run in-process against SYNTHETIC fixtures (no SEC access)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import Engine

from app import cli
from tests.conftest import VALID_SEC_USER_AGENT, make_settings
from tests.sec_helpers import DEVICES, INDUSTRIAL, SHELL, FixtureTransport, make_client


def run(
    database_url: str | None,
    *argv: str,
    transport: httpx.BaseTransport | None = None,
    user_agent: str | None = VALID_SEC_USER_AGENT,
    with_client: bool = True,
) -> tuple[int, str]:
    out = io.StringIO()
    settings = make_settings(database_url=database_url, sec_user_agent=user_agent)
    client = make_client(transport or FixtureTransport()) if with_client else None
    code = cli.main(["sec", *argv], settings=settings, client=client, stdout=out)
    return code, out.getvalue()


def run_json(database_url: str, *argv: str, **kwargs: Any) -> tuple[int, Any]:
    code, output = run(database_url, *argv, "--json", **kwargs)
    return code, json.loads(output)


@pytest.fixture
def url(db: Engine, migrated_database: str) -> str:
    return migrated_database


def test_missing_user_agent_is_a_configuration_error_without_requests(
    url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = run(url, "ingest", "--cik", DEVICES, user_agent=None, with_client=False)
    assert code == cli.EXIT_CONFIGURATION
    err = capsys.readouterr().err
    assert "SEC_USER_AGENT" in err
    assert "No SEC request was made" in err


def test_placeholder_user_agent_is_rejected(url: str) -> None:
    code, _ = run(url, "refresh-tickers", user_agent="FinSight me@example.com", with_client=False)
    assert code == cli.EXIT_CONFIGURATION


def test_missing_database_url_is_a_configuration_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, _ = run(None, "status")
    assert code == cli.EXIT_CONFIGURATION
    assert "DATABASE_URL" in capsys.readouterr().err


def test_usage_errors(url: str) -> None:
    assert run(url, "ingest")[0] == cli.EXIT_USAGE  # no target
    assert run(url, "ingest", "--cik", "not-a-cik")[0] == cli.EXIT_USAGE
    assert run(url, "no-such-command")[0] == cli.EXIT_USAGE
    assert cli.main(["sec", "--help"], stdout=io.StringIO()) == cli.EXIT_SUCCEEDED


def test_ingest_by_cik_success_and_json_summary(url: str) -> None:
    code, data = run_json(url, "ingest", "--cik", "9990000001")
    assert code == cli.EXIT_SUCCEEDED
    assert data["status"] == "succeeded"
    assert data["counters"]["companies_processed"] == 1
    assert data["companies"][0]["cik"] == DEVICES


def test_partial_run_exit_code(url: str) -> None:
    code, output = run(url, "ingest", "--cik", DEVICES, "--cik", SHELL)
    assert code == cli.EXIT_PARTIAL
    assert "PARTIAL" in output
    assert "HTTP 404" in output


def test_failed_run_exit_code(url: str) -> None:
    code, _ = run(url, "ingest", "--cik", "0000000042")
    assert code == cli.EXIT_FAILED


def test_ingest_by_ticker_requires_ticker_map(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run(url, "ingest", "--ticker", "FXDV")
    assert code == cli.EXIT_USAGE
    assert "refresh-tickers" in capsys.readouterr().err

    assert run(url, "refresh-tickers")[0] == cli.EXIT_SUCCEEDED
    code, data = run_json(url, "ingest", "--ticker", "fxdv")
    assert code == cli.EXIT_SUCCEEDED
    assert data["companies"][0]["cik"] == DEVICES


def test_tickers_file(url: str, tmp_path: Path) -> None:
    run(url, "refresh-tickers")
    path = tmp_path / "companies.txt"
    path.write_text(f"# watch list\nFXDV\n{INDUSTRIAL}  # by CIK\n\n")
    code, data = run_json(url, "refresh-metadata", "--tickers-file", str(path))
    assert code == cli.EXIT_SUCCEEDED
    assert {c["cik"] for c in data["companies"]} == {DEVICES, INDUSTRIAL}
    assert {c["facts"] for c in data["companies"]} == {"not_requested"}
    assert data["run_type"] == "metadata_refresh"


def test_refresh_facts_and_reprocess(url: str) -> None:
    run(url, "ingest", "--cik", DEVICES)
    code, data = run_json(url, "refresh-facts", "--cik", DEVICES)
    assert code == cli.EXIT_SUCCEEDED
    assert data["companies"][0]["facts"] == "unchanged"
    code, data = run_json(url, "refresh-facts", "--cik", DEVICES, "--force")
    assert data["companies"][0]["facts"] == "ingested"

    transport = FixtureTransport()
    code, data = run_json(url, "reprocess", transport=transport)
    assert code == cli.EXIT_SUCCEEDED
    assert data["run_type"] == "reprocess"
    assert transport.requests == []


def test_reprocess_without_user_agent_is_allowed(url: str) -> None:
    run(url, "ingest", "--cik", DEVICES)
    code, _ = run(url, "reprocess", "--cik", DEVICES, user_agent=None, with_client=False)
    assert code == cli.EXIT_SUCCEEDED


def test_resolve_and_status(url: str) -> None:
    run(url, "refresh-tickers")
    code, output = run(url, "resolve", "FXDV")
    assert code == cli.EXIT_SUCCEEDED
    assert DEVICES in output
    assert run(url, "resolve", "zzzz-nothing")[0] == cli.EXIT_FAILED

    run(url, "ingest", "--cik", DEVICES)
    code, data = run_json(url, "status", "--cik", DEVICES)
    assert code == cli.EXIT_SUCCEEDED
    assert data["source_enabled"] is True
    assert data["counts"]["companies"] == 1
    assert data["company"]["last_ingestion_status"] == "succeeded"
    assert data["recent_runs"][0]["run_type"] == "company_ingest"
    assert run(url, "status", "--cik", "0000000042")[0] == cli.EXIT_USAGE
