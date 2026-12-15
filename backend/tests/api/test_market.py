"""Securities, stored prices and CSV import over HTTP. All prices are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import ClientFactory, insert_run
from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK, price_csv, synthetic_closes

ROWS = synthetic_closes(date(2024, 1, 2), ["10.00", "10.50", "10.25"])


def import_prices(
    client: TestClient, symbol: str = SYNTHETIC_STOCK, content: str | None = None, **extra: Any
) -> Any:
    body = {"symbol": symbol, "currency": "USD", "csv": content or price_csv(ROWS), **extra}
    return client.post("/api/v1/prices/imports", json=body)


def test_local_only_endpoints_are_refused_in_production(
    client_factory: ClientFactory, migrated_database: str
) -> None:
    client = client_factory(finsight_env="production", database_url=migrated_database)
    for method, path in [
        ("get", "/api/v1/securities"),
        ("get", "/api/v1/securities/SYNTH-A/prices"),
        ("post", "/api/v1/prices/imports"),
        ("post", "/api/v1/portfolios"),
        ("get", "/api/v1/portfolios/1/holdings"),
    ]:
        response = getattr(client, method)(path, **({"json": {}} if method == "post" else {}))
        assert response.status_code == 403, path
        body = response.json()
        assert body["type"] == "urn:finsight:problem:local-only-feature"
        assert "FINSIGHT_ENV=production" in body["detail"]
    # The portfolio list answers, with demo portfolios only (none here) and read-only.
    listed = client.get("/api/v1/portfolios").json()
    assert (listed["items"], listed["read_only"]) == ([], True)
    # Fundamentals stay available.
    assert client.get("/api/v1/data-sources").status_code == 200


def test_import_creates_security_and_labels_the_source(client: TestClient) -> None:
    response = import_prices(client, name="Synthetic A", security_type="stock", file_name="a.csv")
    assert response.status_code == 201
    result = response.json()
    assert result["status"] == "succeeded"
    assert (result["rows_received"], result["rows_inserted"]) == (3, 3)
    assert result["first_date"] == "2024-01-02"

    (security,) = client.get("/api/v1/securities").json()["items"]
    assert security["symbol"] == SYNTHETIC_STOCK
    assert security["currency"] == "USD"
    assert security["security_type"] == "stock"
    assert security["valuation_source"] == "price_csv_import"
    (coverage,) = security["coverage"]
    assert coverage["source"]["user_provided"] is True
    assert coverage["source"]["attribution"] == "User-provided prices (not verified by FinSight)"
    assert coverage["prices"] == 3
    assert coverage["latest_close"] == "10.250000"

    history = client.get(f"/api/v1/securities/{SYNTHETIC_STOCK.lower()}/prices").json()
    assert history["source"]["code"] == "price_csv_import"
    assert [p["close"] for p in history["prices"]] == ["10.000000", "10.500000", "10.250000"]
    assert history["prices"][0]["high"] == "11.000000"
    narrowed = client.get(
        f"/api/v1/securities/{SYNTHETIC_STOCK}/prices?start=2024-01-03&end=2024-01-03"
    ).json()
    assert len(narrowed["prices"]) == 1


def test_rejected_file_lists_every_problem_and_stores_nothing(client: TestClient) -> None:
    response = import_prices(client, content="date,close,bogus\n2024-01-02,abc,1\n")
    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:finsight:problem:price-file-rejected"
    assert body["problems"] == ["line 1: unknown column 'bogus'"]
    assert client.get("/api/v1/securities").json()["items"] == []


def test_partial_import_reports_excluded_rows(client: TestClient) -> None:
    response = import_prices(client, content="date,close\n2024-01-02,10\n2024-01-03,-1\n")
    assert response.status_code == 201
    result = response.json()
    assert result["status"] == "partial"
    assert result["rows_excluded"] == 1
    assert {f["validation_type"] for f in result["findings"]} >= {"price_row_rejected"}


def test_bad_symbol_and_currency_are_422(client: TestClient) -> None:
    assert import_prices(client, symbol="no spaces!").status_code == 422
    response = client.post(
        "/api/v1/prices/imports", json={"symbol": "SYNTH-A", "currency": "US", "csv": "x"}
    )
    assert response.status_code == 422


def test_unknown_security_and_source_are_404(client: TestClient) -> None:
    assert client.get("/api/v1/securities/SYNTH-NONE/prices").status_code == 404
    import_prices(client)
    response = client.get(f"/api/v1/securities/{SYNTHETIC_STOCK}/prices?source=tiingo")
    assert response.status_code == 404


def test_valuation_source_is_the_most_recent_one(client: TestClient, db: Any) -> None:
    import_prices(client, symbol=SYNTHETIC_BENCHMARK)
    # A Tiingo row for a later date (inserted directly: no provider is contacted in tests).
    run_id = insert_run(db)
    from sqlalchemy import text

    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO market_prices (security_id, price_date, data_source_id, close,"
                " currency, ingestion_run_id, retrieved_at)"
                " SELECT s.id, '2024-01-05', d.id, 11, 'USD', :run, now()"
                " FROM securities s, data_sources d"
                " WHERE s.symbol = :symbol AND d.code = 'tiingo'"
            ),
            {"run": run_id, "symbol": SYNTHETIC_BENCHMARK},
        )
    (security,) = client.get("/api/v1/securities").json()["items"]
    assert security["valuation_source"] == "tiingo"
    assert [c["source"]["code"] for c in security["coverage"]] == ["price_csv_import", "tiingo"]
    history = client.get(f"/api/v1/securities/{SYNTHETIC_BENCHMARK}/prices").json()
    assert history["source"]["code"] == "tiingo"
    assert history["available_sources"] == ["price_csv_import", "tiingo"]


def test_data_sources_report_price_sources(client: TestClient) -> None:
    import_prices(client)
    sources = {s["code"]: s for s in client.get("/api/v1/data-sources").json()["items"]}
    csv = sources["price_csv_import"]["status"]
    assert csv["ingestion"] == "ready"
    assert csv["configuration"] == "complete"
    assert csv["data_available"] is True
    assert csv["price_counts"] == {
        "securities": 1,
        "prices": 3,
        "first_date": "2024-01-02",
        "last_date": "2024-01-04",
        "warning_rows": 0,
    }
    tiingo = sources["tiingo"]
    assert tiingo["configuration"]["redistribution_allowed"] is False
    status = tiingo["status"]
    assert status["configuration"] == "incomplete"
    assert any(m.startswith("TIINGO_API_KEY:") for m in status["configuration_messages"])
    assert any(m.startswith("MARKET_DATA_PROVIDER:") for m in status["configuration_messages"])
    assert status["data_available"] is False
    assert status["price_counts"]["prices"] == 0
    assert sources["sec_edgar"]["status"]["price_counts"] is None


def test_tiingo_configured_reports_complete(
    client_factory: ClientFactory, db: Any, migrated_database: str
) -> None:
    client = client_factory(
        database_url=migrated_database,
        market_data_provider="tiingo",
        tiingo_api_key="test-only-not-a-real-key",
    )
    response = client.get("/api/v1/data-sources")
    assert "test-only-not-a-real-key" not in response.text
    tiingo = next(s for s in response.json()["items"] if s["code"] == "tiingo")
    assert tiingo["status"]["configuration"] == "complete"


def test_securities_without_database_is_503(client_without_db: TestClient) -> None:
    response = client_without_db.get("/api/v1/securities")
    assert response.status_code == 503
    response = client_without_db.post(
        "/api/v1/prices/imports",
        json={"symbol": "SYNTH-A", "currency": "USD", "csv": "date,close\n2024-01-02,1\n"},
    )
    assert response.status_code == 503
