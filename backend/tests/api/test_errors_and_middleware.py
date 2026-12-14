import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings


def test_unknown_route_is_problem_json(client_without_db) -> None:
    response = client_without_db.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["instance"] == "/api/v1/does-not-exist"
    assert body["request_id"] == response.headers["x-request-id"]


def test_wrong_method_is_405_problem(client_without_db) -> None:
    response = client_without_db.post("/api/v1/health")
    assert response.status_code == 405
    assert response.json()["type"] == "urn:finsight:problem:method-not-allowed"


def test_validation_errors_do_not_echo_input(client) -> None:
    response = client.get("/api/v1/pipeline/runs?data_source=<script>x</script>")
    assert response.status_code == 422
    assert response.json()["errors"][0]["loc"] == ["query", "data_source"]
    assert "<script>" not in response.text


def test_request_id_is_propagated_or_generated(client_without_db) -> None:
    echoed = client_without_db.get("/api/v1/health", headers={"X-Request-ID": "trace-123"})
    assert echoed.headers["x-request-id"] == "trace-123"
    replaced = client_without_db.get("/api/v1/health", headers={"X-Request-ID": "bad id\n"})
    assert replaced.headers["x-request-id"] != "bad id\n"
    assert len(replaced.headers["x-request-id"]) == 32


def test_unhandled_errors_are_generic_500_problems() -> None:
    app = create_app(make_settings())

    @app.get("/api/v1/boom")
    def boom() -> None:
        raise RuntimeError("internal detail that must not leak")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/boom")
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert "internal detail" not in response.text
    assert response.json()["request_id"]


def test_cors_allows_only_configured_origins(client_without_db) -> None:
    allowed = client_without_db.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    denied = client_without_db.get("/api/v1/health", headers={"Origin": "https://evil.test"})
    assert "access-control-allow-origin" not in denied.headers


def _preflight(client, method: str):
    return client.options(
        "/api/v1/portfolios",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "content-type",
        },
    )


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_cors_allows_writes_from_the_browser_only_in_local_environments(
    client_factory, method: str
) -> None:
    local = _preflight(client_factory(finsight_env="development"), method)
    assert local.status_code == 200
    assert method in local.headers["access-control-allow-methods"]

    shared = _preflight(client_factory(finsight_env="production"), method)
    assert shared.status_code == 400
    assert method not in shared.headers["access-control-allow-methods"]
