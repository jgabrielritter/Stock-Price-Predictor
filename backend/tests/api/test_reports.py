"""Reports over HTTP, reconciled with the API. Every company, price and portfolio is SYNTHETIC.

Each export is checked against the endpoint that serves the same data: the CSV must hold the
API's exact values, the Excel file the same numbers, and the PDF the same values formatted.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

import openpyxl
import pypdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services import reports as service
from tests.conftest import ClientFactory
from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK, weekdays
from tests.sec_helpers import DEVICES, INDUSTRIAL, RETAIL, make_pipeline

REPORTS = "/api/v1/reports"
START = date(2024, 1, 2)
DAYS = weekdays(START, 90)


# ---------------------------------------------------------------------------- helpers


def create(client: TestClient, fmt: str, **params: Any) -> dict[str, Any]:
    response = client.post(REPORTS, json={"format": fmt, "params": params})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def download(client: TestClient, report: dict[str, Any]) -> bytes:
    response = client.get(report["download_path"])
    assert response.status_code == 200, response.text
    assert response.headers["x-content-sha256"] == report["sha256"]
    assert hashlib.sha256(response.content).hexdigest() == report["sha256"]
    assert len(response.content) == report["size_bytes"]
    assert response.headers["content-disposition"] == (
        f'attachment; filename="{report["file_name"]}"'
    )
    return response.content


class CsvReport:
    def __init__(self, content: bytes) -> None:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8")))
        assert reader.fieldnames == [
            "table",
            "row",
            "row_label",
            "column",
            "column_label",
            "value",
            "unit",
            "note",
        ]
        self.rows = list(reader)
        self.cells: dict[tuple[str, str, str], dict[str, str]] = {}
        self.by_row: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(dict)
        for row in self.rows:
            self.cells[(row["table"], row["row_label"], row["column"])] = row
            self.by_row[(row["table"], row["row"])][row["column"]] = row

    def value(self, table: str, row: str, column: str) -> str:
        return self.cells[(table, row, column)]["value"]

    def note(self, table: str, row: str, column: str) -> str:
        return self.cells[(table, row, column)]["note"]

    def tables(self) -> list[str]:
        return list(dict.fromkeys(r["table"] for r in self.rows))


def pdf_text(content: bytes) -> str:
    """The PDF's text with whitespace collapsed (table cells wrap lines)."""
    reader = pypdf.PdfReader(io.BytesIO(content))
    return " ".join(" ".join(page.extract_text() for page in reader.pages).split())


def same(csv_value: str, api_value: Any) -> bool:
    if api_value is None:
        return csv_value == ""
    return Decimal(csv_value) == Decimal(str(api_value))


def import_prices(client: TestClient, symbol: str, closes: list[float]) -> None:
    rows = "".join(f"{d.isoformat()},{c:.4f},{c:.4f}\n" for d, c in zip(DAYS, closes, strict=False))
    response = client.post(
        "/api/v1/prices/imports",
        json={"symbol": symbol, "currency": "USD", "csv": "date,close,adj_close\n" + rows},
    )
    assert response.status_code == 201, response.text


def walk(base: float, step: float) -> list[float]:
    return [base * (1 + step * math.sin(i / 3)) * (1 + 0.001 * i) for i in range(len(DAYS))]


@pytest.fixture
def companies(db: Engine, client: TestClient) -> TestClient:
    make_pipeline(db).ingest_companies([DEVICES, INDUSTRIAL, RETAIL])
    return client


@pytest.fixture
def portfolio(client: TestClient) -> tuple[TestClient, int]:
    import_prices(client, SYNTHETIC_STOCK, walk(100, 0.02))
    import_prices(client, SYNTHETIC_BENCHMARK, walk(400, 0.01))
    created = client.post(
        "/api/v1/portfolios",
        json={"name": "Synthetic report test", "benchmark_symbol": SYNTHETIC_BENCHMARK},
    )
    assert created.status_code == 201, created.text
    pid: int = created.json()["id"]
    for body in (
        {"txn_type": "deposit", "trade_date": "2024-01-02", "amount": "10000"},
        {
            "txn_type": "buy",
            "trade_date": "2024-01-03",
            "symbol": SYNTHETIC_STOCK,
            "quantity": "20",
            "price": "101.5",
            "fees": "1",
        },
        {
            "txn_type": "buy",
            "trade_date": "2024-01-04",
            "symbol": SYNTHETIC_BENCHMARK,
            "quantity": "5",
            "price": "402",
        },
    ):
        response = client.post(f"/api/v1/portfolios/{pid}/transactions", json=body)
        assert response.status_code == 201, response.text
    return client, pid


