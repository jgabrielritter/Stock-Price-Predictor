"""Company, filing, fact, lineage and data-quality endpoints over SYNTHETIC fixture data."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.sec_helpers import DEVICES, INDUSTRIAL, SHELL, make_pipeline


@pytest.fixture
def ingested(db: Engine) -> Engine:
    pipeline = make_pipeline(db)
    pipeline.refresh_ticker_map()
    pipeline.ingest_companies([DEVICES, INDUSTRIAL, SHELL])
    return db


def get(client: TestClient, path: str, **params: Any) -> Any:
    response = client.get(f"/api/v1{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_registry(client: TestClient) -> None:
    body = get(client, "/companies")
    assert body == {"page": 1, "page_size": 50, "total": 0, "items": []}


@pytest.mark.usefixtures("ingested")
def test_list_search_sort_and_paginate(client: TestClient) -> None:
    body = get(client, "/companies")
    assert body["total"] == 3
    assert [c["name"] for c in body["items"]] == sorted(c["name"] for c in body["items"])
    devices = next(c for c in body["items"] if c["cik"] == DEVICES)
    assert devices["normalized_fact_count"] > 0
    assert devices["last_ingestion_status"] == "succeeded"

    assert [c["cik"] for c in get(client, "/companies", q="fxdv")["items"]] == [DEVICES]
    assert [c["cik"] for c in get(client, "/companies", q="industrial")["items"]] == [INDUSTRIAL]
    assert [c["cik"] for c in get(client, "/companies", q="9990000003")["items"]] == [SHELL]
    assert get(client, "/companies", q="no-such-company")["total"] == 0

    by_cik = get(client, "/companies", sort="cik", page_size=2)
    assert [c["cik"] for c in by_cik["items"]] == [DEVICES, INDUSTRIAL]
    page2 = get(client, "/companies", sort="cik", page_size=2, page=2)
    assert [c["cik"] for c in page2["items"]] == [SHELL]


@pytest.mark.usefixtures("ingested")
def test_search_matches_former_names(client: TestClient) -> None:
    profile = get(client, f"/companies/{DEVICES}")
    former = [i["value"] for i in profile["identifiers"] if i["source"].endswith("former_names")]
    assert former
    assert DEVICES in [c["cik"] for c in get(client, "/companies", q=former[0][:12])["items"]]


@pytest.mark.usefixtures("ingested")
def test_profile_accepts_unpadded_cik_and_reports_availability(client: TestClient) -> None:
    profile = get(client, "/companies/9990000001")
    assert profile["cik"] == DEVICES
    assert profile["fiscal_year_end"] == "0928"
    assert profile["latest_filings"]
    assert profile["sec_company_url"].startswith("https://www.sec.gov/")
    statements = {s["statement"]: s for s in profile["statements"]}
    assert "revenue" in statements["income_statement"]["metrics_available"]
    tickers = {i["value"] for i in profile["identifiers"] if i["identifier_type"] == "ticker"}
    assert "FXDV" in tickers


def test_unknown_and_invalid_cik(client: TestClient) -> None:
    missing = client.get("/api/v1/companies/0000000042")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    assert client.get("/api/v1/companies/not-a-cik").status_code == 422
    assert client.get("/api/v1/companies/12345678901").status_code == 422
    assert client.get("/api/v1/companies/0").status_code == 404


@pytest.mark.usefixtures("ingested")
def test_filings_with_filters(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/filings")
    dates = [f["filing_date"] for f in body["items"]]
    assert dates == sorted(dates, reverse=True)
    assert all(f["archive_url"].startswith("https://www.sec.gov/Archives/") for f in body["items"])
    amendments = get(client, f"/companies/{DEVICES}/filings", form="10-K/A")["items"]
    assert [f["is_amendment"] for f in amendments] == [True]
    assert amendments[0]["raw_fact_count"] > 0
    assert get(client, f"/companies/{DEVICES}/filings", filed_from="2099-01-01")["total"] == 0
    assert client.get(f"/api/v1/companies/{DEVICES}/filings?form=<script>").status_code == 422


@pytest.mark.usefixtures("ingested")
def test_facts_filters_and_values(client: TestClient) -> None:
    body = get(client, f"/companies/{DEVICES}/facts", metric="revenue", fiscal_year=2024)
    assert body["normalization_version"]
    by_period = {(f["frequency"], f["fiscal_period"]): f for f in body["items"]}
    fy = by_period[("annual", "FY")]
    assert fy["value"] == 421500000
    assert fy["is_restated"] is True
    assert fy["source"]["form"] == "10-K/A"
    assert by_period[("quarterly", "Q4")]["derivation"] == "q4_from_annual_minus_ytd"

    quarterly = get(client, f"/companies/{DEVICES}/facts", frequency="quarterly")["items"]
    assert quarterly and all(f["frequency"] == "quarterly" for f in quarterly)
    balance = get(client, f"/companies/{DEVICES}/facts", statement="balance_sheet")["items"]
    assert balance and all(f["period_start"] is None for f in balance)
    eps = get(client, f"/companies/{DEVICES}/facts", metric="eps_diluted")["items"]
    assert eps and all(isinstance(f["value"], float) for f in eps)

    page = get(client, f"/companies/{DEVICES}/facts", page_size=5)
    assert len(page["items"]) == 5
    assert page["total"] > 5
    assert client.get(f"/api/v1/companies/{DEVICES}/facts?page_size=500").status_code == 422
    assert client.get(f"/api/v1/companies/{DEVICES}/facts?metric=DROP").status_code == 422


@pytest.mark.usefixtures("ingested")
def test_invalid_observation_has_null_value(client: TestClient) -> None:
    items = get(client, f"/companies/{INDUSTRIAL}/facts", metric="revenue", fiscal_year=2020)[
        "items"
    ]
    invalid = [f for f in items if f["validation_status"] == "invalid"]
    assert invalid and all(f["value"] is None for f in invalid)


@pytest.mark.usefixtures("ingested")
def test_fact_lineage_reaches_original_sec_facts(client: TestClient) -> None:
    facts = get(client, f"/companies/{DEVICES}/facts", metric="revenue", fiscal_year=2024)["items"]
    fy = next(f for f in facts if f["frequency"] == "annual")
    lineage = get(client, f"/companies/{DEVICES}/facts/{fy['id']}/source")
    roles = {entry["role"] for entry in lineage["lineage"]}
    assert roles == {"selected", "alternative"}
    selected = next(e for e in lineage["lineage"] if e["role"] == "selected")
    assert selected["raw_fact"]["value"] == 421500000
    assert selected["raw_fact"]["source_document"]["document_type"] == "companyfacts"
    assert selected["filing"]["form"] == "10-K/A"
    assert lineage["first_reported_value"] == 420000000
    assert "latest_filed" in lineage["selection_policy"]
    assert "Securities and Exchange Commission" in lineage["attribution"]

    q4 = next(f for f in facts if f["frequency"] == "quarterly" and f["fiscal_period"] == "Q4")
    derived = get(client, f"/companies/{DEVICES}/facts/{q4['id']}/source")
    assert {e["role"] for e in derived["lineage"]} == {"minuend", "subtrahend"}
    assert derived["derivation_details"]["formula"]


@pytest.mark.usefixtures("ingested")
def test_lineage_of_another_companys_fact_is_404(client: TestClient) -> None:
    fact_id = get(client, f"/companies/{DEVICES}/facts", page_size=1)["items"][0]["id"]
    assert client.get(f"/api/v1/companies/{INDUSTRIAL}/facts/{fact_id}/source").status_code == 404
    assert client.get(f"/api/v1/companies/{DEVICES}/facts/999999999/source").status_code == 404


@pytest.mark.usefixtures("ingested")
def test_data_quality_report(client: TestClient) -> None:
    report = get(client, f"/companies/{DEVICES}/data-quality")
    assert (
        report["raw_fact_count"]
        == report["mapped_raw_fact_count"] + report["unmapped_raw_fact_count"]
    )
    assert 0 < report["completeness"] <= 1
    unmapped = {(c["concept"], c["status"]) for c in report["unmapped_concepts"]}
    assert ("AccountsPayableCurrent", "unmapped") in unmapped
    assert ("LongTermDebt", "excluded") in unmapped
    statuses = {m["status"] for m in report["metrics"]}
    assert statuses <= {"available", "unavailable"}
    assert set(report["missing_metrics"]) == {
        m["metric"] for m in report["metrics"] if m["status"] == "unavailable"
    }


@pytest.mark.usefixtures("ingested")
def test_data_quality_for_company_without_facts(client: TestClient) -> None:
    report = get(client, f"/companies/{SHELL}/data-quality")
    assert report["freshness"]["facts_retrieved_at"] is None
    assert report["freshness"]["is_stale"] is False
    assert report["raw_fact_count"] == 0
    assert report["completeness"] is None
    assert report["notes"]


@pytest.mark.usefixtures("ingested")
def test_data_quality_lists_validation_issues(client: TestClient) -> None:
    report = get(client, f"/companies/{INDUSTRIAL}/data-quality")
    types = {v["validation_type"] for v in report["validation_results"]}
    assert "mixed_currency" in types
    assert report["observation_status"].get("invalid", 0) >= 1


def test_mapping_registry_endpoint(client_without_db: TestClient) -> None:
    body = get(client_without_db, "/reference/sec-mappings")
    assert body["mapping_version"]
    codes = {m["code"] for m in body["metrics"]}
    assert {"revenue", "net_income", "total_assets", "free_cash_flow"} <= codes
    assert all(m["accounting_meaning"] for m in body["mappings"])


@pytest.mark.usefixtures("ingested")
def test_pipeline_runs_expose_phase_2_counters(client: TestClient) -> None:
    runs = get(client, "/pipeline/runs")["items"]
    ingest = next(r for r in runs if r["run_type"] == "company_ingest")
    assert ingest["status"] == "partial"
    assert ingest["companies_processed"] == 3
    assert ingest["api_requests"] == 6
    assert ingest["raw_facts_inserted"] > 0
    assert ingest["duration_seconds"] is not None
    assert any(r["run_type"] == "ticker_map_refresh" for r in runs)


@pytest.mark.usefixtures("ingested")
def test_data_source_status_after_ingestion(client: TestClient) -> None:
    sources = {s["code"]: s for s in get(client, "/data-sources")["items"]}
    assert sources["sec_edgar"]["enabled"] is True
    sec = sources["sec_edgar"]["status"]
    assert sec["data_available"] is True
    assert sec["retrieval_health"] == "degraded"
    assert sec["record_counts"]["companies"] == 3
    assert sec["last_successful_retrieval_at"] is not None
    assert sec["recent_errors"]
    # The shell company has no XBRL facts at all: that is reported separately, not as stale.
    assert sec["freshness"]["stale_companies"] == 0
    assert sec["freshness"]["companies_without_facts"] == 1


def test_company_endpoints_without_database(client_without_db: TestClient) -> None:
    response = client_without_db.get("/api/v1/companies")
    assert response.status_code == 503


def test_old_facts_are_reported_stale(ingested: Engine, client: TestClient) -> None:
    with ingested.begin() as connection:
        connection.execute(
            text(
                "UPDATE companies SET facts_retrieved_at = now() - interval '30 days' "
                "WHERE cik = :cik"
            ),
            {"cik": DEVICES},
        )
    assert get(client, f"/companies/{DEVICES}")["freshness"]["is_stale"] is True
    sources = {s["code"]: s for s in get(client, "/data-sources")["items"]}
    assert sources["sec_edgar"]["status"]["freshness"]["stale_companies"] == 1
