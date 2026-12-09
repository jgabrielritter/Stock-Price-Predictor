from sqlalchemy import text

from tests.conftest import insert_run


def test_history_is_empty_on_a_fresh_database(client) -> None:
    response = client.get("/api/v1/pipeline/runs")
    assert response.status_code == 200
    assert response.json() == {"page": 1, "page_size": 50, "total": 0, "items": []}


def test_runs_are_newest_first_and_paginated(client, db) -> None:
    first = insert_run(db, started_at="2026-01-01T00:00:00Z", completed_at="2026-01-01T01:00:00Z")
    second = insert_run(
        db,
        status="failed",
        started_at="2026-01-02T00:00:00Z",
        completed_at="2026-01-02T00:01:00Z",
        records_failed=10,
    )
    third = insert_run(db, status="running", started_at="2026-01-03T00:00:00Z", completed_at=None)

    body = client.get("/api/v1/pipeline/runs?page_size=2").json()
    assert body["total"] == 3
    assert [item["id"] for item in body["items"]] == [third, second]
    assert body["items"][0]["data_source_code"] == "sec_edgar"
    page_two = client.get("/api/v1/pipeline/runs?page_size=2&page=2").json()
    assert [item["id"] for item in page_two["items"]] == [first]

    failed = client.get("/api/v1/pipeline/runs?status=failed").json()
    assert [item["id"] for item in failed["items"]] == [second]
    by_source = client.get("/api/v1/pipeline/runs?data_source=sec_edgar").json()
    assert by_source["total"] == 3


def test_unknown_data_source_is_404(client) -> None:
    response = client.get("/api/v1/pipeline/runs?data_source=not_registered")
    assert response.status_code == 404
    assert "not_registered" in response.json()["detail"]


def test_invalid_filters_are_422(client) -> None:
    assert client.get("/api/v1/pipeline/runs?status=done").status_code == 422
    assert client.get("/api/v1/pipeline/runs?page_size=500").status_code == 422
    assert client.get("/api/v1/pipeline/runs?data_source=Bad-Code").status_code == 422


def test_run_detail_includes_validation_results(client, db) -> None:
    run_id = insert_run(db, status="partial", records_failed=2)
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO validation_results (ingestion_run_id, validation_type, status,"
                " affected_records, message) VALUES (:id, 'duplicate_fact_conflict', 'warning',"
                " 2, 'Two filings disagree')"
            ),
            {"id": run_id},
        )
    body = client.get(f"/api/v1/pipeline/runs/{run_id}").json()
    assert body["status"] == "partial"
    assert [(v["validation_type"], v["status"]) for v in body["validation_results"]] == [
        ("duplicate_fact_conflict", "warning")
    ]


def test_missing_run_is_404(client) -> None:
    assert client.get("/api/v1/pipeline/runs/999").status_code == 404
