"""``python -m app.cli demo …`` against a real database. Every price here is SYNTHETIC: the demo
generator's invented DEMO-* securities, and SYNTH-* CSV prices standing in for owner data."""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app import cli
from app.demo import seed as demo
from app.demo.synthetic import SECURITIES, TRADING_DAYS
from tests.conftest import ClientFactory, make_settings

END = date(2026, 12, 11)


def run(url: str, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(["demo", *argv], settings=make_settings(database_url=url), stdout=out)
    return code, out.getvalue()


def run_json(url: str, *argv: str) -> tuple[int, Any]:
    code, output = run(url, *argv, "--json")
    return code, json.loads(output) if code == 0 else output


@pytest.fixture
def url(db: Engine, migrated_database: str) -> str:
    return migrated_database


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar()


def test_seed_stores_synthetic_prices_through_tracked_runs_and_builds_the_demo(
    url: str, db: Engine
) -> None:
    code, result = run_json(url, "seed", "--end", END.isoformat())
    assert code == 0
    assert result["securities"] == sorted(s.symbol for s in SECURITIES)
    assert result["demo_prices"] == TRADING_DAYS * len(SECURITIES)
    assert result["last_date"] == END.isoformat()
    assert [p["name"] for p in result["portfolios"]] == [demo.DEMO_NAME]

    # Every price came from the demo source through a succeeded, tracked import run.
    assert (
        scalar(
            db,
            "SELECT count(*) FROM market_prices p JOIN data_sources d ON d.id = p.data_source_id"
            " WHERE d.code <> 'demo_synthetic'",
        )
        == 0
    )
    runs = scalar(
        db,
        "SELECT count(*) FROM ingestion_runs r JOIN data_sources d ON d.id = r.data_source_id"
        " WHERE d.code = 'demo_synthetic' AND r.status = 'succeeded'",
    )
    assert runs == len(SECURITIES)
    assert scalar(db, "SELECT count(*) FROM ingestion_runs WHERE api_requests <> 0") == 0

    # The ledger is valid: the portfolio service accepted every transaction.
    assert scalar(db, "SELECT count(*) FROM portfolio_transactions WHERE voided_at IS NULL") == 9
    assert scalar(db, "SELECT bool_and(is_demo) FROM portfolios") is True


def test_seed_is_deterministic(url: str, db: Engine) -> None:
    query = (
        "SELECT string_agg(s.symbol || p.price_date || p.close, ','"
        " ORDER BY s.symbol, p.price_date)"
        " FROM market_prices p JOIN securities s ON s.id = p.security_id"
    )
    run(url, "seed", "--end", END.isoformat())
    first = scalar(db, query)
    run(url, "seed", "--end", END.isoformat(), "--replace")
    assert scalar(db, query) == first


def test_a_second_seed_is_refused_without_replace(
    url: str, db: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(url, "seed", "--end", END.isoformat())[0] == 0
    first_id = scalar(db, "SELECT id FROM portfolios")

    code, _ = run(url, "seed", "--end", END.isoformat())
    assert code == 1
    assert "--replace" in capsys.readouterr().err
    assert scalar(db, "SELECT id FROM portfolios") == first_id

    code, result = run_json(url, "seed", "--end", END.isoformat(), "--replace")
    assert code == 0
    assert len(result["portfolios"]) == 1
    assert result["portfolios"][0]["id"] != first_id
    assert scalar(db, "SELECT count(*) FROM portfolios") == 1


def import_csv(client: TestClient, symbol: str, csv: str) -> None:
    response = client.post(
        "/api/v1/prices/imports", json={"symbol": symbol, "currency": "USD", "csv": csv}
    )
    assert response.status_code == 201, response.text


def owner_data(client_factory: ClientFactory, url: str) -> int:
    """A private portfolio on SYNTHETIC CSV prices, standing in for the owner's own data."""
    client = client_factory(database_url=url)
    import_csv(client, "SYNTH-A", "date,close\n2024-01-02,10\n2024-01-03,11\n")
    created = client.post("/api/v1/portfolios", json={"name": "Mine"})
    pid = int(created.json()["id"])
    for body in (
        {"txn_type": "deposit", "trade_date": "2024-01-02", "amount": "100"},
        {
            "txn_type": "buy",
            "trade_date": "2024-01-02",
            "symbol": "SYNTH-A",
            "quantity": "2",
            "price": "10",
        },
    ):
        assert client.post(f"/api/v1/portfolios/{pid}/transactions", json=body).status_code == 201
    return pid


def test_remove_deletes_only_the_demo(url: str, db: Engine, client_factory: ClientFactory) -> None:
    mine = owner_data(client_factory, url)
    run(url, "seed", "--end", END.isoformat())

    code, before = run_json(url, "remove")
    assert code == 0
    assert before["demo_prices"] == TRADING_DAYS * len(SECURITIES)

    assert scalar(db, "SELECT array_agg(id) FROM portfolios") == [mine]
    assert scalar(db, "SELECT count(*) FROM portfolio_transactions") == 2
    assert scalar(db, "SELECT count(*) FROM securities WHERE symbol LIKE 'DEMO-%'") == 0
    assert scalar(db, "SELECT array_agg(symbol) FROM securities") == ["SYNTH-A"]
    assert scalar(db, "SELECT count(*) FROM market_prices") == 2

    code, after = run_json(url, "status")
    assert (code, after["demo_prices"], after["portfolios"]) == (0, 0, [])


def test_seed_refuses_demo_symbols_priced_by_another_source(
    url: str, db: Engine, client_factory: ClientFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    client = client_factory(database_url=url)
    import_csv(client, "DEMO-VALUE", "date,close\n2024-01-02,10\n")

    assert run(url, "seed", "--end", END.isoformat())[0] == 1
    assert "DEMO-VALUE" in capsys.readouterr().err
    assert scalar(db, "SELECT count(*) FROM portfolios") == 0
    assert scalar(db, "SELECT count(*) FROM market_prices") == 1


def test_seed_refuses_a_private_portfolio_with_the_demo_name(
    url: str, db: Engine, client_factory: ClientFactory
) -> None:
    client = client_factory(database_url=url)
    assert client.post("/api/v1/portfolios", json={"name": demo.DEMO_NAME}).status_code == 201
    assert run(url, "seed", "--end", END.isoformat())[0] == 1
    assert scalar(db, "SELECT bool_or(is_demo) FROM portfolios") is False


def test_the_seeded_demo_is_what_a_shared_deployment_serves(
    url: str, client_factory: ClientFactory
) -> None:
    run(url, "seed", "--end", END.isoformat())
    shared = client_factory(
        database_url=url, finsight_env="production", cors_origins="https://demo.example"
    )
    listing = shared.get("/api/v1/portfolios").json()
    assert listing["read_only"] is True
    assert "only demo portfolios" in listing["owner_note"]
    (portfolio,) = listing["items"]
    pid = portfolio["id"]

    holdings = shared.get(f"/api/v1/portfolios/{pid}/holdings").json()
    assert {h["symbol"] for h in holdings["holdings"]} == {s.symbol for s in SECURITIES}
    assert {h["price_source"]["code"] for h in holdings["holdings"]} == {"demo_synthetic"}
    # Generated prices are FinSight's own, so they are shown, not withheld.
    assert all(h["price"] is not None for h in holdings["holdings"])
    assert holdings["warnings"] == []
    assert Decimal(holdings["totals"]["deposits"]) == Decimal("110000")

    performance = shared.get(f"/api/v1/portfolios/{pid}/performance").json()
    assert performance["status"] == "available"
    assert performance["benchmark"]["symbol"] == "DEMO-INDEX"

    risk = shared.get(f"/api/v1/risk/portfolios/{pid}").json()
    assert risk["measures"]["volatility"]["status"] == "available"
    # No risk-free rate is seeded, so Sharpe is honestly unavailable rather than invented.
    assert risk["measures"]["sharpe"]["reason"] == "no_risk_free_rate"

    assert shared.post(f"/api/v1/portfolios/{pid}/transactions", json={}).status_code == 403


def test_the_demo_source_is_reported_as_implemented(
    url: str, client_factory: ClientFactory
) -> None:
    client = client_factory(database_url=url)
    items = client.get("/api/v1/data-sources").json()["items"]
    (source,) = [s for s in items if s["code"] == "demo_synthetic"]
    assert source["configuration"]["synthetic"] is True
    assert source["status"]["ingestion"] == "ready"


def test_status_needs_the_migration(url: str, db: Engine) -> None:
    factory: sessionmaker[Session] = sessionmaker(db)
    with db.begin() as connection:
        connection.execute(
            text("UPDATE data_sources SET code = 'x_demo' WHERE code = 'demo_synthetic'")
        )
    try:
        with pytest.raises(demo.DemoError, match="alembic upgrade head"):
            demo.status(factory)
    finally:
        with db.begin() as connection:
            connection.execute(
                text("UPDATE data_sources SET code = 'demo_synthetic' WHERE code = 'x_demo'")
            )
