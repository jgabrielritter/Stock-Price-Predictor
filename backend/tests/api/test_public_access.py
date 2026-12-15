"""What a shared deployment serves. FinSight has no login, so outside development and test the
API serves public SEC data, read-only demo portfolios and reports on them, and nothing else.

Every operation in the OpenAPI document must be classified below: a route that is neither
public nor refused fails the audit, so a new endpoint cannot be exposed by accident. All prices
and portfolios here are SYNTHETIC.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.conftest import ClientFactory
from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK, weekdays

# Served to anyone. Everything else must be refused with 403 local-only-feature.
PUBLIC = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/health/database"),
    ("GET", "/api/v1/metrics/definitions"),
    ("GET", "/api/v1/metrics/definitions/{metric_id}"),
    ("GET", "/api/v1/companies"),
    ("GET", "/api/v1/companies/{cik}"),
    ("GET", "/api/v1/companies/{cik}/filings"),
    ("GET", "/api/v1/companies/{cik}/facts"),
    ("GET", "/api/v1/companies/{cik}/facts/{fact_id}/source"),
    ("GET", "/api/v1/companies/{cik}/data-quality"),
    ("GET", "/api/v1/companies/{cik}/statements/{statement}"),
    ("GET", "/api/v1/companies/{cik}/metrics"),
    ("GET", "/api/v1/comparisons"),
    ("GET", "/api/v1/data-sources"),
    ("GET", "/api/v1/pipeline/runs"),
    ("GET", "/api/v1/pipeline/runs/{run_id}"),
    ("GET", "/api/v1/reference/sec-mappings"),
    ("GET", "/api/v1/reports/types"),
    # Company and comparison reports, and reports on demo portfolios (checked per report).
    ("POST", "/api/v1/reports"),
    ("GET", "/api/v1/reports/{report_id}"),
    ("GET", "/api/v1/reports/{report_id}/download"),
    # Lists demo portfolios only.
    ("GET", "/api/v1/portfolios"),
}
# Served only for a demo portfolio (403 for any other id, existing or not).
DEMO_READ = {
    ("GET", "/api/v1/portfolios/{portfolio_id}"),
    ("GET", "/api/v1/portfolios/{portfolio_id}/transactions"),
    ("GET", "/api/v1/portfolios/{portfolio_id}/holdings"),
    ("GET", "/api/v1/portfolios/{portfolio_id}/performance"),
    ("GET", "/api/v1/risk/portfolios/{portfolio_id}"),
}
SAMPLE = {
    "cik": "0000000001",
    "metric_id": "gross_margin",
    "fact_id": "1",
    "statement": "income_statement",
    "run_id": "1",
    "symbol": "SYNTH-A",
    "portfolio_id": "1",
    "transaction_id": "1",
    "report_id": "1",
}
DAYS = weekdays(date(2024, 1, 2), 80)


def operations(client: TestClient) -> list[tuple[str, str]]:
    paths: dict[str, dict[str, Any]] = client.get("/api/v1/openapi.json").json()["paths"]
    return [(method.upper(), path) for path, ops in paths.items() for method in ops]


def call(client: TestClient, method: str, path: str) -> Any:
    url = path.format(**SAMPLE)
    if method in ("POST", "PATCH"):
        return client.request(method, url, json={})
    return client.request(method, url)


def test_every_operation_is_classified_and_private_ones_are_refused(
    db: Engine, client_factory: ClientFactory, migrated_database: str
) -> None:
    shared = client_factory(database_url=migrated_database, finsight_env="production")
    seen = operations(shared)
    assert set(seen) >= PUBLIC | DEMO_READ, "a classified route disappeared"
    for method, path in seen:
        response = call(shared, method, path)
        if (method, path) in PUBLIC:
            assert response.status_code != 403, (method, path, response.text)
            continue
        # Private routes, and demo routes for an id that is not a demo portfolio.
        assert response.status_code == 403, (method, path, response.status_code)
        body = response.json()
        assert body["type"] == "urn:finsight:problem:local-only-feature", (method, path)
        assert "FINSIGHT_ENV=production" in body["detail"]


def test_shared_deployments_allow_only_get_from_browsers(
    client_factory: ClientFactory,
) -> None:
    shared = client_factory(finsight_env="production", cors_origins=["https://finsight.test"])
    preflight = shared.options(
        "/api/v1/reports",
        headers={"Origin": "https://finsight.test", "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 400  # cross-origin writes stay refused (same origin is fine)


def import_prices(client: TestClient, symbol: str, base: float) -> None:
    rows = "".join(
        f"{day.isoformat()},{base * (1 + 0.002 * i):.4f}\n" for i, day in enumerate(DAYS)
    )
    response = client.post(
        "/api/v1/prices/imports",
        json={"symbol": symbol, "currency": "USD", "csv": "date,close\n" + rows},
    )
    assert response.status_code == 201, response.text


def make_portfolio(client: TestClient, name: str) -> int:
    created = client.post(
        "/api/v1/portfolios", json={"name": name, "benchmark_symbol": SYNTHETIC_BENCHMARK}
    )
    assert created.status_code == 201, created.text
    pid: int = created.json()["id"]
    for body in (
        {"txn_type": "deposit", "trade_date": DAYS[0].isoformat(), "amount": "10000"},
        {
            "txn_type": "buy",
            "trade_date": DAYS[1].isoformat(),
            "symbol": SYNTHETIC_STOCK,
            "quantity": "10",
            "price": "100",
        },
    ):
        response = client.post(f"/api/v1/portfolios/{pid}/transactions", json=body)
        assert response.status_code == 201, response.text
    return pid


@pytest.fixture
def portfolios(db: Engine, client: TestClient) -> tuple[int, int]:
    import_prices(client, SYNTHETIC_STOCK, 100)
    import_prices(client, SYNTHETIC_BENCHMARK, 400)
    demo = make_portfolio(client, "Demo (SYNTHETIC)")
    private = make_portfolio(client, "Owner's own")
    with db.begin() as connection:
        connection.execute(
            text("UPDATE portfolios SET is_demo = true WHERE id = :id"), {"id": demo}
        )
    return demo, private


def test_a_shared_deployment_serves_demo_portfolios_read_only(
    portfolios: tuple[int, int],
    client: TestClient,
    client_factory: ClientFactory,
    migrated_database: str,
) -> None:
    demo, private = portfolios
    shared = client_factory(database_url=migrated_database, finsight_env="production")

    listed = shared.get("/api/v1/portfolios").json()
    assert listed["read_only"] is True
    assert [(p["id"], p["is_demo"], p["read_only"]) for p in listed["items"]] == [
        (demo, True, True)
    ]
    assert shared.get(f"/api/v1/portfolios/{demo}").json()["read_only"] is True
    # The same answers as the local API, apart from the read-only flag.
    for path in ("holdings", "performance", "transactions"):
        url = f"/api/v1/portfolios/{demo}/{path}"
        assert shared.get(url).json() == client.get(url).json(), path
    assert shared.get(f"/api/v1/risk/portfolios/{demo}").status_code == 200

    # The owner's portfolio, and every write, stay local only.
    for method, url, body in (
        ("GET", f"/api/v1/portfolios/{private}", None),
        ("GET", f"/api/v1/portfolios/{private}/holdings", None),
        ("GET", f"/api/v1/risk/portfolios/{private}", None),
        ("PATCH", f"/api/v1/portfolios/{demo}", {"name": "Renamed"}),
        ("DELETE", f"/api/v1/portfolios/{demo}", None),
        (
            "POST",
            f"/api/v1/portfolios/{demo}/transactions",
            {"txn_type": "deposit", "trade_date": DAYS[5].isoformat(), "amount": "1"},
        ),
        ("POST", f"/api/v1/portfolios/{demo}/transactions/1/void", {"reason": "test"}),
        ("GET", "/api/v1/securities", None),
    ):
        response = shared.request(method, url, json=body)
        assert response.status_code == 403, (method, url)
    assert client.get(f"/api/v1/portfolios/{demo}").json()["name"] == "Demo (SYNTHETIC)"


def test_reports_on_demo_portfolios_are_public_and_others_are_not(
    portfolios: tuple[int, int],
    client: TestClient,
    client_factory: ClientFactory,
    migrated_database: str,
) -> None:
    demo, private = portfolios
    shared = client_factory(database_url=migrated_database, finsight_env="production")
    for params in (
        {"type": "portfolio", "portfolio_id": demo},
        {"type": "portfolio_risk", "portfolio_id": demo, "window": 60},
    ):
        response = shared.post("/api/v1/reports", json={"format": "csv", "params": params})
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["local_only"] is False
        assert shared.get(report["download_path"]).status_code == 200

    refused = shared.post(
        "/api/v1/reports",
        json={"format": "csv", "params": {"type": "portfolio", "portfolio_id": private}},
    )
    assert refused.status_code == 403
    private_report = client.post(
        "/api/v1/reports",
        json={"format": "csv", "params": {"type": "portfolio", "portfolio_id": private}},
    ).json()
    assert private_report["local_only"] is True
    assert shared.get(private_report["download_path"]).status_code == 403


def test_raw_licensed_prices_are_withheld_from_a_public_demo_portfolio(
    portfolios: tuple[int, int],
    client: TestClient,
    client_factory: ClientFactory,
    migrated_database: str,
    db: Engine,
) -> None:
    demo, _ = portfolios
    with db.begin() as connection:  # SYNTHETIC prices relabelled as if Tiingo had stored them
        connection.execute(
            text(
                "UPDATE market_prices SET data_source_id = "
                "(SELECT id FROM data_sources WHERE code = 'tiingo') "
                "WHERE security_id = (SELECT id FROM securities WHERE symbol = :symbol)"
            ),
            {"symbol": SYNTHETIC_STOCK},
        )
    shared = client_factory(database_url=migrated_database, finsight_env="production")
    local = client.get(f"/api/v1/portfolios/{demo}/holdings").json()
    public = shared.get(f"/api/v1/portfolios/{demo}/holdings").json()
    (local_row,) = local["holdings"]
    (public_row,) = public["holdings"]
    assert local_row["price"] is not None
    assert public_row["price"] is None
    assert public_row["price_source"]["code"] == "tiingo"
    assert public_row["market_value"] == local_row["market_value"]
    assert public["totals"] == local["totals"]
    assert [w["code"] for w in public["warnings"]][-1] == "prices_withheld"
    assert SYNTHETIC_STOCK in public["warnings"][-1]["message"]


def test_the_demo_flag_cannot_be_set_over_http(
    portfolios: tuple[int, int], client: TestClient
) -> None:
    _, private = portfolios
    response = client.patch(f"/api/v1/portfolios/{private}", json={"is_demo": True})
    assert response.status_code in (200, 422)
    assert client.get(f"/api/v1/portfolios/{private}").json()["is_demo"] is False
    created = client.post("/api/v1/portfolios", json={"name": "Try", "is_demo": True})
    assert created.status_code in (201, 422)
    if created.status_code == 201:
        assert created.json()["is_demo"] is False
