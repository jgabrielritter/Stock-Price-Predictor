from typing import Any

from tests.conftest import VALID_SEC_USER_AGENT, ClientFactory, insert_run


def _sec(client) -> dict[str, Any]:
    items = client.get("/api/v1/data-sources").json()["items"]
    return next(item for item in items if item["code"] == "sec_edgar")


def test_sec_edgar_is_implemented_and_reports_no_data_before_any_run(client) -> None:
    response = client.get("/api/v1/data-sources")
    assert response.status_code == 200
    sec = _sec(client)
    assert sec["source_type"] == "regulatory_filings"
    assert sec["enabled"] is True
    assert sec["status"]["ingestion"] == "ready"
    assert sec["status"]["data_available"] is False
    assert sec["status"]["last_run"] is None
    # Health is not inferred from the API being reachable.
    assert sec["status"]["retrieval_health"] == "unknown"
    assert sec["status"]["last_successful_retrieval_at"] is None
    assert sec["status"]["record_counts"] == {
        "companies": 0,
        "filings": 0,
        "raw_facts": 0,
        "normalized_facts": 0,
        "ticker_map_entries": 0,
    }
    assert sec["status"]["recent_errors"] == []
    assert sec["configuration"]["required_settings"] == ["SEC_USER_AGENT"]


def test_disabled_source_reports_disabled(client, db) -> None:
    from sqlalchemy import text

    with db.begin() as connection:
        connection.execute(text("UPDATE data_sources SET enabled = false"))
    assert _sec(client)["status"]["ingestion"] == "disabled"


def test_failed_and_partial_runs_drive_health_and_recent_errors(client, db) -> None:
    insert_run(db, status="failed", error_summary="boom", api_requests=3)
    status = _sec(client)["status"]
    assert status["retrieval_health"] == "failing"
    assert status["recent_errors"][0]["error_summary"] == "boom"
    assert status["last_attempted_retrieval_at"] is not None
    insert_run(
        db,
        status="partial",
        error_summary="one company failed",
        started_at="2026-03-01T00:00:00Z",
        completed_at="2026-03-01T00:01:00Z",
    )
    status = _sec(client)["status"]
    assert status["retrieval_health"] == "degraded"
    assert [e["status"] for e in status["recent_errors"]] == ["partial", "failed"]


def test_sec_configuration_incomplete_without_contact(client) -> None:
    status = _sec(client)["status"]
    assert status["configuration"] == "incomplete"
    assert status["configuration_messages"][0].startswith("SEC_USER_AGENT:")


def test_sec_configuration_complete_with_contact(
    db, migrated_database: str, client_factory: ClientFactory
) -> None:
    client = client_factory(database_url=migrated_database, sec_user_agent=VALID_SEC_USER_AGENT)
    assert _sec(client)["status"]["configuration"] == "complete"


def test_data_available_only_after_a_successful_run(client, db) -> None:
    insert_run(db, status="failed", error_summary="boom")
    status = _sec(client)["status"]
    assert status["data_available"] is False
    assert status["last_run"]["status"] == "failed"

    insert_run(
        db,
        status="succeeded",
        started_at="2026-02-01T00:00:00Z",
        completed_at="2026-02-01T00:10:00Z",
    )
    status = _sec(client)["status"]
    assert status["data_available"] is True
    assert status["last_successful_run_at"].startswith("2026-02-01T00:10:00")


def test_data_sources_without_database_is_503_problem(client_without_db) -> None:
    response = client_without_db.get("/api/v1/data-sources")
    assert response.status_code == 503
    assert response.json()["type"] == "urn:finsight:problem:database-not-configured"


def test_data_sources_with_unreachable_database_is_503_problem(client_with_unreachable_db) -> None:
    response = client_with_unreachable_db.get("/api/v1/data-sources")
    assert response.status_code == 503
    assert response.json()["type"] == "urn:finsight:problem:database-unavailable"
    assert "127.0.0.1" not in response.text


def test_rate_sources_report_configuration_and_counts(client) -> None:
    sources = {s["code"]: s for s in client.get("/api/v1/data-sources").json()["items"]}
    fred = sources["fred"]["status"]
    assert fred["ingestion"] == "ready"
    assert fred["configuration"] == "incomplete"
    assert fred["configuration_messages"][0].startswith("FRED_API_KEY: Not set.")
    assert fred["rate_counts"] == {
        "series": [],
        "observations": 0,
        "first_date": None,
        "last_date": None,
        "warning_rows": 0,
    }
    csv_source = sources["rate_csv_import"]
    assert csv_source["configuration"]["user_provided"] is True
    assert csv_source["status"]["configuration"] == "complete"
    assert csv_source["status"]["price_counts"] is None
    assert sources["sec_edgar"]["status"]["rate_counts"] is None