# ---------------------------------------------------------------------------- catalog


def test_the_catalog_lists_types_formats_and_access(client_without_db: TestClient) -> None:
    body = client_without_db.get(f"{REPORTS}/types").json()
    access = {t["type"]: t["local_only"] for t in body["types"]}
    assert access == {
        "company_summary": False,
        "comparison": False,
        "portfolio": True,
        "security_risk": True,
        "portfolio_risk": True,
        "forecast": True,
    }
    assert all(t["formats"] == ["csv", "xlsx", "pdf"] for t in body["types"])
    assert "Tiingo" in body["export_policy"] and "user-provided" in body["export_policy"]


# ---------------------------------------------------------------------------- company summary


def test_a_company_summary_csv_holds_the_apis_exact_values(companies: TestClient) -> None:
    report = create(companies, "csv", type="company_summary", cik=DEVICES, periods=3)
    assert report["report_type"] == "company_summary"
    assert report["local_only"] is False
    assert report["media_type"].startswith("text/csv")
    assert report["file_name"].endswith(".csv") and report["file_name"].startswith("finsight-")
    assert report["methodology_version"] == "0.2"
    assert report["notices"] == []
    doc = CsvReport(download(companies, report))
    assert doc.tables() == [
        "income_statement",
        "balance_sheet",
        "cash_flow_statement",
        "ratios",
        "filings",
        "report",
        "sources",
        "methodology",
        "limitations",
    ]

    for statement in ("income_statement", "balance_sheet", "cash_flow_statement"):
        api = companies.get(
            f"/api/v1/companies/{DEVICES}/statements/{statement}", params={"view": "annual"}
        ).json()
        periods = api["periods"][-3:]
        columns = {r["column"] for r in doc.rows if r["table"] == statement}
        assert columns == {p["label"] for p in periods}
        compared = 0
        for row in api["rows"]:
            for period, cell in zip(periods, row["cells"][-3:], strict=True):
                found = doc.cells[(statement, row["line_item"]["display_name"], period["label"])]
                if cell["status"] == "ok":
                    assert same(found["value"], cell["value"]), (row, period)
                    compared += 1
                else:
                    assert found["value"] == ""
                    assert found["note"]
        assert compared > 0

    metrics = companies.get(
        f"/api/v1/companies/{DEVICES}/metrics", params={"view": "annual"}
    ).json()
    periods = metrics["periods"][-3:]
    for series in metrics["metrics"]:
        for period, result in zip(periods, series["results"][-3:], strict=True):
            found = doc.cells[("ratios", series["display_name"], period["label"])]
            if result["status"] == "ok":
                assert Decimal(found["value"]) == Decimal(result["value_exact"])
                assert found["unit"] in ("fraction", "multiple", "USD")
            else:
                assert found["value"] == "" and result["status"].replace("_", " ") in (
                    found["note"].lower()
                )

    accessions = {r["row_label"] for r in doc.rows if r["table"] == "filings"}
    filings = companies.get(f"/api/v1/companies/{DEVICES}/filings").json()["items"]
    assert accessions and accessions <= {f["accession_number"] for f in filings}
    assert doc.value("sources", "sec_edgar", "raw_values_allowed") == "true"
    assert doc.value("report", "Data as of", "value") == report["data_as_of"]


