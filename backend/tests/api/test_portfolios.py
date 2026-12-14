"""Portfolios, the ledger, holdings and performance over HTTP. All prices are SYNTHETIC.

The worked example and its hand-computed figures are in tests/unit/test_portfolio_accounting.py;
here the same ledger goes through the API and the database.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK

A = SYNTHETIC_STOCK


def csv(rows: list[tuple[str, str]], adj: bool = False) -> str:
    header = "date,close,adj_close" if adj else "date,close"
    lines = [header] + [f"{d},{c},{c}" if adj else f"{d},{c}" for d, c in rows]
    return "\n".join(lines) + "\n"


def import_prices(client: TestClient, symbol: str, rows: list[tuple[str, str]], **kw: Any) -> None:
    response = client.post(
        "/api/v1/prices/imports",
        json={"symbol": symbol, "currency": kw.pop("currency", "USD"), "csv": csv(rows, **kw)},
    )
    assert response.status_code == 201, response.text


def create(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/v1/portfolios", json={"name": "Synthetic test", **body})
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def add(client: TestClient, pid: int, **body: Any) -> Any:
    return client.post(f"/api/v1/portfolios/{pid}/transactions", json=body)


WORKED = [
    {"txn_type": "deposit", "trade_date": "2024-01-02", "amount": "10000"},
    {"txn_type": "buy", "trade_date": "2024-01-02", "symbol": A, "quantity": "10", "price": "100",
     "fees": "5"},
    {"txn_type": "buy", "trade_date": "2024-01-03", "symbol": A, "quantity": "10", "price": "110",
     "fees": "5"},
    {"txn_type": "sell", "trade_date": "2024-01-04", "symbol": A, "quantity": "15",
     "price": "120", "fees": "6"},
    {"txn_type": "dividend", "trade_date": "2024-01-05", "symbol": A, "amount": "10"},
    {"txn_type": "split", "trade_date": "2024-01-08", "symbol": A, "split_ratio": "2"},
    {"txn_type": "fee", "trade_date": "2024-01-09", "amount": "4"},
    {"txn_type": "withdrawal", "trade_date": "2024-01-09", "amount": "1000"},
]  # fmt: skip


def test_create_list_rename_and_delete(client: TestClient) -> None:
    created = create(client, cost_basis_method="average_cost", benchmark_symbol="synth-idx")
    assert created["base_currency"] == "USD"
    assert created["benchmark_symbol"] == SYNTHETIC_BENCHMARK
    assert created["is_demo"] is False and created["transaction_count"] == 0
    listing = client.get("/api/v1/portfolios").json()
    assert [p["id"] for p in listing["items"]] == [created["id"]]
    assert "no accounts" in listing["owner_note"]

    duplicate = client.post("/api/v1/portfolios", json={"name": "SYNTHETIC TEST"})
    assert duplicate.status_code == 409
    assert duplicate.json()["type"] == "urn:finsight:problem:conflict"

    patched = client.patch(
        f"/api/v1/portfolios/{created['id']}",
        json={"name": "Renamed", "benchmark_symbol": None, "cost_basis_method": "fifo"},
    ).json()
    assert (patched["name"], patched["benchmark_symbol"], patched["cost_basis_method"]) == (
        "Renamed",
        None,
        "fifo",
    )
    untouched = client.patch(f"/api/v1/portfolios/{created['id']}", json={}).json()
    assert untouched["name"] == "Renamed"

    assert client.delete(f"/api/v1/portfolios/{created['id']}").status_code == 204
    assert client.get(f"/api/v1/portfolios/{created['id']}").status_code == 404


def test_blank_name_is_rejected(client: TestClient) -> None:
    assert client.post("/api/v1/portfolios", json={"name": "   "}).status_code == 422
    assert client.post("/api/v1/portfolios", json={"name": ""}).status_code == 422


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"txn_type": "buy", "trade_date": "2024-01-02", "symbol": A, "quantity": "1"},
         "price is required for buy"),
        ({"txn_type": "deposit", "trade_date": "2024-01-02", "amount": "1", "symbol": A},
         "symbol is not used for deposit"),
        ({"txn_type": "dividend", "trade_date": "2024-01-02", "symbol": A, "amount": "1",
          "fees": "1"}, "fees is not used for dividend"),
        ({"txn_type": "split", "trade_date": "2024-01-02", "symbol": A, "split_ratio": "1"},
         "split_ratio 1 changes nothing"),
        ({"txn_type": "withdrawal", "trade_date": "2024-01-02", "amount": "-5"}, "greater than 0"),
        ({"txn_type": "buy", "trade_date": "2024-01-02", "symbol": A, "quantity": "1",
          "price": "1.0000001"}, "decimal places"),
    ],
)  # fmt: skip
def test_transaction_fields_must_match_the_type(
    client: TestClient, body: dict[str, Any], message: str
) -> None:
    pid = create(client)["id"]
    response = add(client, pid, **body)
    assert response.status_code == 422
    assert message in str(response.json()["errors"])


def test_future_trade_date_is_rejected(client: TestClient) -> None:
    pid = create(client)["id"]
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    response = add(client, pid, txn_type="deposit", trade_date=tomorrow, amount="1")
    assert response.status_code == 422


def test_ledger_conflicts_are_refused_before_storing(client: TestClient) -> None:
    pid = create(client)["id"]
    add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="1000")
    buy = add(client, pid, txn_type="buy", trade_date="2024-01-03", symbol=A, quantity="5",
              price="10").json()  # fmt: skip
    add(client, pid, txn_type="sell", trade_date="2024-01-05", symbol=A, quantity="5", price="11")
    # Back-dated sale before the buy: the replay fails, nothing is stored.
    early = add(client, pid, txn_type="sell", trade_date="2024-01-02", symbol=A, quantity="1",
                price="10")  # fmt: skip
    assert early.status_code == 422
    assert early.json()["type"] == "urn:finsight:problem:ledger-conflict"
    assert "only 0 are held" in early.json()["detail"]
    # Voiding the buy the later sale depends on is refused too.
    void = client.post(
        f"/api/v1/portfolios/{pid}/transactions/{buy['id']}/void", json={"reason": "typo"}
    )
    assert void.status_code == 422
    items = client.get(f"/api/v1/portfolios/{pid}/transactions").json()["items"]
    assert len(items) == 3 and all(t["voided_at"] is None for t in items)


def test_void_keeps_the_row_and_removes_it_from_the_math(client: TestClient) -> None:
    pid = create(client)["id"]
    deposit = add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="500").json()
    assert deposit["cash_effect"] == "500.000000"
    voided = client.post(
        f"/api/v1/portfolios/{pid}/transactions/{deposit['id']}/void",
        json={"reason": "Entered twice"},
    ).json()
    assert voided["void_reason"] == "Entered twice" and voided["voided_at"]
    again = client.post(
        f"/api/v1/portfolios/{pid}/transactions/{deposit['id']}/void", json={"reason": "x"}
    )
    assert again.status_code == 409
    assert len(client.get(f"/api/v1/portfolios/{pid}/transactions").json()["items"]) == 1
    active = client.get(f"/api/v1/portfolios/{pid}/transactions?include_voided=false").json()
    assert active["items"] == []
    assert client.get(f"/api/v1/portfolios/{pid}/holdings").json()["totals"]["cash"] == "0.000000"
    assert client.get(f"/api/v1/portfolios/{pid}").json()["transaction_count"] == 0
    other = create(client, name="Other")["id"]
    elsewhere = f"/api/v1/portfolios/{other}/transactions/{deposit['id']}/void"
    assert client.post(elsewhere, json={"reason": "x"}).status_code == 404


@pytest.mark.parametrize(
    ("method", "basis", "unrealized", "realized"),
    [
        ("fifo", "552.500000", "47.500000", "236.500000"),
        ("average_cost", "527.500000", "72.500000", "211.500000"),
    ],
)
def test_worked_example_holdings(
    client: TestClient, method: str, basis: str, unrealized: str, realized: str
) -> None:
    pid = create(client, cost_basis_method=method)["id"]
    for body in WORKED:
        response = add(client, pid, **body)
        assert response.status_code == 201, response.text
    import_prices(client, A, [("2024-01-09", "60")])
    holdings = client.get(f"/api/v1/portfolios/{pid}/holdings?as_of=2024-01-09").json()
    (holding,) = holdings["holdings"]
    assert holding["quantity"] == "10.00000000"
    assert holding["cost_basis"] == basis
    assert holding["market_value"] == "600.000000"
    assert holding["unrealized_pnl"] == unrealized
    assert holding["realized_pnl"] == realized
    assert holding["price_date"] == "2024-01-09"
    assert holding["price_source"]["user_provided"] is True
    assert holding["weight"] == "0.0645855759"  # 600 / 9290
    totals = holdings["totals"]
    assert totals["cash"] == "8690.000000"
    assert totals["total_value"] == "9290.000000"
    assert totals["fees"] == "20.000000"
    assert totals["dividends"] == "10.000000"
    assert {w["code"] for w in holdings["warnings"]} == {"user_provided_prices"}

    ledger = client.get(f"/api/v1/portfolios/{pid}/transactions").json()["items"]
    assert [t["cash_effect"] for t in ledger] == [
        "10000.000000",
        "-1005.000000",
        "-1105.000000",
        "1794.000000",
        "10.000000",
        "0.000000",
        "-4.000000",
        "-1000.000000",
    ]


def test_unpriced_and_currency_mismatch_positions_are_excluded(client: TestClient) -> None:
    pid = create(client)["id"]
    add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="1000")
    add(client, pid, txn_type="buy", trade_date="2024-01-02", symbol=A, quantity="1", price="10")
    add(client, pid, txn_type="buy", trade_date="2024-01-02", symbol="SYNTH-EU", quantity="1",
        price="10")  # fmt: skip
    import_prices(client, "SYNTH-EU", [("2024-01-02", "12")], currency="EUR")
    holdings = client.get(f"/api/v1/portfolios/{pid}/holdings?as_of=2024-01-02").json()
    codes = {(w["code"], w.get("symbol")) for w in holdings["warnings"]}
    assert ("unpriced_position", A) in codes
    assert ("currency_mismatch", "SYNTH-EU") in codes
    assert holdings["totals"]["market_value"] == "0.000000"
    assert holdings["totals"]["total_value"] == "980.000000"
    assert holdings["totals"]["unpriced_positions"] == 2


def test_negative_cash_warns_and_blocks_performance(client: TestClient) -> None:
    pid = create(client)["id"]
    add(client, pid, txn_type="buy", trade_date="2024-01-02", symbol=A, quantity="1", price="10")
    import_prices(client, A, [("2024-01-02", "10")])
    holdings = client.get(f"/api/v1/portfolios/{pid}/holdings?as_of=2024-01-02").json()
    assert "negative_cash" in {w["code"] for w in holdings["warnings"]}
    perf = client.get(f"/api/v1/portfolios/{pid}/performance").json()
    assert (perf["status"], perf["reason"]) == ("unavailable", "negative_cash")


def test_performance_against_benchmark(client: TestClient) -> None:
    """Same figures as test_daily_twr_chain_links_with_flows_at_start_of_day."""
    pid = create(client, benchmark_symbol=SYNTHETIC_BENCHMARK)["id"]
    add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="1000")
    add(client, pid, txn_type="buy", trade_date="2024-01-02", symbol=A, quantity="10",
        price="100")  # fmt: skip
    add(client, pid, txn_type="deposit", trade_date="2024-01-04", amount="1100")
    import_prices(client, A, [("2024-01-02", "100"), ("2024-01-03", "110"), ("2024-01-04", "99"),
                              ("2024-01-05", "108.9")])  # fmt: skip
    import_prices(client, SYNTHETIC_BENCHMARK, [("2024-01-01", "200"), ("2024-01-02", "202"),
                                                ("2024-01-04", "198"), ("2024-01-05", "210")],
                  adj=True)  # fmt: skip
    perf = client.get(f"/api/v1/portfolios/{pid}/performance").json()
    assert perf["status"] == "available"
    assert (perf["start"], perf["end"]) == ("2024-01-02", "2024-01-05")
    assert perf["twr"] == "0.0945000000"
    assert perf["xirr"] is None and "30 days" in perf["xirr_note"]
    assert perf["end_value"] == "2189.000000"
    assert [p["value"] for p in perf["points"]] == [
        "1000.000000",
        "1100.000000",
        "2090.000000",
        "2189.000000",
    ]
    assert perf["benchmark"]["basis"] == "adjusted_close"
    assert perf["benchmark"]["total_return"] == "0.0500000000"
    assert perf["points"][0]["benchmark_cumulative_return"] == "0.0100000000"
    assert [s["code"] for s in perf["price_sources"]] == ["price_csv_import"]
    # An explicit end date cuts the series.
    short = client.get(f"/api/v1/portfolios/{pid}/performance?end=2024-01-03").json()
    assert short["twr"] == "0.1000000000"


def test_performance_without_prices_explains_why(client: TestClient) -> None:
    pid = create(client, benchmark_symbol=SYNTHETIC_BENCHMARK)["id"]
    empty = client.get(f"/api/v1/portfolios/{pid}/performance").json()
    assert empty["reason"] == "no_transactions"
    add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="100")
    add(client, pid, txn_type="buy", trade_date="2024-01-02", symbol=A, quantity="1", price="10")
    perf = client.get(f"/api/v1/portfolios/{pid}/performance").json()
    assert perf["reason"] == "missing_price"
    assert A in perf["detail"]


def test_benchmark_without_prices_is_explained(client: TestClient) -> None:
    pid = create(client, benchmark_symbol=SYNTHETIC_BENCHMARK)["id"]
    add(client, pid, txn_type="deposit", trade_date="2024-01-02", amount="100")
    perf = client.get(f"/api/v1/portfolios/{pid}/performance?end=2024-01-03").json()
    assert perf["status"] == "available"
    assert perf["benchmark"]["total_return"] is None
    expected = f"No prices are stored for the benchmark {SYNTHETIC_BENCHMARK}."
    assert perf["benchmark_reason"] == expected


def test_unknown_portfolio_is_404(client: TestClient) -> None:
    for path in ["", "/holdings", "/performance", "/transactions"]:
        assert client.get(f"/api/v1/portfolios/999{path}").status_code == 404


def test_portfolios_without_database_is_503(client_without_db: TestClient) -> None:
    assert client_without_db.get("/api/v1/portfolios").status_code == 503
