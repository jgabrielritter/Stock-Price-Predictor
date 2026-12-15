"""Abuse controls for shared deployments: rate limits, report retention, security headers and
no interactive docs. All company data here comes from the SYNTHETIC SEC fixtures."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app import cli
from app.core.rate_limit import RateLimiter
from tests.conftest import ClientFactory, make_settings
from tests.sec_helpers import DEVICES, make_pipeline

SHARED: dict[str, Any] = {"finsight_env": "production", "cors_origins": "https://finsight.test"}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ------------------------------------------------------------------------- the limiter


def test_the_limiter_allows_the_limit_then_refuses_until_the_window_ends() -> None:
    clock = Clock()
    limiter = RateLimiter(3, 60, clock=clock)
    assert [limiter.hit("a") for _ in range(3)] == [None, None, None]
    assert limiter.hit("a") == 60
    clock.now += 45.5
    assert limiter.hit("a") == 15  # rounded up, never 0
    assert limiter.hit("b") is None  # counted per client
    clock.now += 14.5
    assert limiter.hit("a") is None


def test_the_limiter_bounds_its_memory() -> None:
    clock = Clock()
    limiter = RateLimiter(1, 60, clock=clock, max_keys=4)
    for key in "abcd":
        limiter.hit(key)
    clock.now += 61  # every window has finished: all are dropped
    limiter.hit("e")
    assert set(limiter._windows) == {"e"}
    for key in "fgh":
        limiter.hit(key)
    limiter.hit("i")  # a flood of live windows: the oldest half goes
    assert len(limiter._windows) <= 4
    assert "i" in limiter._windows


# ------------------------------------------------------------------------- the API


def test_a_shared_deployment_limits_requests_per_client(client_factory: ClientFactory) -> None:
    client = client_factory(rate_limit_per_minute=3, **SHARED)
    for _ in range(3):
        assert client.get("/api/v1/metrics/definitions").status_code == 200
    refused = client.get("/api/v1/metrics/definitions")
    assert refused.status_code == 429
    assert refused.headers["content-type"] == "application/problem+json"
    assert refused.json()["type"] == "urn:finsight:problem:rate-limited"
    assert 1 <= int(refused.headers["Retry-After"]) <= 60
    assert refused.headers["X-Request-ID"]
    assert refused.headers["X-Content-Type-Options"] == "nosniff"
    # Health checks (container and proxy probes) are never counted or refused.
    for _ in range(5):
        assert client.get("/api/v1/health").status_code == 200


def test_report_creation_has_its_own_tighter_limit(client_factory: ClientFactory) -> None:
    client = client_factory(report_rate_limit_per_hour=2, **SHARED)
    # Every attempt counts, whatever its outcome (here 503: no database is configured).
    assert [client.post("/api/v1/reports", json={}).status_code for _ in range(2)] == [503, 503]
    refused = client.post("/api/v1/reports", json={})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 60
    assert client.get("/api/v1/reports/types").status_code == 200


def test_a_local_instance_is_not_limited(client_factory: ClientFactory) -> None:
    client = client_factory(rate_limit_per_minute=1, report_rate_limit_per_hour=1)
    for _ in range(3):
        assert client.get("/api/v1/metrics/definitions").status_code == 200


def test_zero_switches_a_limit_off(client_factory: ClientFactory) -> None:
    client = client_factory(rate_limit_per_minute=0, **SHARED)
    for _ in range(5):
        assert client.get("/api/v1/metrics/definitions").status_code == 200


@pytest.mark.parametrize("env", ["production", "development"])
def test_every_response_carries_security_headers(client_factory: ClientFactory, env: str) -> None:
    client = client_factory(finsight_env=env)
    for response in (
        client.get("/api/v1/metrics/definitions"),
        client.get("/api/v1/nowhere"),
        client.get("/api/v1/companies/123"),  # 503 problem: no database
    ):
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["Content-Security-Policy"].startswith("default-src 'none'")


def test_the_interactive_docs_are_local_only(client_factory: ClientFactory) -> None:
    shared = client_factory(**SHARED)
    assert shared.get("/api/v1/docs").status_code == 404
    assert shared.get("/api/v1/openapi.json").status_code == 200
    local = client_factory()
    docs = local.get("/api/v1/docs")
    assert docs.status_code == 200
    assert "Content-Security-Policy" not in docs.headers


# ------------------------------------------------------------------------- retention


def stored_report(engine: Engine, created_at: datetime) -> None:
    """A stand-in stored report row (SYNTHETIC bytes), dated as the test needs."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO generated_reports (report_type, title, subject, file_format,"
                " media_type, file_name, content, size_bytes, sha256, params, data_as_of,"
                " methodology_version, generator_version, local_only, notices, created_at)"
                " VALUES ('company_summary', 't', 's', 'csv', 'text/csv', 'f.csv', 'x', 1,"
                " encode(sha256('x'), 'hex'), CAST('{}' AS jsonb), NULL, 'm', 'g', false,"
                " CAST('[]' AS jsonb), :created_at)"
            ),
            {"created_at": created_at},
        )