def test_a_company_summary_workbook_and_pdf_match_the_api(companies: TestClient) -> None:
    api = companies.get(
        f"/api/v1/companies/{DEVICES}/statements/income_statement", params={"view": "annual"}
    ).json()
    latest = api["periods"][-1]["label"]
    revenue = next(r for r in api["rows"] if r["line_item"]["metric"] == "revenue")
    value = revenue["cells"][-1]["value"]

    xlsx = download(companies, create(companies, "xlsx", type="company_summary", cik=DEVICES))
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    assert wb.sheetnames[0] == "Report"
    assert {"Income statement", "Balance sheet", "Ratios", "Sources"} <= set(wb.sheetnames)
    ws = wb["Income statement"]
    header = [c.value for c in ws[1]]
    column = header.index(latest) + 1
    row = next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value == "Revenue")
    cell = ws.cell(row, column)
    assert cell.value == pytest.approx(float(value), rel=0, abs=0)
    assert cell.number_format == '#,##0.0,,"M"'
    assert ws.freeze_panes == "A2"

    pdf = download(companies, create(companies, "pdf", type="company_summary", cik=DEVICES))
    assert pdf.startswith(b"%PDF-")
    text_ = pdf_text(pdf)
    assert f"{value / 1_000_000:,.1f}" in text_
    assert "Income statement" in text_ and "Appendix" in text_
    assert "Source: U.S. Securities and Exchange Commission, EDGAR" in text_


# ---------------------------------------------------------------------------- comparison


def test_a_comparison_report_matches_the_comparison_endpoint(companies: TestClient) -> None:
    api = companies.get("/api/v1/comparisons", params={"ciks": f"{DEVICES},{INDUSTRIAL}"}).json()
    report = create(companies, "csv", type="comparison", ciks=[DEVICES, INDUSTRIAL])
    doc = CsvReport(download(companies, report))
    compared = 0
    for metric in api["metrics"]:
        for item in metric["results"]:
            found = doc.cells[("metrics", metric["display_name"], item["cik"])]
            if item["result"]["status"] == "ok":
                assert Decimal(found["value"]) == Decimal(item["result"]["value_exact"])
                compared += 1
            else:
                assert found["value"] == ""
    assert compared > 0
    names = {r["column_label"] for r in doc.rows if r["table"] == "metrics"}
    assert {c["name"] for c in api["companies"]} <= names
    for warning in api["alignment_warnings"]:
        assert doc.value("alignment_warnings", warning["code"], "message") == warning["message"]
    assert report["title"].startswith("Comparison: ")


def test_comparison_and_company_requests_are_validated(companies: TestClient) -> None:
    one = companies.post(
        REPORTS,
        json={"format": "csv", "params": {"type": "comparison", "ciks": [DEVICES]}},
    )
    assert one.status_code == 422
    unknown = companies.post(
        REPORTS,
        json={"format": "pdf", "params": {"type": "company_summary", "cik": "9990000099"}},
    )
    assert unknown.status_code == 404
    bad_format = companies.post(
        REPORTS,
        json={"format": "docx", "params": {"type": "company_summary", "cik": DEVICES}},
    )
    assert bad_format.status_code == 422


# ---------------------------------------------------------------------------- portfolio


def test_a_portfolio_report_matches_holdings_and_includes_user_provided_prices(
    portfolio: tuple[TestClient, int],
) -> None:
    client, pid = portfolio
    holdings = client.get(f"/api/v1/portfolios/{pid}/holdings").json()
    performance = client.get(f"/api/v1/portfolios/{pid}/performance").json()
    report = create(client, "csv", type="portfolio", portfolio_id=pid)
    assert report["local_only"] is True
    assert report["data_as_of"] == holdings["as_of"]
    assert report["notices"] == []
    doc = CsvReport(download(client, report))

    for h in holdings["holdings"]:
        for key in ("quantity", "cost_basis", "market_value", "unrealized_pnl", "weight"):
            assert same(doc.value("holdings", h["symbol"], key), h[key]), key
        # Prices imported from the owner's CSV are exported, labelled user-provided.
        assert same(doc.value("holdings", h["symbol"], "price"), h["price"])
        assert (
            doc.value("holdings", h["symbol"], "price_source") == h["price_source"]["source_name"]
        )
    totals = holdings["totals"]
    assert same(doc.value("totals", "Total value", "value"), totals["total_value"])
    assert same(doc.value("totals", "Cash", "value"), totals["cash"])
    assert same(doc.value("performance", "Time-weighted return", "value"), performance["twr"])
    daily = [r for r in doc.rows if r["table"] == "performance_series" and r["column"] == "value"]
    assert len(daily) == len(performance["points"])
    assert [r["value"] for r in daily] == [p["value"] for p in performance["points"]]
    ledger = [r for r in doc.rows if r["table"] == "transactions" and r["column"] == "type"]
    assert [r["value"] for r in ledger] == ["deposit", "buy", "buy"]
    source = doc.cells[("sources", "price_csv_import", "user_provided")]
    assert source["value"] == "true"
    assert doc.value("sources", "price_csv_import", "raw_values_allowed") == "true"


