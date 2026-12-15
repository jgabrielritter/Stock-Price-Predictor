"""Test fixtures.

Database tests need a real PostgreSQL database named by TEST_DATABASE_URL; the suite migrates
it to head and cleans ingestion data between tests. Without it they are skipped, unless
FINSIGHT_REQUIRE_DB_TESTS=1 (set in CI), in which case they fail instead of silently skipping.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from app.core.config import Settings
from app.db.migrations import alembic_config
from app.main import create_app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
REQUIRE_DB = os.environ.get("FINSIGHT_REQUIRE_DB_TESTS") == "1"
# Nothing listens on port 1, so connections are refused immediately.
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://finsight:unused@127.0.0.1:1/finsight"
VALID_SEC_USER_AGENT = "FinSight-tests/0.1 (ops@finsight-tests.io)"


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "finsight_env": "test",
        "log_level": "WARNING",
        "database_url": None,
        "sec_user_agent": None,
        "market_data_provider": None,
        "tiingo_api_key": None,
        "fred_api_key": None,
        "cors_origins": "http://localhost:3000",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DATABASE_URL:
        message = "TEST_DATABASE_URL is not set; database tests need PostgreSQL"
        if REQUIRE_DB:
            pytest.fail(message)
        pytest.skip(message)
    return TEST_DATABASE_URL


def run_alembic(url: str, revision: str, *, downgrade: bool = False) -> None:
    config = alembic_config(url)
    config.attributes["configure_logger"] = False
    (command.downgrade if downgrade else command.upgrade)(config, revision)


@pytest.fixture(scope="session")
def migrated_database(database_url: str) -> str:
    run_alembic(database_url, "head")
    return database_url


@pytest.fixture(scope="session")
def engine(migrated_database: str) -> Iterator[Engine]:
    eng = create_engine(migrated_database)
    yield eng
    eng.dispose()


# Every table written by ingestion. data_sources reference rows are kept.
INGESTION_TABLES = (
    "generated_reports, forecast_points, forecast_evaluations, forecast_runs, "
    "reference_rate_observations, portfolio_transactions, portfolios, market_prices, "
    "corporate_actions, securities, "
    "normalized_fact_sources, normalized_facts, sec_raw_facts, xbrl_concepts, sec_filings, "
    "company_identifiers, sec_ticker_map, sec_source_documents, companies, "
    "validation_results, ingestion_runs"
)


def reset_ingestion_tables(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {INGESTION_TABLES} RESTART IDENTITY"))
        connection.execute(text("UPDATE data_sources SET enabled = true"))


@pytest.fixture
def db(engine: Engine) -> Iterator[Engine]:
    """A migrated database with no ingestion history (data_sources reference rows are kept)."""
    reset_ingestion_tables(engine)
    yield engine
    reset_ingestion_tables(engine)


ClientFactory = Callable[..., TestClient]


@pytest.fixture
def client_factory() -> Iterator[ClientFactory]:
    clients: list[TestClient] = []

    def factory(*, raise_server_exceptions: bool = True, **overrides: Any) -> TestClient:
        client = TestClient(
            create_app(make_settings(**overrides)), raise_server_exceptions=raise_server_exceptions
        )
        client.__enter__()
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(db: Engine, client_factory: ClientFactory, migrated_database: str) -> TestClient:
    return client_factory(database_url=migrated_database)


@pytest.fixture
def client_without_db(client_factory: ClientFactory) -> TestClient:
    return client_factory()


@pytest.fixture
def client_with_unreachable_db(client_factory: ClientFactory) -> TestClient:
    return client_factory(database_url=UNREACHABLE_DATABASE_URL, database_connect_timeout_seconds=1)


def insert_run(engine: Engine, **values: Any) -> int:
    """Insert an ingestion run for tests. Test-only fixture rows, never shipped or displayed."""
    row: dict[str, Any] = {
        "status": "succeeded",
        "started_at": "2026-01-01T00:00:00Z",
        "completed_at": "2026-01-01T00:05:00Z",
        "records_processed": 10,
        "records_failed": 0,
        "error_summary": None,
        "execution_metadata": "{}",
        "api_requests": 0,
    }
    row.update(values)
    with engine.begin() as connection:
        source_id = connection.execute(
            text("SELECT id FROM data_sources WHERE code = 'sec_edgar'")
        ).scalar_one()
        return int(
            connection.execute(
                text(
                    "INSERT INTO ingestion_runs (data_source_id, status, started_at, completed_at,"
                    " records_processed, records_failed, error_summary, execution_metadata,"
                    " api_requests)"
                    " VALUES (:source_id, :status, :started_at, :completed_at,"
                    " :records_processed, :records_failed, :error_summary,"
                    " CAST(:execution_metadata AS jsonb), :api_requests) RETURNING id"
                ),
                {"source_id": source_id, **row},
            ).scalar_one()
        )
