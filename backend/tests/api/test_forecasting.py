"""Forecasting over HTTP. Every company and price here is SYNTHETIC.

The company is "Fixture Seasonal Retail Co. (SYNTHETIC)" (CIK 9990000004): 28 quarters of
revenue and net income, 10-Qs filed 5 May, 5 August and 5 November, 10-Ks filed 25 February of the
next year. Its FY2022 10-K restates FY2021 revenue by +6,000,000, so the derived FY2021 Q4
changes after first being filed.
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.forecasting.evaluation import MIN_FORECASTS
from app.ingestion.sec.repository import load_fact_inputs
from app.services import forecasting as service
from tests.conftest import ClientFactory
from tests.price_helpers import SYNTHETIC_STOCK, weekdays
from tests.sec_helpers import DEVICES, RETAIL, make_pipeline

RUNS = "/api/v1/forecasts/runs"
REGIME = "SYNTH-REGIME"
START = date(2023, 1, 2)
N_RETURNS = 400
RESTATEMENT = 6_000_000


def regime_returns() -> list[float]:
    """Sixty-day up and down regimes plus noise: momentum is genuinely predictive here."""
    return [
        0.004 * (1 if math.sin(2 * math.pi * t / 120) >= 0 else -1)
        + random.Random(t).gauss(0, 0.004)
        for t in range(N_RETURNS)
    ]


def walk_returns() -> list[float]:
    """A random walk: nothing to predict."""
    return [random.Random(1000 + t).gauss(0.0003, 0.01) for t in range(N_RETURNS)]


def import_returns(client: TestClient, symbol: str, returns: list[float]) -> list[date]:
    days = weekdays(START, len(returns) + 1)
    closes = [100.0]
    for r in returns:
        closes.append(closes[-1] * math.exp(r))
    rows = "".join(f"{d.isoformat()},{c:.6f},{c:.6f}\n" for d, c in zip(days, closes, strict=True))
    response = client.post(
        "/api/v1/prices/imports",
        json={"symbol": symbol, "currency": "USD", "csv": "date,close,adj_close\n" + rows},
    )
    assert response.status_code == 201, response.text
    return days


def create(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post(RUNS, json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def problem(client: TestClient, status: int, **body: Any) -> str:
    response = client.post(RUNS, json=body)
    assert response.status_code == status, response.text
    detail: str = response.json()["detail"]
    return detail


def series(run: dict[str, Any], name: str, scenario: str = "base") -> dict[str, Any]:
    found: dict[str, Any] = next(
        s for s in run["series"] if s["series"] == name and s["scenario"] == scenario
    )
    return found


@pytest.fixture
def retail(db: Engine, client: TestClient) -> TestClient:
    make_pipeline(db).ingest_companies([RETAIL, DEVICES])
    return client


# ---------------------------------------------------------------------------- catalog


def test_the_catalog_lists_models_baselines_and_horizons(client: TestClient) -> None:
    body = client.get("/api/v1/forecasts/models").json()
    targets = {t["target"]: t for t in body["targets"]}
    assert list(targets) == ["revenue", "net_income", "log_return"]
    revenue = targets["revenue"]
    assert [m["name"] for m in revenue["models"]] == ["holt_winters", "ridge_seasonal_lags"]
    assert [b["name"] for b in revenue["baselines"]] == ["seasonal_naive", "seasonal_naive_drift"]
    assert revenue["horizons"] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert revenue["scenarios"] is True
    returns = targets["log_return"]
    assert returns["horizons"] == [5, 21, 63]
    assert [b["name"] for b in returns["baselines"]] == ["zero_return", "historical_mean"]
    assert returns["scenarios"] is False
    assert "Estimate" in body["statement"]


# ---------------------------------------------------------------------------- fundamentals


def test_a_revenue_run_stores_model_baselines_scenarios_and_evaluation(
    retail: TestClient,
) -> None:
    run = create(
        retail, target="revenue", cik=RETAIL, model="holt_winters", horizon=4, as_of="2025-03-01"
    )
    assert run["subject"] == {
        "kind": "company",
        "cik": RETAIL,
        "symbol": None,
        "name": "Fixture Seasonal Retail Co. (SYNTHETIC)",
    }
    assert (run["observations"], run["train_start"], run["train_end"]) == (
        28,
        "2018-03-31",
        "2024-12-31",
    )
    assert run["unit"] == "USD" and run["horizon_unit"] == "quarters"
    assert run["inputs"]["vintages"] == 28  # 7 years x (3 10-Qs + 1 10-K)
    assert run["inputs"]["restated_periods"] == ["FY2021 Q4"]
    assert [p["label"] for p in run["inputs"]["history"][-2:]] == ["FY2024 Q3", "FY2024 Q4"]

    model = series(run, "holt_winters")
    assert model["role"] == "model"
    assert [(p["target_label"], p["target_period_end"]) for p in model["points"]] == [
        ("FY2025 Q1", "2025-03-31"),
        ("FY2025 Q2", "2025-06-30"),
        ("FY2025 Q3", "2025-09-30"),
        ("FY2025 Q4", "2025-12-31"),
    ]
    # 16 origins, at least 8 errors at every step: every step has an interval.
    assert all(p["lower"] is not None and p["upper"] is not None for p in model["points"])
    # The seasonal naive forecast is the same quarter one year earlier.
    history = [p["value"] for p in run["inputs"]["history"]]
    naive = series(run, "seasonal_naive")
    assert [p["point"] for p in naive["points"]] == history[-4:]

    bull = series(run, "holt_winters", "bull")
    bear = series(run, "holt_winters", "bear")
    for b, m, s in zip(bull["points"], model["points"], bear["points"], strict=True):
        assert s["point"] < m["point"] < b["point"]
        assert b["lower"] is None  # scenarios are assumptions, not intervals
    assert run["assumptions"] == {
        "bull_growth_pp": 5.0,
        "bear_growth_pp": -5.0,
        "interval_level": 0.8,
    }
    flat = next(row for row in run["sensitivity"] if row["growth_pp"] == 0)
    assert flat["total"] == pytest.approx(sum(p["point"] for p in model["points"]), abs=0.05)
    assert flat["final_value"] == model["points"][-1]["point"]

    evaluations = {e["series"]: e for e in run["evaluations"]}
    assert set(evaluations) == {"holt_winters", "seasonal_naive", "seasonal_naive_drift"}
    counts = {(e["forecasts"], e["origins"]) for e in evaluations.values()}
    assert len(counts) == 1  # every series is evaluated at the same origins and steps
    assert evaluations["holt_winters"]["forecasts"] >= MIN_FORECASTS
    verdict = run["verdict_detail"]
    maes = {name: e["mae"] for name, e in evaluations.items()}
    beaten = [
        b for b in ("seasonal_naive", "seasonal_naive_drift") if maes["holt_winters"] < maes[b]
    ]
    if len(beaten) == 2:
        assert verdict["status"] == "beats_baselines"
    else:
        assert verdict["status"] == "does_not_beat_baseline"
        assert verdict["not_beaten"] == [
            b for b in ("seasonal_naive", "seasonal_naive_drift") if b not in beaten
        ]
    assert run["verdict"] == verdict["status"]
    assert any("not a reported figure" in note for note in run["limitations"])
    assert any("FY2021 Q4" in note for note in run["limitations"])
    assert run["realized"] == []  # nothing after FY2024 Q4 is filed
    assert len(run["backtest"]) == 3 * evaluations["holt_winters"]["forecasts"]


def test_the_as_of_date_is_a_point_in_time_cutoff(retail: TestClient) -> None:
    run = create(
        retail, target="revenue", cik=RETAIL, model="holt_winters", horizon=2, as_of="2024-06-01"
    )
    # The FY2024 Q1 10-Q was filed 2024-05-05; Q2 was not filed until 2024-08-05.
    assert run["train_end"] == "2024-03-31"
    assert run["observations"] == 25
    assert [p["target_label"] for p in series(run, "holt_winters")["points"]] == [
        "FY2024 Q2",
        "FY2024 Q3",
    ]
    before_restatement = create(
        retail, target="revenue", cik=RETAIL, model="holt_winters", horizon=1, as_of="2023-01-01"
    )
    assert before_restatement["train_end"] == "2022-09-30"
    assert before_restatement["inputs"]["restated_periods"] == []
    # The filing that restated FY2021 had not been filed: FY2021 Q4 is the original value.
    original = {p["label"]: p["value"] for p in before_restatement["inputs"]["history"]}
    restated = {p["label"]: p["value"] for p in run["inputs"]["history"]}
    assert restated["FY2021 Q4"] - original["FY2021 Q4"] == RESTATEMENT
    assert restated["FY2021 Q3"] == original["FY2021 Q3"]


def test_backtest_origins_see_each_quarter_as_first_filed(db: Engine, retail: TestClient) -> None:
    with Session(db) as session:
        facts = load_fact_inputs(session, RETAIL)
    pit = service.point_in_time(facts, "1231", "revenue", date(2025, 3, 1))
    labels = [q.label for q in pit.final]
    at = labels.index("FY2021 Q4")
    origin = next(o for o in pit.origins if o.index == at)
    # The origin's last value is FY2021 Q4 as derived from the FY2021 10-K, before the
    # restatement; the actual used later is the restated value.
    assert pit.final[at].value - origin.history[-1] == RESTATEMENT
    assert len(origin.history) == at + 1
    # Every origin's history ends at its own quarter and never contains a later quarter.
    for o in pit.origins:
        assert len(o.history) == o.index + 1
    later = next(o for o in pit.origins if o.index == at + 4)  # FY2022 Q4, after the restatement
    assert later.history[at] == pit.final[at].value


def test_realized_errors_compare_stored_points_with_current_data(retail: TestClient) -> None:
    run = create(
        retail,
        target="revenue",
        cik=RETAIL,
        model="ridge_seasonal_lags",
        horizon=4,
        as_of="2024-03-01",
    )
    history = {p["label"]: p["value"] for p in run["inputs"]["history"]}
    assert run["train_end"] == "2023-12-31"
    realized = [r for r in run["realized"] if r["series"] == "ridge_seasonal_lags"]
    assert [r["target_label"] for r in realized] == [
        "FY2024 Q1",
        "FY2024 Q2",
        "FY2024 Q3",
        "FY2024 Q4",
    ]
    assert "FY2024 Q1" not in history
    current = create(
        retail, target="revenue", cik=RETAIL, model="holt_winters", horizon=1, as_of="2025-03-01"
    )
    actuals = {p["label"]: p["value"] for p in current["inputs"]["history"]}
    for r in realized:
        assert r["actual"] == actuals[r["target_label"]]
        assert r["error"] == pytest.approx(r["point"] - r["actual"], abs=0.01)
    assert len(run["realized"]) == 12  # the model and both baselines, four steps each

    accuracy = retail.get("/api/v1/forecasts/accuracy", params={"target": "revenue"}).json()
    rows = {row["series"]: row for row in accuracy["items"]}
    assert rows["ridge_seasonal_lags"]["realized"] == 4
    assert rows["ridge_seasonal_lags"]["mae"] == pytest.approx(
        sum(abs(r["error"]) for r in realized) / 4, abs=0.01
    )
    assert rows["seasonal_naive"]["runs"] == 2
    assert rows["seasonal_naive"]["realized"] == 4  # the 2025 run has nothing realized yet
    assert rows["holt_winters"]["realized"] == 0 and rows["holt_winters"]["mae"] is None


def test_net_income_runs_and_custom_scenarios(retail: TestClient) -> None:
    run = create(
        retail,
        target="net_income",
        cik=RETAIL,
        model="ridge_seasonal_lags",
        horizon=8,
        as_of="2025-03-01",
        bull_growth_pp=12.5,
        bear_growth_pp=-20,
    )
    assert len(series(run, "ridge_seasonal_lags")["points"]) == 8
    assert run["assumptions"]["bull_growth_pp"] == 12.5
    assert run["params"]["lags"] == 4
    bull = series(run, "ridge_seasonal_lags", "bull")["points"]
    base = series(run, "ridge_seasonal_lags")["points"]
    # Two years at +12.5 points: the last value grows by |value| x (1.125^2 - 1).
    expected = base[-1]["point"] + abs(base[-1]["point"]) * (1.125**2 - 1)
    assert bull[-1]["point"] == pytest.approx(expected, abs=0.02)


@pytest.mark.parametrize(
    ("body", "status", "fragment"),
    [
        ({"model": "arima"}, 422, "Unknown model"),
        ({"model": "seasonal_naive"}, 422, "Unknown model"),  # a baseline is not a model
        ({"horizon": 9}, 422, "at most 8 quarters"),
        ({"as_of": "2018-01-01"}, 422, "No filings"),
        ({"as_of": "2020-12-01"}, 422, "needs at least 12 consecutive quarters"),
        ({"cik": "9990000099"}, 404, "No company"),
    ],
)
def test_fundamental_runs_that_cannot_be_computed_are_refused(
    retail: TestClient, body: dict[str, Any], status: int, fragment: str
) -> None:
    request = {"target": "revenue", "cik": RETAIL, "model": "holt_winters", "horizon": 4}
    assert fragment in problem(retail, status, **{**request, **body})
    assert retail.get(RUNS).json()["items"] == []  # nothing is stored


def test_requests_are_validated(client: TestClient) -> None:
    for body in (
        {"target": "revenue", "symbol": "X", "model": "holt_winters", "horizon": 4},
        {"target": "revenue", "cik": RETAIL, "symbol": "X", "model": "holt_winters", "horizon": 4},
        {"target": "log_return", "cik": RETAIL, "model": "ridge_momentum", "horizon": 21},
        {"target": "revenue", "cik": RETAIL, "model": "holt_winters", "horizon": 0},
        {
            "target": "revenue",
            "cik": RETAIL,
            "model": "holt_winters",
            "horizon": 4,
            "bull_growth_pp": 60,
        },
        {
            "target": "revenue",
            "cik": RETAIL,
            "model": "holt_winters",
            "horizon": 4,
            "bull_growth_pp": -5,
            "bear_growth_pp": 5,
        },
        {"target": "dividends", "cik": RETAIL, "model": "holt_winters", "horizon": 4},
    ):
        assert client.post(RUNS, json=body).status_code == 422, body
    future = (date.today() + timedelta(days=1)).isoformat()
    detail = problem(
        client, 422, target="revenue", cik=RETAIL, model="holt_winters", horizon=4, as_of=future
    )
    assert "future" in detail


# ---------------------------------------------------------------------------- returns


def test_a_return_run_uses_prices_up_to_the_as_of_date(client: TestClient) -> None:
    days = import_returns(client, REGIME, regime_returns())
    run = create(client, target="log_return", symbol=REGIME, model="ridge_momentum", horizon=5)
    assert run["subject"]["kind"] == "security" and run["subject"]["symbol"] == REGIME
    assert (run["train_start"], run["train_end"]) == (days[0].isoformat(), days[-1].isoformat())
    assert run["observations"] == N_RETURNS
    assert run["unit"] == "log_return" and run["horizon_unit"] == "trading_days"
    assert run["inputs"]["price_basis"] == "adjusted_close"
    assert run["inputs"]["price_source"]["user_provided"] is True
    assert run["inputs"]["history"][-1]["period_end"] == days[-1].isoformat()
    assert run["sensitivity"] is None
    assert {s["scenario"] for s in run["series"]} == {"base"}
    model = series(run, "ridge_momentum")["points"]
    assert len(model) == 1 and model[0]["target_label"] == f"5 trading days after {days[-1]}"
    assert model[0]["lower"] is not None
    assert series(run, "zero_return")["points"][0]["point"] == 0
    # Momentum is real in this series: the model beats both baselines out of sample.
    assert run["verdict"] == "beats_baselines"
    evaluation = {e["series"]: e for e in run["evaluations"]}
    assert evaluation["ridge_momentum"]["mape"] is None
    assert "Not meaningful" in evaluation["ridge_momentum"]["mape_note"]
    assert run["realized"] == []
    assert any("close to unpredictable" in note for note in run["limitations"])
    assert any("supplied by you" in note for note in run["limitations"])

    earlier = create(
        client,
        target="log_return",
        symbol=REGIME,
        model="ridge_momentum",
        horizon=21,
        as_of=days[300].isoformat(),
    )
    assert earlier["train_end"] == days[300].isoformat()
    assert earlier["observations"] == 300
    # Prices after the as-of date exist, so the forecast can be checked.
    assert {r["series"] for r in earlier["realized"]} == {
        "ridge_momentum",
        "zero_return",
        "historical_mean",
    }
    zero = next(r for r in earlier["realized"] if r["series"] == "zero_return")
    assert zero["error"] == pytest.approx(-zero["actual"], abs=1e-9)
    expected = sum(regime_returns()[300:321])
    assert zero["actual"] == pytest.approx(expected, abs=1e-4)  # prices are rounded to 6 places


def test_a_random_walk_does_not_beat_the_zero_return_baseline(client: TestClient) -> None:
    import_returns(client, SYNTHETIC_STOCK, walk_returns())
    run = create(
        client, target="log_return", symbol=SYNTHETIC_STOCK, model="ridge_momentum", horizon=21
    )
    assert run["verdict"] == "does_not_beat_baseline"
    assert "zero_return" in run["verdict_detail"]["not_beaten"]


def test_return_runs_that_cannot_be_computed_are_refused(client: TestClient) -> None:
    import_returns(client, REGIME, regime_returns()[:140])
    base = {"target": "log_return", "symbol": REGIME, "model": "ridge_momentum"}
    assert "trading days" in problem(client, 422, **base, horizon=10)
    assert "needs at least 143 daily returns" in problem(client, 422, **base, horizon=21)
    assert "No security" in problem(client, 404, **{**base, "symbol": "SYNTH-NONE"}, horizon=5)
    assert "Unknown model" in problem(client, 422, **{**base, "model": "holt_winters"}, horizon=5)


# ---------------------------------------------------------------------------- list and delete


def test_runs_are_listed_filtered_read_and_deleted(retail: TestClient) -> None:
    import_returns(retail, REGIME, regime_returns())
    first = create(
        retail, target="revenue", cik=RETAIL, model="holt_winters", horizon=4, as_of="2025-03-01"
    )
    second = create(retail, target="log_return", symbol=REGIME, model="ridge_momentum", horizon=5)
    items = retail.get(RUNS).json()["items"]
    assert [i["id"] for i in items] == [second["id"], first["id"]]
    assert items[1]["subject"]["name"] == "Fixture Seasonal Retail Co. (SYNTHETIC)"
    assert [i["id"] for i in retail.get(RUNS, params={"target": "revenue"}).json()["items"]] == [
        first["id"]
    ]
    assert [i["id"] for i in retail.get(RUNS, params={"cik": "9990000004"}).json()["items"]] == [
        first["id"]
    ]
    assert [i["id"] for i in retail.get(RUNS, params={"symbol": REGIME}).json()["items"]] == [
        second["id"]
    ]
    detail = retail.get(f"{RUNS}/{first['id']}").json()
    assert detail["series"] == first["series"]
    assert detail["methodology"].startswith("Walk-forward backtest")
    assert retail.delete(f"{RUNS}/{first['id']}").status_code == 204
    assert retail.get(f"{RUNS}/{first['id']}").status_code == 404
    assert retail.delete(f"{RUNS}/{first['id']}").status_code == 404
    assert [i["id"] for i in retail.get(RUNS).json()["items"]] == [second["id"]]


def test_forecasting_is_local_only(client_factory: ClientFactory, migrated_database: str) -> None:
    client = client_factory(database_url=migrated_database, finsight_env="production")
    for method, path in (
        ("get", "/api/v1/forecasts/models"),
        ("get", RUNS),
        ("post", RUNS),
        ("get", f"{RUNS}/1"),
        ("delete", f"{RUNS}/1"),
        ("get", "/api/v1/forecasts/accuracy"),
    ):
        response = client.request(method, path)
        assert response.status_code == 403, path
        assert response.json()["type"] == "urn:finsight:problem:local-only-feature"
