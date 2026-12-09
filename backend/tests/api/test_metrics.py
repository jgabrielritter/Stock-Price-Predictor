def test_lists_all_definitions_without_values(client_without_db) -> None:
    response = client_without_db.get("/api/v1/metrics/definitions")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 10 == len(body["items"])
    assert body["methodology_version"] == "0.1"
    assert "no values" in body["note"]
    for item in body["items"]:
        assert "value" not in item
        assert item["methodology_reference"].startswith("docs/FINANCIAL_METHODOLOGY.md#")


def test_filters_by_category(client_without_db) -> None:
    body = client_without_db.get("/api/v1/metrics/definitions?category=liquidity").json()
    assert {item["id"] for item in body["items"]} == {"current_ratio", "quick_ratio"}


def test_rejects_unknown_category(client_without_db) -> None:
    response = client_without_db.get("/api/v1/metrics/definitions?category=vibes")
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"


def test_single_definition(client_without_db) -> None:
    body = client_without_db.get("/api/v1/metrics/definitions/quick_ratio").json()
    assert body["formula"].endswith("/ Current liabilities")
    optional = {i["line_item"]: i["optional"] for i in body["required_inputs"]}
    assert optional["short_term_investments"] is True
    assert optional["cash_and_equivalents"] is False


def test_unknown_definition_is_problem_404(client_without_db) -> None:
    response = client_without_db.get("/api/v1/metrics/definitions/ebitda_magic")
    assert response.status_code == 404
    assert response.json()["type"] == "urn:finsight:problem:not-found"
