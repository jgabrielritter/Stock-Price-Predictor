import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXPECTED_PATHS = {
    "/api/v1/health",
    "/api/v1/health/database",
    "/api/v1/metrics/definitions",
    "/api/v1/metrics/definitions/{metric_id}",
    "/api/v1/data-sources",
    "/api/v1/pipeline/runs",
    "/api/v1/pipeline/runs/{run_id}",
    # Phase 2
    "/api/v1/companies",
    "/api/v1/companies/{cik}",
    "/api/v1/companies/{cik}/filings",
    "/api/v1/companies/{cik}/facts",
    "/api/v1/companies/{cik}/facts/{fact_id}/source",
    "/api/v1/companies/{cik}/data-quality",
    # Phase 3
    "/api/v1/companies/{cik}/statements/{statement}",
    "/api/v1/companies/{cik}/metrics",
    "/api/v1/comparisons",
    "/api/v1/reference/sec-mappings",
    # Phase 4
    "/api/v1/securities",
    "/api/v1/securities/{symbol}/prices",
    "/api/v1/prices/imports",
    "/api/v1/portfolios",
    "/api/v1/portfolios/{portfolio_id}",
    "/api/v1/portfolios/{portfolio_id}/transactions",
    "/api/v1/portfolios/{portfolio_id}/transactions/{transaction_id}/void",
    "/api/v1/portfolios/{portfolio_id}/holdings",
    "/api/v1/portfolios/{portfolio_id}/performance",
    "/api/v1/reference-rates",
    "/api/v1/reference-rates/imports",
    "/api/v1/risk/securities/{symbol}",
    "/api/v1/risk/portfolios/{portfolio_id}",
    "/api/v1/risk/correlation",
    # Phase 6
    "/api/v1/forecasts/models",
    "/api/v1/forecasts/runs",
    "/api/v1/forecasts/runs/{run_id}",
    "/api/v1/forecasts/accuracy",
    "/api/v1/reports/types",
    "/api/v1/reports",
    "/api/v1/reports/{report_id}",
    "/api/v1/reports/{report_id}/download",
}
# Every other path is read-only. Writes exist only for prices and portfolios (Phase 4), rate
# imports (Phase 5) and forecast runs (Phase 6).
WRITE_METHODS = {
    "/api/v1/prices/imports": {"post"},
    "/api/v1/reference-rates/imports": {"post"},
    "/api/v1/portfolios": {"get", "post"},
    "/api/v1/portfolios/{portfolio_id}": {"get", "patch", "delete"},
    "/api/v1/portfolios/{portfolio_id}/transactions": {"get", "post"},
    "/api/v1/portfolios/{portfolio_id}/transactions/{transaction_id}/void": {"post"},
    "/api/v1/forecasts/runs": {"get", "post"},
    "/api/v1/forecasts/runs/{run_id}": {"get", "delete"},
    "/api/v1/reports": {"get", "post"},
    "/api/v1/reports/{report_id}": {"get", "delete"},
}


def test_app_starts_without_any_database() -> None:
    with TestClient(create_app(make_settings())) as client:
        assert client.get("/api/v1/health").status_code == 200


def test_openapi_documents_exactly_the_implemented_endpoints() -> None:
    with TestClient(create_app(make_settings())) as client:
        document = client.get("/api/v1/openapi.json").json()
        assert client.get("/api/v1/docs").status_code == 200
    assert set(document["paths"]) == EXPECTED_PATHS
    for path, ops in document["paths"].items():
        assert set(ops) == WRITE_METHODS.get(path, {"get"}), path


def test_openapi_export_is_deterministic() -> None:
    def export() -> str:
        return subprocess.run(
            [sys.executable, "-m", "app.scripts.export_openapi"],
            cwd=BACKEND_DIR,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    first = export()
    assert first == export()
    assert json.loads(first)["info"]["title"] == "FinSight API"


def test_openapi_documents_errors_as_problem_json() -> None:
    """Documented error responses must match what the error handlers actually send."""
    with TestClient(create_app(make_settings())) as client:
        document = client.get("/api/v1/openapi.json").json()
    problem_ref = {"$ref": "#/components/schemas/Problem"}
    error_responses = [
        (path, code, response)
        for path, ops in document["paths"].items()
        for operation in ops.values()
        for code, response in operation["responses"].items()
        if int(code) >= 400
    ]
    assert error_responses
    for path, code, response in error_responses:
        if path == "/api/v1/health/database":
            # Health reports its 503 state as a DatabaseHealth body, not a problem.
            assert response["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/DatabaseHealth"
            }
            continue
        assert response["content"] == {"application/problem+json": {"schema": problem_ref}}, (
            path,
            code,
        )
    assert "HTTPValidationError" not in document["components"]["schemas"]
