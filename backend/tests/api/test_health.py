import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, make_url, text

from tests.conftest import VALID_SEC_USER_AGENT, ClientFactory, run_alembic


def test_api_health_reports_liveness_and_version(client_without_db) -> None:
    response = client_without_db.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "finsight-api"
    assert body["version"] == "0.1.0"
    assert "does not mean the database is reachable" in body["scope_note"]


def test_api_health_is_ok_even_when_database_is_down(client_with_unreachable_db) -> None:
    assert client_with_unreachable_db.get("/api/v1/health").status_code == 200
    assert client_with_unreachable_db.get("/api/v1/health/database").status_code == 503


def test_api_health_reports_missing_configuration_by_name_only(client_without_db) -> None:
    configuration = client_without_db.get("/api/v1/health").json()["configuration"]
    assert configuration["status"] == "incomplete"
    assert {issue["setting"] for issue in configuration["issues"]} == {
        "DATABASE_URL",
        "SEC_USER_AGENT",
    }


def test_api_health_configuration_complete_and_secret_free(client_factory: ClientFactory) -> None:
    client = client_factory(
        database_url="postgresql+psycopg://user:s3cr3t-pw@db/finsight",
        sec_user_agent=VALID_SEC_USER_AGENT,
    )
    response = client.get("/api/v1/health")
    assert response.json()["configuration"] == {"status": "complete", "issues": []}
    assert "s3cr3t-pw" not in response.text
    assert "ops@finsight-tests.io" not in response.text


def test_database_health_not_configured(client_without_db) -> None:
    response = client_without_db.get("/api/v1/health/database")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_configured"
    assert body["database"]["configured"] is False
    assert body["database"]["reachable"] is None


def test_database_health_unavailable(client_with_unreachable_db) -> None:
    response = client_with_unreachable_db.get("/api/v1/health/database")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["database"] == {
        "configured": True,
        "reachable": False,
        "latency_ms": None,
        "server_version": None,
        "error": "OperationalError",
    }
    assert "127.0.0.1" not in response.text
    assert body["migrations"]["up_to_date"] is None


def test_database_health_healthy(client) -> None:
    response = client.get("/api/v1/health/database")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["database"]["reachable"] is True
    assert body["database"]["server_version"].startswith("16")
    assert body["migrations"]["current_revision"] == body["migrations"]["head_revision"]
    assert body["migrations"]["up_to_date"] is True


@pytest.fixture
def scratch_database_url(database_url: str) -> Iterator[str]:
    """A brand-new empty database, dropped afterwards (needs CREATEDB privilege)."""
    name = f"finsight_scratch_{uuid.uuid4().hex[:8]}"
    admin = create_engine(database_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(database_url).set(database=name).render_as_string(hide_password=False)
    try:
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_database_health_tracks_migration_lifecycle(
    scratch_database_url: str, client_factory: ClientFactory
) -> None:
    client = client_factory(database_url=scratch_database_url)

    def status() -> tuple[int, str]:
        response = client.get("/api/v1/health/database")
        return response.status_code, response.json()["status"]

    assert status() == (503, "migrations_pending")

    run_alembic(scratch_database_url, "head")
    assert status() == (200, "healthy")

    run_alembic(scratch_database_url, "base", downgrade=True)
    assert status() == (503, "migrations_pending")

    run_alembic(scratch_database_url, "head")
    engine = create_engine(scratch_database_url)
    with engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = 'from_the_future'"))
    engine.dispose()
    assert status() == (503, "schema_mismatch")
