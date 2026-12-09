from typing import Any

from tests.conftest import VALID_SEC_USER_AGENT, ClientFactory, insert_run


def _sec(client) -> dict[str, Any]:
    items = client.get("/api/v1/data-sources").json()["items"]
    return next(item for item in items if item["code"] == "sec_edgar")


def test_sec_edgar_is_registered_but_not_implemented(client) -> None:
    response = client.get("/api/v1/data-sources")
    assert response.status_code == 200
    sec = _sec(client)
    assert sec["source_type"] == "regulatory_filings"
    assert sec["enabled"] is False
    assert sec["status"]["ingestion"] == "not_implemented"
    assert sec["status"]["data_available"] is False
    assert sec["status"]["last_run"] is None
    assert sec["configuration"]["required_settings"] == ["SEC_USER_AGENT"]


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