def test_raw_tiingo_prices_are_withheld_but_derived_values_are_kept(
    portfolio: tuple[TestClient, int], db: Engine
) -> None:
    client, pid = portfolio
    with db.begin() as connection:  # SYNTHETIC prices relabelled as if a Tiingo refresh stored them
        connection.execute(
            text(
                "UPDATE market_prices SET data_source_id = "
                "(SELECT id FROM data_sources WHERE code = 'tiingo') "
                "WHERE security_id = (SELECT id FROM securities WHERE symbol = :symbol)"
            ),
            {"symbol": SYNTHETIC_STOCK},
        )
    holdings = client.get(f"/api/v1/portfolios/{pid}/holdings").json()
    stock = next(h for h in holdings["holdings"] if h["symbol"] == SYNTHETIC_STOCK)
    assert stock["price_source"]["code"] == "tiingo"

    report = create(client, "csv", type="portfolio", portfolio_id=pid)
    assert len(report["notices"]) == 1
    assert report["notices"][0].startswith("1 raw value(s) withheld.")
    assert "Tiingo" in report["notices"][0]
    doc = CsvReport(download(client, report))
    assert doc.value("holdings", SYNTHETIC_STOCK, "price") == ""
    assert doc.note("holdings", SYNTHETIC_STOCK, "price").startswith("Withheld")
    # Derived figures stay, with the source attributed in the appendix.
    assert same(doc.value("holdings", SYNTHETIC_STOCK, "market_value"), stock["market_value"])
    assert same(
        doc.value("holdings", SYNTHETIC_BENCHMARK, "price"),
        next(h for h in holdings["holdings"] if h["symbol"] == SYNTHETIC_BENCHMARK)["price"],
    )
    assert doc.value("sources", "tiingo", "raw_values_allowed") == "false"
    assert doc.value("sources", "tiingo", "attribution") == "Source: Tiingo"

    pdf = pdf_text(download(client, create(client, "pdf", type="portfolio", portfolio_id=pid)))
    assert "Withheld (Tiingo End-of-Day Prices licence)" in pdf
    assert f"{Decimal(stock['price']):,.2f}" not in pdf.split("Holdings", 1)[1].split("Totals")[0]


def test_owner_text_cannot_become_a_formula_or_pdf_markup(
    portfolio: tuple[TestClient, int],
) -> None:
    client, pid = portfolio
    renamed = client.patch(
        f"/api/v1/portfolios/{pid}", json={"name": '=HYPERLINK("http://evil.test","x")'}
    )
    assert renamed.status_code == 200, renamed.text
    note = client.post(
        f"/api/v1/portfolios/{pid}/transactions",
        json={
            "txn_type": "fee",
            "trade_date": "2024-01-05",
            "amount": "2",
            "note": "@SUM(A1:A9) <b>not bold</b> & co",
        },
    )
    assert note.status_code == 201, note.text

    doc = CsvReport(download(client, create(client, "csv", type="portfolio", portfolio_id=pid)))
    notes = [r["value"] for r in doc.rows if r["table"] == "transactions" and r["column"] == "note"]
    assert "'@SUM(A1:A9) <b>not bold</b> & co" in notes
    assert doc.value("report", "Portfolio", "value") == '\'=HYPERLINK("http://evil.test","x")'

    xlsx = download(client, create(client, "xlsx", type="portfolio", portfolio_id=pid))
    with zipfile.ZipFile(io.BytesIO(xlsx)) as archive:
        sheets = [n for n in archive.namelist() if n.startswith("xl/worksheets/")]
        assert sheets and not any(b"<f>" in archive.read(n) for n in sheets)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    cover = wb["Report"]
    title = next(c for c in cover["B"] if c.value and str(c.value).startswith("=HYPERLINK"))
    assert title.data_type == "s"

    pdf = pdf_text(download(client, create(client, "pdf", type="portfolio", portfolio_id=pid)))
    assert "@SUM(A1:A9) <b>not bold</b> & co" in pdf