def count_reports(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT count(*) FROM generated_reports")).scalar_one())


def test_a_shared_deployment_deletes_expired_reports_when_creating_one(
    db: Engine, migrated_database: str, client_factory: ClientFactory
) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    now = datetime.now(UTC)
    stored_report(db, now - timedelta(days=31))
    stored_report(db, now - timedelta(days=5))
    client = client_factory(database_url=migrated_database, report_retention_days=30, **SHARED)
    created = client.post(
        "/api/v1/reports",
        json={"format": "csv", "params": {"type": "company_summary", "cik": DEVICES}},
    )
    assert created.status_code == 201, created.text
    assert count_reports(db) == 2


def test_a_local_instance_keeps_reports_until_pruned(
    db: Engine, migrated_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    stored_report(db, now - timedelta(days=400))
    stored_report(db, now - timedelta(days=40))
    stored_report(db, now - timedelta(days=1))

    def prune(*argv: str, **settings: Any) -> tuple[int, str]:
        out = io.StringIO()
        code = cli.main(
            ["reports", "prune", *argv],
            settings=make_settings(database_url=migrated_database, **settings),
            stdout=out,
        )
        return code, out.getvalue()

    code, output = prune("--older-than-days", "365", "--json")
    assert (code, json.loads(output)) == (0, {"deleted": 1, "older_than_days": 365})
    code, output = prune()  # REPORT_RETENTION_DAYS, 30 by default
    assert (code, output) == (0, "Deleted 1 stored report(s) older than 30 day(s).\n")
    assert count_reports(db) == 1

    code, _ = prune(report_retention_days=0)
    assert code == cli.EXIT_USAGE
    assert "--older-than-days" in capsys.readouterr().err
    assert count_reports(db) == 1


# ------------------------------------------------------------------------- caching


def test_json_reads_are_revalidated_with_an_etag(client_factory: ClientFactory) -> None:
    client = client_factory()
    first = client.get("/api/v1/metrics/definitions")
    etag = first.headers["ETag"]
    assert first.headers["Cache-Control"] == "no-cache"
    again = client.get("/api/v1/metrics/definitions", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["ETag"] == etag
    assert again.headers["X-Content-Type-Options"] == "nosniff"
    changed = client.get("/api/v1/metrics/definitions", headers={"If-None-Match": '"other"'})
    assert changed.status_code == 200
    assert changed.json() == first.json()
    assert int(changed.headers["content-length"]) == len(changed.content)


def test_errors_and_health_are_never_stored(client_factory: ClientFactory) -> None:
    client = client_factory(rate_limit_per_minute=1, **SHARED)
    assert client.get("/api/v1/health").headers["Cache-Control"] == "no-store"
    assert "ETag" not in client.get("/api/v1/health").headers
    assert client.get("/api/v1/nowhere").headers["Cache-Control"] == "no-store"
    assert client.get("/api/v1/nowhere").headers["Cache-Control"] == "no-store"  # 429


def test_request_bodies_are_bounded(client_factory: ClientFactory) -> None:
    shared = client_factory(**SHARED)
    big = b'{"format": "csv", "params": {"type": "company_summary", "cik": "' + b"9" * 70_000
    refused = shared.post(
        "/api/v1/reports", content=big + b'"}}', headers={"content-type": "application/json"}
    )
    assert refused.status_code == 413
    assert refused.headers["content-type"].startswith("application/problem+json")
    assert refused.json()["type"] == "urn:finsight:problem:content-too-large"
    assert "64 KiB" in refused.json()["detail"]
    # A body sent without a declared length is cut off when it passes the limit.
    chunked = shared.post(
        "/api/v1/reports",
        content=iter([big, b'"}}']),
        headers={"content-type": "application/json"},
    )
    assert chunked.status_code == 413
    assert chunked.json()["type"] == "urn:finsight:problem:content-too-large"
    local = client_factory()
    accepted = local.post(
        "/api/v1/prices/imports",
        content=b'{"symbol": "SYNTH-A", "currency": "USD", "csv": "' + b"x" * 1_000_000 + b'"}',
        headers={"content-type": "application/json"},
    )
    assert accepted.status_code != 413  # 503 here: no database is configured
