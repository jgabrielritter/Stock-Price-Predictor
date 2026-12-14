"""Risk analytics and reference rates over HTTP. All prices and rates are SYNTHETIC.

The benchmark's daily returns alternate +1 % and −1 %; the stock's are exactly twice the
benchmark's. With a flat rate y, the daily risk-free rate c = (1 + y/100)^(1/252) − 1 is the same
every day, so the expected values below have closed forms.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.conftest import ClientFactory
from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK, weekdays

START = date(2024, 1, 2)
RETURNS = 80
DAYS = weekdays(START, RETURNS + 1)
BENCH_RETURNS = [0.01 if i % 2 == 0 else -0.01 for i in range(RETURNS)]


def levels(base: float, returns: list[float]) -> list[str]:
    values = [base]
    for r in returns:
        values.append(values[-1] * (1 + r))
    return [f"{v:.6f}" for v in values]


def price_csv(closes: list[str], adjusted: bool = True) -> str:
    header = "date,close,adj_close" if adjusted else "date,close"
    rows = [
        f"{d.isoformat()},{c},{c}" if adjusted else f"{d.isoformat()},{c}"
        for d, c in zip(DAYS, closes, strict=True)
    ]
    return "\n".join([header, *rows]) + "\n"


def import_prices(
    client: TestClient, symbol: str, closes: list[str], adjusted: bool = True
) -> None:
    response = client.post(
        "/api/v1/prices/imports",
        json={"symbol": symbol, "currency": "USD", "csv": price_csv(closes, adjusted)},
    )
    assert response.status_code == 201, response.text


def import_rates(client: TestClient, value: str = "5.00", days: int = RETURNS + 1) -> Any:
    body = "date,value\n" + "".join(f"{d.isoformat()},{value}\n" for d in DAYS[:days])
    response = client.post(
        "/api/v1/reference-rates/imports",
        json={"series": "DTB3", "csv": body, "file_name": "synthetic-dtb3.csv"},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def market(client: TestClient) -> TestClient:
    import_prices(client, SYNTHETIC_BENCHMARK, levels(400, BENCH_RETURNS))
    import_prices(client, SYNTHETIC_STOCK, levels(100, [2 * r for r in BENCH_RETURNS]))
    return client


def risk(client: TestClient, symbol: str, **params: Any) -> dict[str, Any]:
    response = client.get(
        f"/api/v1/risk/securities/{symbol}",
        params={"benchmark": SYNTHETIC_BENCHMARK, **params},
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def value(measure: dict[str, Any]) -> float:
    assert measure["status"] == "available", measure
    return float(Decimal(measure["value"]))


# ---------------------------------------------------------------------------- securities


def test_security_measures_match_closed_forms(market: TestClient) -> None:
    import_rates(market, "5.00")
    body = risk(market, SYNTHETIC_BENCHMARK)
    assert body["statement"] == "Historical measures; not a forecast."
    assert body["window"] == {
        "requested_observations": 252,
        "observations": RETURNS,
        "start": DAYS[0].isoformat(),
        "end": DAYS[-1].isoformat(),
        "frequency": "daily",
    }
    assert body["price_basis"] == "adjusted_close"
    assert body["risk_free"]["series"] == "DTB3"
    assert body["risk_free"]["source"]["code"] == "rate_csv_import"
    assert Decimal(body["risk_free"]["mean_annual_percent"]) == Decimal("5")
    m = body["measures"]
    # Log returns ln 1.01 and ln 0.99, 40 of each: sample variance 80·((x₁ − x₂)/2)² / 79.
    x1, x2 = math.log(1.01), math.log(0.99)
    expected_vol = math.sqrt(80 * ((x1 - x2) / 2) ** 2 / 79 * 252)
    assert value(m["volatility"]) == pytest.approx(expected_vol, rel=1e-6)
    # Simple returns ±0.01: mean 0, sample std 0.01·√(80/79). Excess mean is −c.
    c = 1.05 ** (1 / 252) - 1
    std = 0.01 * math.sqrt(80 / 79)
    assert value(m["sharpe"]) == pytest.approx(-c * 252 / (std * math.sqrt(252)), rel=1e-5)
    assert value(m["beta"]) == pytest.approx(1.0, abs=1e-9)
    assert value(m["correlation"]) == pytest.approx(1.0, abs=1e-9)
    # Worst day −1 %; 21 returns, 11 up and 10 down at worst: 1.01^10·0.99^11 − 1.
    assert float(Decimal(m["downside"]["worst_day"])) == pytest.approx(-0.01, abs=1e-8)
    assert float(Decimal(m["downside"]["worst_21_day"])) == pytest.approx(
        1.01**10 * 0.99**11 - 1, abs=1e-8
    )
    assert [w["code"] for w in body["warnings"]] == [
        "user_provided_prices",
        "user_provided_rates",
    ]


def test_beta_of_a_doubled_series_is_two(market: TestClient) -> None:
    import_rates(market, "5.00")
    m = risk(market, SYNTHETIC_STOCK)["measures"]
    assert value(m["beta"]) == pytest.approx(2.0, rel=1e-6)
    assert value(m["correlation"]) == pytest.approx(1.0, abs=1e-6)


def test_without_rates_sharpe_and_beta_are_unavailable_not_zero(market: TestClient) -> None:
    body = risk(market, SYNTHETIC_STOCK)
    m = body["measures"]
    for key in ("sharpe", "beta"):
        assert m[key]["status"] == "unavailable"
        assert m[key]["value"] is None
        assert m[key]["reason"] == "no_risk_free_rate"
    assert m["volatility"]["status"] == "available"
    assert m["correlation"]["status"] == "available"
    assert body["risk_free"]["source"] is None
    assert "no_risk_free_rate" in [w["code"] for w in body["warnings"]]


def test_rates_that_stop_early_leave_sharpe_unavailable(market: TestClient) -> None:
    import_rates(market, "5.00", days=40)
    sharpe = risk(market, SYNTHETIC_STOCK)["measures"]["sharpe"]
    assert sharpe["reason"] == "no_risk_free_rate"
    assert "No risk-free rate for this window" in sharpe["detail"]


def test_window_takes_the_last_n_returns(market: TestClient) -> None:
    body = risk(market, SYNTHETIC_STOCK, window=60)
    assert body["window"]["observations"] == 60
    assert body["window"]["start"] == DAYS[20].isoformat()
    assert body["measures"]["volatility"]["observations"] == 60


def test_window_end_with_too_few_returns_is_unavailable(market: TestClient) -> None:
    body = risk(market, SYNTHETIC_STOCK, end=DAYS[50].isoformat())
    assert body["window"]["observations"] == 50
    volatility = body["measures"]["volatility"]
    assert volatility["reason"] == "insufficient_data"
    assert volatility["detail"] == "50 return observation(s) in the window; at least 60 are needed."


def test_missing_benchmark_and_unadjusted_prices_are_explained(client: TestClient) -> None:
    import_prices(client, SYNTHETIC_STOCK, levels(100, BENCH_RETURNS), adjusted=False)
    body = risk(client, SYNTHETIC_STOCK, benchmark="SYNTH-NONE")
    assert body["price_basis"] == "close"
    assert body["benchmark"]["source"] is None
    assert body["measures"]["beta"]["reason"] == "no_benchmark_prices"
    assert "unadjusted_prices" in [w["code"] for w in body["warnings"]]


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/api/v1/risk/securities/NOPE", 404),
        ("/api/v1/risk/securities/bad%20symbol", 422),
        (f"/api/v1/risk/securities/{SYNTHETIC_STOCK}?window=59", 422),
        (f"/api/v1/risk/securities/{SYNTHETIC_STOCK}?window=2521", 422),
        (f"/api/v1/risk/correlation?symbols={SYNTHETIC_STOCK}", 422),
        ("/api/v1/risk/correlation?symbols=SYNTH-A,NOPE", 404),
        ("/api/v1/risk/portfolios/999", 404),
    ],
)
def test_bad_requests(market: TestClient, path: str, status: int) -> None:
    response = market.get(path)
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")


def test_too_many_correlation_symbols(market: TestClient) -> None:
    symbols = ",".join(f"SYNTH-{i}" for i in range(11))
    assert market.get(f"/api/v1/risk/correlation?symbols={symbols}").status_code == 422


def test_correlation_matrix(market: TestClient) -> None:
    response = market.get(
        f"/api/v1/risk/correlation?symbols={SYNTHETIC_STOCK},{SYNTHETIC_BENCHMARK},"
        f"{SYNTHETIC_STOCK.lower()}&window=60"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbols"] == [SYNTHETIC_STOCK, SYNTHETIC_BENCHMARK]
    (cell,) = body["cells"]
    assert (cell["a"], cell["b"], cell["observations"]) == (
        SYNTHETIC_STOCK,
        SYNTHETIC_BENCHMARK,
        60,
    )
    assert float(Decimal(cell["value"])) == pytest.approx(1.0, abs=1e-6)
    assert body["window"]["end"] == DAYS[-1].isoformat()
    assert body["statement"] == "Historical measures; not a forecast."


def test_a_short_series_does_not_shorten_the_other_pairs(market: TestClient) -> None:
    short = "\n".join(["date,close,adj_close", *(f"{d.isoformat()},50,50" for d in DAYS[:5])])
    response = market.post(
        "/api/v1/prices/imports", json={"symbol": "SYNTH-SHORT", "currency": "USD", "csv": short}
    )
    assert response.status_code == 201, response.text

    body = market.get(
        f"/api/v1/risk/correlation?symbols={SYNTHETIC_STOCK},{SYNTHETIC_BENCHMARK},SYNTH-SHORT"
        "&window=60"
    ).json()
    cells = {(c["a"], c["b"]): c for c in body["cells"]}
    full = cells[(SYNTHETIC_STOCK, SYNTHETIC_BENCHMARK)]
    assert (full["status"], full["observations"]) == ("available", 60)
    short_pair = cells[(SYNTHETIC_STOCK, "SYNTH-SHORT")]
    assert (short_pair["status"], short_pair["reason"], short_pair["observations"]) == (
        "unavailable",
        "insufficient_data",
        4,
    )
    assert body["window"]["observations"] == 4
    assert body["window"]["end"] == DAYS[-1].isoformat()


# ---------------------------------------------------------------------------- portfolios


def fully_invested(client: TestClient, **body: Any) -> int:
    created = client.post("/api/v1/portfolios", json={"name": "Synthetic risk", **body})
    assert created.status_code == 201, created.text
    pid: int = created.json()["id"]
    for txn in (
        {"txn_type": "deposit", "trade_date": DAYS[0].isoformat(), "amount": "10000"},
        {"txn_type": "buy", "trade_date": DAYS[0].isoformat(), "symbol": SYNTHETIC_STOCK,
         "quantity": "100", "price": "100"},
    ):  # fmt: skip
        response = client.post(f"/api/v1/portfolios/{pid}/transactions", json=txn)
        assert response.status_code == 201, response.text
    return pid


def test_portfolio_risk_follows_its_only_holding(market: TestClient) -> None:
    import_rates(market, "5.00")
    pid = fully_invested(market, benchmark_symbol=SYNTHETIC_BENCHMARK)
    response = market.get(f"/api/v1/risk/portfolios/{pid}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["window"]["observations"] == RETURNS
    assert body["benchmark"]["symbol"] == SYNTHETIC_BENCHMARK
    m = body["measures"]
    assert value(m["beta"]) == pytest.approx(2.0, rel=1e-6)
    stock = risk(market, SYNTHETIC_STOCK)["measures"]
    assert value(m["volatility"]) == pytest.approx(value(stock["volatility"]), rel=1e-6)
    concentration = body["concentration"]
    assert Decimal(concentration["hhi"]) == Decimal(1)
    assert concentration["top_1_name"] == SYNTHETIC_STOCK
    assert body["holdings"][0]["symbol"] == SYNTHETIC_STOCK
    sector = body["sector_concentration"]
    assert sector["concentration"]["reason"] == "unclassified_holdings"
    assert Decimal(sector["unclassified_weight"]) == Decimal(1)
    assert body["as_of"] == DAYS[-1].isoformat()


def test_sector_comes_from_the_linked_company_profile(market: TestClient, db: Engine) -> None:
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO companies (cik, name, sic_code, sic_description) VALUES"
                " ('0000000001', 'Synthetic Co (test data)', '3571', 'Synthetic')"
            )
        )
        connection.execute(
            text("UPDATE securities SET cik = '0000000001' WHERE symbol = :s"),
            {"s": SYNTHETIC_STOCK},
        )
    pid = fully_invested(market)
    body = market.get(f"/api/v1/risk/portfolios/{pid}").json()
    assert body["holdings"][0]["division"] == "D"
    assert body["holdings"][0]["division_name"] == "Manufacturing"
    sector = body["sector_concentration"]
    assert sector["concentration"]["status"] == "available"
    assert sector["concentration"]["top_1_name"] == "D"
    assert sector["divisions"][0]["division"] == "D"


def test_portfolio_without_benchmark_prices_or_transactions(market: TestClient) -> None:
    created = market.post("/api/v1/portfolios", json={"name": "Empty"}).json()
    body = market.get(f"/api/v1/risk/portfolios/{created['id']}").json()
    assert body["measures"]["volatility"]["reason"] == "no_transactions"
    assert body["concentration"]["reason"] == "no_priced_holdings"
    assert body["benchmark"] is None
    pid = fully_invested(market)  # benchmark defaults to SPY, which has no prices here
    body = market.get(f"/api/v1/risk/portfolios/{pid}").json()
    assert body["benchmark"]["symbol"] == "SPY"
    assert body["measures"]["beta"]["reason"] == "no_benchmark_prices"


# ---------------------------------------------------------------------------- rates


def test_rate_import_and_listing(client: TestClient) -> None:
    assert client.get("/api/v1/reference-rates").json() == {
        "risk_free_series": "DTB3",
        "items": [],
    }
    result = import_rates(client, "5.25", days=3)
    assert (result["source"], result["rows_stored"]) == ("rate_csv_import", 3)
    (item,) = client.get("/api/v1/reference-rates").json()["items"]
    assert item["series_code"] == "DTB3"
    assert item["latest_value_percent"] == "5.2500"
    assert item["source"]["user_provided"] is True
    assert item["used_for_risk"] is True


def test_rejected_rate_file_lists_every_problem(client: TestClient) -> None:
    response = client.post(
        "/api/v1/reference-rates/imports",
        json={"csv": "date,value\nbad,5\n2024-01-03,x\n"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:finsight:problem:rate-file-rejected"
    assert len(body["problems"]) == 2


def test_risk_and_rates_are_local_only(
    client_factory: ClientFactory, migrated_database: str
) -> None:
    client = client_factory(database_url=migrated_database, finsight_env="production")
    for path in (
        "/api/v1/reference-rates",
        f"/api/v1/risk/securities/{SYNTHETIC_STOCK}",
        "/api/v1/risk/correlation?symbols=A,B",
        "/api/v1/risk/portfolios/1",
    ):
        response = client.get(path)
        assert response.status_code == 403, path
        assert response.json()["type"] == "urn:finsight:problem:local-only-feature"