# ---------------------------------------------------------------------------- risk


def test_risk_reports_match_the_risk_endpoints(portfolio: tuple[TestClient, int]) -> None:
    client, pid = portfolio
    params: dict[str, str | int] = {"window": 60, "benchmark": SYNTHETIC_BENCHMARK}
    api = client.get(f"/api/v1/risk/securities/{SYNTHETIC_STOCK}", params=params).json()
    report = create(
        client,
        "csv",
        type="security_risk",
        symbol=SYNTHETIC_STOCK,
        window=60,
        benchmark=SYNTHETIC_BENCHMARK,
    )
    doc = CsvReport(download(client, report))
    measures = api["measures"]
    assert same(
        doc.value("measures", "Volatility (annualized)", "value"), measures["volatility"]["value"]
    )
    assert same(doc.value("measures", "Beta", "value"), measures["beta"]["value"])
    assert same(
        doc.value("measures", "Maximum drawdown", "value"),
        measures["max_drawdown"]["measure"]["value"],
    )
    # No risk-free rate stored: Sharpe is unavailable, with the reason in the note.
    assert measures["sharpe"]["status"] == "unavailable"
    assert doc.value("measures", "Sharpe ratio (annualized)", "value") == ""
    assert measures["sharpe"]["reason"] in doc.note(
        "measures", "Sharpe ratio (annualized)", "value"
    )
    assert report["data_as_of"] == api["window"]["end"]

    api = client.get(f"/api/v1/risk/portfolios/{pid}", params={"window": 60}).json()
    report = create(client, "xlsx", type="portfolio_risk", portfolio_id=pid, window=60)
    wb = openpyxl.load_workbook(io.BytesIO(download(client, report)))
    ws = wb["Holding weights"]
    weights = {ws.cell(r, 1).value: ws.cell(r, 3).value for r in range(2, ws.max_row + 1)}
    for h in api["holdings"]:
        assert weights[h["symbol"]] == pytest.approx(float(h["weight"]), rel=1e-12)
    assert ws.cell(2, 3).number_format == "0.00%"


# ---------------------------------------------------------------------------- forecast


def test_a_forecast_report_matches_the_stored_run(companies: TestClient) -> None:
    run = companies.post(
        "/api/v1/forecasts/runs",
        json={
            "target": "revenue",
            "cik": RETAIL,
            "model": "holt_winters",
            "horizon": 4,
            "as_of": "2024-03-01",
        },
    )
    assert run.status_code == 201, run.text
    detail = companies.get(f"/api/v1/forecasts/runs/{run.json()['id']}").json()
    report = create(companies, "csv", type="forecast", run_id=detail["id"])
    assert report["methodology_version"] == detail["model_version"]
    assert report["data_as_of"] == "2024-03-01"
    doc = CsvReport(download(companies, report))
    rows = [v for k, v in doc.by_row.items() if k[0] == "forecast"]
    expected = [
        (s["series"], s["scenario"], p["step"], p["point"], p["lower"], p["upper"])
        for s in detail["series"]
        for p in s["points"]
    ]
    got = [
        (
            r["role"]["row_label"],
            r["scenario"]["value"],
            int(r["step"]["value"]),
            float(r["point"]["value"]),
            float(r["lower"]["value"]) if r["lower"]["value"] else None,
            float(r["upper"]["value"]) if r["upper"]["value"] else None,
        )
        for r in rows
    ]
    assert got == expected
    for e in detail["evaluations"]:
        assert same(doc.value("evaluation", e["series"], "mae"), e["mae"])
    assert doc.value("report", "Verdict", "value") == detail["verdict"].replace("_", " ")
    limitations = [r["value"] for r in doc.rows if r["table"] == "limitations"]
    assert all(text_ in limitations for text_ in detail["limitations"])
    restated = doc.value("methodology", "Restatements", "text")
    assert "FY2021 Q4" in restated

    pdf = pdf_text(
        download(companies, create(companies, "pdf", type="forecast", run_id=detail["id"]))
    )
    assert "Backtest records" in pdf  # named as CSV and Excel only
    assert "Estimate, not a reported figure" in pdf


