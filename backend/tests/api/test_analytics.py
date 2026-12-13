"""Statement, metric and comparison endpoints over SYNTHETIC fixture data.

The companies are ingested through the real pipeline from the synthetic SEC fixtures, so these
tests check the whole path: fixture → raw facts → normalized facts → API values. Expected
values are the hand-computed ones in tests/unit/test_company_metrics.py.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.services.analytics import fiscal_year_ends_differ
from tests.sec_helpers import DEVICES, INDUSTRIAL, SHELL, make_pipeline

pytestmark = pytest.mark.usefixtures("ingested")


@pytest.fixture
def ingested(db: Engine) -> Engine:
    pipeline = make_pipeline(db)
    pipeline.refresh_ticker_map()
    pipeline.ingest_companies([DEVICES, INDUSTRIAL, SHELL])
    return db


def get(client: TestClient, path: str, expected: int = 200, **params: Any) -> Any:
    response = client.get(f"/api/v1{path}", params=params)
    assert response.status_code == expected, response.text
    return response.json()


def row(table: dict[str, Any], metric: str) -> list[dict[str, Any]]:
    return next(r["cells"] for r in table["rows"] if r["line_item"]["metric"] == metric)


def series(body: dict[str, Any], metric: str) -> list[dict[str, Any]]:
    return next(m["results"] for m in body["metrics"] if m["metric_id"] == metric)


def six(value: str) -> Decimal:
    return Decimal(value).quantize(Decimal("0.000001"))


# --------------------------------------------------------------------------- statements


def test_annual_income_statement(client: TestClient) -> None:
    table = get(client, f"/companies/{DEVICES}/statements/income_statement")
    assert table["view"] == "annual"
    assert table["currency"] == "USD"
    assert [p["label"] for p in table["periods"]] == ["FY2023", "FY2024"]
    revenue = row(table, "revenue")
    assert [c["value"] for c in revenue] == [400_000_000, 421_500_000]
    assert revenue[1]["is_restated"] is True  # 10-K/A restated FY2024 revenue
    gross = row(table, "gross_profit")
    assert gross[0]["value"] == 160_000_000  # derived: 400 - 240
    assert gross[0]["derivation"] != "reported"
    assert gross[1]["derivation"] == "reported"
    operating = row(table, "operating_income")
    assert [c["status"] for c in operating] == ["unavailable", "unavailable"]
    assert operating[0]["value"] is None
    # Every line item of the statement is present, even without data.
    assert len(table["rows"]) == len({r["line_item"]["metric"] for r in table["rows"]})


def test_statement_cells_link_to_fact_sources(client: TestClient) -> None:
    table = get(client, f"/companies/{DEVICES}/statements/income_statement")
    fact_id = row(table, "revenue")[1]["fact_ids"][0]
    lineage = get(client, f"/companies/{DEVICES}/facts/{fact_id}/source")
    assert lineage["fact"]["value"] == 421_500_000


def test_balance_sheet_includes_phase_3_inputs(client: TestClient) -> None:
    table = get(client, f"/companies/{DEVICES}/statements/balance_sheet")
    assert [c["value"] for c in row(table, "total_assets")] == [900_000_000, 950_000_000]
    assert [c["value"] for c in row(table, "inventory")] == [35_000_000, 45_000_000]
    assert row(table, "current_assets")[0]["status"] == "unavailable"
    assert [c["status"] for c in row(table, "short_term_investments")] == [
        "unavailable",
        "unavailable",
    ]


def test_quarterly_and_ttm_views(client: TestClient) -> None:
    quarterly = get(client, f"/companies/{DEVICES}/statements/income_statement", view="quarterly")
    labels = [p["label"] for p in quarterly["periods"]]
    revenue = dict(zip(labels, (c["value"] for c in row(quarterly, "revenue")), strict=True))
    assert revenue["Q1 FY2024"] == 110_000_000
    assert revenue["Q2 FY2024"] == 95_000_000
    assert revenue["Q3 FY2024"] == 100_000_000
    assert revenue["Q4 FY2024"] == 116_500_000  # FY 421.5 (restated) - 9M YTD 305

    ttm = get(client, f"/companies/{DEVICES}/statements/income_statement", view="ttm")
    assert [p["label"] for p in ttm["periods"]] == ["Q4 FY2024"]
    cell = row(ttm, "revenue")[0]
    assert cell["value"] == 421_500_000
    assert cell["derivation"] == "ttm_sum_of_four_quarters"
    assert len(cell["fact_ids"]) == 4
    assert row(ttm, "eps_diluted")[0]["status"] == "not_additive"
    assert any("Trailing twelve months" in note for note in ttm["notes"])


def test_statement_year_filter_and_errors(client: TestClient) -> None:
    table = get(client, f"/companies/{DEVICES}/statements/income_statement", from_fy=2024)
    assert [p["label"] for p in table["periods"]] == ["FY2024"]
    get(client, f"/companies/{DEVICES}/statements/income", 422)
    get(client, f"/companies/{DEVICES}/statements/income_statement", 422, view="monthly")
    get(client, "/companies/9990000099/statements/income_statement", 404)
    get(client, f"/companies/{DEVICES}/statements/balance_sheet", 422, from_fy=2025, to_fy=2024)


def test_company_without_facts_has_empty_statements(client: TestClient) -> None:
    table = get(client, f"/companies/{SHELL}/statements/cash_flow_statement")
    assert table["periods"] == []
    assert all(r["cells"] == [] for r in table["rows"])
    assert table["currency"] is None


# --------------------------------------------------------------------------- metrics

HAND_COMPUTED_FY2024 = {
    "gross_margin": "0.403321",
    "net_profit_margin": "0.071174",
    "return_on_assets": "0.032432",
    "return_on_equity": "0.088235",
    "current_ratio": "1.500000",
    "quick_ratio": "0.700000",
    "debt_to_equity": "0.357143",
    "debt_ratio": "0.631579",
    "asset_turnover": "0.455676",
    "inventory_turnover": "6.250000",
    "revenue_growth": "0.053750",
    "operating_cash_flow_margin": "0.308422",
    "free_cash_flow_margin": "0.256228",
    "free_cash_flow": "108000000.000000",
}


def test_metrics_match_hand_computed_values_end_to_end(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/metrics")
    assert body["methodology_version"] == "0.2"
    assert [p["label"] for p in body["periods"]] == ["FY2023", "FY2024"]
    for metric, expected in HAND_COMPUTED_FY2024.items():
        fy2024 = series(body, metric)[1]
        assert fy2024["status"] == "ok", (metric, fy2024)
        assert six(fy2024["value_exact"]) == Decimal(expected), metric
        assert abs(Decimal(str(fy2024["value"])) - Decimal(fy2024["value_exact"])) < Decimal(
            "1e-12"
        ) * max(Decimal(1), abs(Decimal(fy2024["value_exact"])))


def test_metric_statuses_and_inputs(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/metrics", from_fy=2024)
    operating = series(body, "operating_margin")[0]
    assert (operating["status"], operating["reason"]) == (
        "unavailable",
        "missing_input:operating_income",
    )
    assert series(body, "net_income_growth")[0]["reason"] == "non_positive_prior_period"
    quick_inputs = {i["line_item"]: i for i in series(body, "quick_ratio")[0]["inputs"]}
    assert quick_inputs["short_term_investments"]["status"] == "not_reported"
    roe_inputs = series(body, "return_on_equity")[0]["inputs"]
    assert {(i["line_item"], i["role"], i["value"]) for i in roe_inputs} == {
        ("net_income", "period", 30_000_000),
        ("stockholders_equity", "period_end", 350_000_000),
        ("stockholders_equity", "opening_balance", 330_000_000),
    }
    for item in roe_inputs:
        fact_id = item["fact_ids"][0]
        assert (
            get(client, f"/companies/{DEVICES}/facts/{fact_id}/source")["fact"]["value"]
            == (item["value"])
        )


def test_industrial_edge_cases(client: TestClient) -> None:
    body = get(client, f"/companies/{INDUSTRIAL}/metrics", from_fy=2020, to_fy=2020)
    result = {m["metric_id"]: m["results"][0] for m in body["metrics"]}
    # FY2020 revenue had two values in one filing: invalid, never guessed.
    assert result["net_profit_margin"]["reason"] == "invalid_input:revenue"
    assert result["debt_ratio"]["value"] == 1.25  # 500,000 / 400,000
    assert result["current_ratio"]["status"] == "not_applicable"
    assert result["debt_to_equity"]["reason"] == "missing_input:total_debt"
    assert result["return_on_equity"]["reason"] == "missing_input:stockholders_equity"
    assert six(result["net_income_growth"]["value_exact"]) == Decimal("-2.666667")


def test_metric_selection_and_validation(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/metrics", metrics="gross_margin,current_ratio")
    assert [m["metric_id"] for m in body["metrics"]] == ["gross_margin", "current_ratio"]
    problem = get(client, f"/companies/{DEVICES}/metrics", 422, metrics="gross_margin,bogus")
    assert "bogus" in problem["detail"]
    get(client, f"/companies/{DEVICES}/metrics", 422, metrics="DROP TABLE")
    get(client, f"/companies/{DEVICES}/metrics", 422, view="weekly")


def test_ttm_metrics(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/metrics", view="ttm", metrics="net_profit_margin")
    (result,) = series(body, "net_profit_margin")
    # TTM net income needs four discrete quarters; only Q1 FY2024 is reported.
    assert result["status"] == "unavailable"
    assert result["reason"].startswith("missing_input:net_income")


# --------------------------------------------------------------------------- comparisons


def test_comparison_without_a_common_period_warns(client: TestClient) -> None:
    body = get(client, "/comparisons", ciks=f"{DEVICES},{INDUSTRIAL}")
    assert (body["fiscal_year"], body["fiscal_period"]) == (2024, "FY")
    codes = {w["code"] for w in body["alignment_warnings"]}
    assert {"no_common_period", "period_missing", "fiscal_year_ends_differ"} <= codes
    missing = next(w for w in body["alignment_warnings"] if w["code"] == "period_missing")
    assert missing["ciks"] == [INDUSTRIAL]
    assert [c["cik"] for c in body["companies"]] == [DEVICES, INDUSTRIAL]
    assert body["companies"][1]["period"] is None
    gross = next(m for m in body["metrics"] if m["metric_id"] == "gross_margin")
    assert [r["cik"] for r in gross["results"]] == [DEVICES, INDUSTRIAL]
    assert six(gross["results"][0]["result"]["value_exact"]) == Decimal("0.403321")
    # Industrial never reports gross profit or cost of revenue: not applicable, per company.
    assert (gross["results"][1]["result"]["status"], gross["results"][1]["result"]["reason"]) == (
        "not_applicable",
        "cost_of_revenue_not_reported",
    )
    revenue_growth = next(m for m in body["metrics"] if m["metric_id"] == "revenue_growth")
    assert revenue_growth["results"][1]["result"]["status"] == "unavailable"


def test_comparison_for_a_chosen_year(client: TestClient) -> None:
    body = get(
        client,
        "/comparisons",
        ciks=f"{INDUSTRIAL},{DEVICES}",
        fiscal_year=2020,
        metrics="debt_ratio",
    )
    (metric,) = body["metrics"]
    assert [r["cik"] for r in metric["results"]] == [INDUSTRIAL, DEVICES]
    assert metric["results"][0]["result"]["value"] == 1.25
    assert body["companies"][0]["period"]["period_end"] == "2021-01-02"


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"ciks": DEVICES}, 422),
        ({"ciks": ",".join(f"99900000{i:02d}" for i in range(1, 8))}, 422),
        ({"ciks": f"{DEVICES},{DEVICES}"}, 422),
        ({"ciks": f"{DEVICES},abc"}, 422),
        ({"ciks": f"{DEVICES},9990000099"}, 404),
        ({"ciks": f"{DEVICES},{INDUSTRIAL}", "metrics": "nope"}, 422),
        ({"ciks": f"{DEVICES},{INDUSTRIAL}", "view": "quarterly", "fiscal_year": 2024}, 422),
        ({"ciks": f"{DEVICES},{INDUSTRIAL}", "fiscal_period": "Q1"}, 422),
    ],
)
def test_comparison_validation(client: TestClient, params: dict[str, Any], status: int) -> None:
    get(client, "/comparisons", status, **params)


@pytest.mark.parametrize(
    ("first", "second", "differ"),
    [
        ("0928", "1231", True),
        ("1231", "0105", False),  # wraps around the year end
        ("1231", "1231", False),
        ("0630", "0731", False),  # exactly 31 days
        ("0630", "0801", True),
        ("0229", "0301", False),
        (None, "1231", None),
    ],
)
def test_fiscal_year_end_alignment(first: str | None, second: str, differ: bool | None) -> None:
    assert fiscal_year_ends_differ(first, second) is differ