def test_unknown_subjects_are_404(client: TestClient) -> None:
    for params in (
        {"type": "portfolio", "portfolio_id": 999},
        {"type": "forecast", "run_id": 999},
        {"type": "security_risk", "symbol": "NOPE"},
    ):
        response = client.post(REPORTS, json={"format": "csv", "params": params})
        assert response.status_code == 404, (params, response.text)


# ---------------------------------------------------------------------------- storage and access


def test_reports_are_listed_newest_first_and_can_be_deleted(companies: TestClient) -> None:
    first = create(companies, "csv", type="company_summary", cik=DEVICES)
    second = create(companies, "pdf", type="company_summary", cik=INDUSTRIAL)
    items = companies.get(REPORTS).json()["items"]
    assert [i["id"] for i in items] == [second["id"], first["id"]]
    assert companies.get(f"{REPORTS}/{first['id']}").json() == first
    assert companies.delete(f"{REPORTS}/{first['id']}").status_code == 204
    assert companies.get(f"{REPORTS}/{first['id']}").status_code == 404
    assert companies.get(f"{REPORTS}/{first['id']}/download").status_code == 404
    assert [i["id"] for i in companies.get(REPORTS).json()["items"]] == [second["id"]]


def test_shared_deployments_serve_only_company_and_comparison_reports(
    db: Engine,
    client_factory: ClientFactory,
    migrated_database: str,
    portfolio: tuple[TestClient, int],
) -> None:
    local, pid = portfolio
    make_pipeline(db).ingest_companies([DEVICES])
    private = create(local, "csv", type="portfolio", portfolio_id=pid)
    shared = client_factory(database_url=migrated_database, finsight_env="production")

    public = create(shared, "pdf", type="company_summary", cik=DEVICES)
    assert public["local_only"] is False
    download(shared, public)
    assert shared.get(f"{REPORTS}/{public['id']}").status_code == 200

    refused = shared.post(
        REPORTS, json={"format": "csv", "params": {"type": "portfolio", "portfolio_id": pid}}
    )
    assert refused.status_code == 403
    assert refused.json()["type"].endswith("local-only-feature")
    assert shared.get(f"{REPORTS}/{private['id']}").status_code == 403
    assert shared.get(private["download_path"]).status_code == 403
    assert shared.get(REPORTS).status_code == 403
    assert shared.delete(f"{REPORTS}/{public['id']}").status_code == 403


def test_oversized_reports_are_refused(
    companies: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "MAX_REPORT_BYTES", 100)
    response = companies.post(
        REPORTS, json={"format": "csv", "params": {"type": "company_summary", "cik": DEVICES}}
    )
    assert response.status_code == 422
    assert "limit" in response.json()["detail"]
    assert companies.get(REPORTS).json()["items"] == []


def test_the_database_checks_size_and_hash_against_the_stored_bytes(
    companies: TestClient, db: Engine
) -> None:
    report = create(companies, "csv", type="company_summary", cik=DEVICES)
    with Session(db) as session, pytest.raises(IntegrityError):
        session.execute(
            text("UPDATE generated_reports SET content = 'tampered' WHERE id = :id"),
            {"id": report["id"]},
        )
        session.commit()
