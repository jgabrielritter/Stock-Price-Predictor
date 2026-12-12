"""End-to-end pipeline runs against SYNTHETIC SEC fixtures served by an in-memory transport.

These tests prove the pipeline logic and database writes. They are not live SEC ingestion.
"""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from app.ingestion.sec.errors import SecConfigurationError
from app.ingestion.sec.pipeline import TickerResolutionError
from app.models import (
    Company,
    CompanyIdentifier,
    IngestionRun,
    NormalizedFact,
    NormalizedFactSource,
    SecFiling,
    SecRawFact,
    SecSourceDocument,
    ValidationResult,
)
from app.reference.sec_mappings import NORMALIZATION_VERSION
from tests.conftest import insert_run
from tests.sec_helpers import (
    DEVICES,
    INDUSTRIAL,
    SHELL,
    FixtureTransport,
    fixture_routes,
    make_pipeline,
)

pytestmark = pytest.mark.usefixtures("db")


def count(engine: Engine, model: Any, *where: Any) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def normalized(
    engine: Engine, cik: str, metric: str, period: str, frequency: str, fiscal_year: int
) -> NormalizedFact:
    with Session(engine) as session:
        return session.scalars(
            select(NormalizedFact).where(
                NormalizedFact.cik == cik,
                NormalizedFact.fiscal_year == fiscal_year,
                NormalizedFact.metric == metric,
                NormalizedFact.fiscal_period == period,
                NormalizedFact.frequency == frequency,
                NormalizedFact.currency == "USD",
            )
        ).one()


def test_full_ingest_of_three_companies(db: Engine) -> None:
    transport = FixtureTransport()
    pipeline = make_pipeline(db, transport)
    summary = pipeline.ingest_companies([DEVICES, INDUSTRIAL, SHELL])

    statuses = {c.cik: (c.status, c.facts) for c in summary.companies}
    assert statuses == {
        DEVICES: ("succeeded", "ingested"),
        INDUSTRIAL: ("partial", "ingested"),  # one malformed raw fact was rejected
        SHELL: ("partial", "unavailable"),  # companyfacts 404
    }
    assert summary.status == "partial"
    assert summary.counters.companies_processed == 3
    assert summary.counters.companies_failed == 0
    assert summary.counters.api_requests == len(transport.requests) == 6
    assert all(
        r.headers["user-agent"] == "FinSight-tests/0.1 (ops@finsight-tests.io)"
        for r in transport.requests
    )

    with Session(db) as session:
        run = session.get_one(IngestionRun, summary.run_id)
        assert run.status == "partial"
        assert run.run_type == "company_ingest"
        assert run.raw_facts_inserted == summary.counters.raw_facts_inserted > 0
        assert run.completed_at is not None
        assert run.error_summary and "HTTP 404" in run.error_summary
        devices = session.get_one(Company, DEVICES)
        assert devices.name == "Fixture Devices Inc. (SYNTHETIC)"
        assert devices.fiscal_year_end == "0928"
        assert devices.last_ingestion_status == "succeeded"
        assert devices.normalization_version == NORMALIZATION_VERSION
        assert session.get_one(Company, SHELL).facts_retrieved_at is None


def test_raw_payloads_are_stored_compressed_and_byte_identical(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    routes = fixture_routes()
    with Session(db) as session:
        doc = session.scalars(
            select(SecSourceDocument).where(
                SecSourceDocument.cik == DEVICES,
                SecSourceDocument.document_type == "companyfacts",
            )
        ).one()
        assert gzip.decompress(doc.payload) == routes[doc.url]
        assert len(doc.payload) < len(routes[doc.url])


def test_raw_facts_are_linked_to_filings_and_unmapped_concepts_kept(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with Session(db) as session:
        unlinked = session.scalar(
            select(func.count()).select_from(SecRawFact).where(SecRawFact.filing_id.is_(None))
        )
        assert unlinked == 0
        concepts = set(session.scalars(select(SecRawFact.concept).where(SecRawFact.cik == DEVICES)))
        assert {"AccountsPayableCurrent", "LongTermDebt", "NumberOfStores"} <= concepts
        # The FY2023 10-K is cited by facts but absent from submissions: a stub filing exists.
        stub_sources = set(
            session.scalars(select(SecFiling.record_source).where(SecFiling.cik == DEVICES))
        )
        assert stub_sources == {"submissions", "companyfacts"}


def test_normalized_facts_match_expected_values_and_lineage(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    fy = normalized(db, DEVICES, "revenue", "FY", "annual", 2024)
    assert fy.value == Decimal("421500000")
    assert fy.first_reported_value == Decimal("420000000")
    assert fy.is_restated
    assert fy.validation_status == "warning"
    q4 = normalized(db, DEVICES, "revenue", "Q4", "quarterly", 2024)
    assert q4.derivation == "q4_from_annual_minus_ytd"
    assert q4.is_restated
    with Session(db) as session:
        roles = set(
            session.scalars(
                select(NormalizedFactSource.role).where(
                    NormalizedFactSource.normalized_fact_id == q4.id
                )
            )
        )
        assert roles == {"minuend", "subtrahend"}
        selected = session.scalars(
            select(SecRawFact)
            .join(NormalizedFactSource, NormalizedFactSource.raw_fact_id == SecRawFact.id)
            .where(
                NormalizedFactSource.normalized_fact_id == fy.id,
                NormalizedFactSource.role == "selected",
            )
        ).one()
        assert selected.form == "10-K/A"
        assert fy.selected_accession == selected.accession_number


def test_conflicts_currency_and_subset_issues_are_recorded(db: Engine) -> None:
    make_pipeline(db).ingest_companies([INDUSTRIAL])
    fy2020 = normalized(db, INDUSTRIAL, "revenue", "FY", "annual", 2020)
    assert fy2020.period_end.isoformat() == "2021-01-02"  # 53-week year labelled FY2020
    assert fy2020.value is None
    assert fy2020.validation_status == "invalid"
    with Session(db) as session:
        types = set(
            session.scalars(
                select(ValidationResult.validation_type).where(ValidationResult.cik == INDUSTRIAL)
            )
        )
    assert {"raw_fact_structure", "mixed_currency", "subset_exceeds_total"} <= types


def test_reingest_is_idempotent(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES, INDUSTRIAL])
    before = (
        count(db, SecRawFact),
        count(db, NormalizedFact),
        count(db, SecFiling),
        count(db, CompanyIdentifier),
        count(db, SecSourceDocument),
    )
    again = make_pipeline(db).ingest_companies([DEVICES, INDUSTRIAL], force=True)
    assert again.counters.raw_facts_inserted == 0
    assert again.counters.normalized_facts_created == 0
    after = (
        count(db, SecRawFact),
        count(db, NormalizedFact),
        count(db, SecFiling),
        count(db, CompanyIdentifier),
        count(db, SecSourceDocument),
    )
    assert after == before


def test_incremental_run_skips_unchanged_companies(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    transport = FixtureTransport()
    summary = make_pipeline(db, transport).ingest_companies([DEVICES])
    assert summary.status == "succeeded"
    assert summary.companies[0].facts == "up_to_date"
    assert [str(r.url) for r in transport.requests] == [
        f"https://data.sec.gov/submissions/CIK{DEVICES}.json"
    ]


def test_unchanged_companyfacts_hash_skips_reprocessing(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    summary = make_pipeline(db).ingest_companies(
        [DEVICES], run_type="facts_refresh", refresh_metadata=False, facts_policy="always"
    )
    assert summary.companies[0].facts == "unchanged"
    assert summary.counters.normalized_facts_created == 0


def test_stale_facts_are_refreshed(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with Session(db) as session, session.begin():
        session.execute(
            update(Company)
            .where(Company.cik == DEVICES)
            .values(facts_retrieved_at=datetime.now(UTC) - timedelta(days=30))
        )
    transport = FixtureTransport()
    summary = make_pipeline(db, transport).ingest_companies([DEVICES])
    assert summary.companies[0].facts in {"unchanged", "ingested"}
    assert len(transport.requests) == 2


def test_metadata_failure_fails_the_company_and_run(db: Engine) -> None:
    routes = fixture_routes()
    routes[f"https://data.sec.gov/submissions/CIK{DEVICES}.json"] = b"{not json"
    summary = make_pipeline(db, FixtureTransport(routes)).ingest_companies([DEVICES])
    assert summary.status == "failed"
    assert summary.companies[0].metadata == "failed"
    assert summary.counters.companies_failed == 1
    assert count(db, Company) == 0
    with Session(db) as session:
        run = session.get_one(IngestionRun, summary.run_id)
        assert run.status == "failed"
        assert run.error_summary and "SecInvalidResponseError" in run.error_summary


def test_unknown_cik_fails_with_404(db: Engine) -> None:
    summary = make_pipeline(db).ingest_companies(["0000000042"])
    assert summary.status == "failed"
    assert "404" in (summary.error_summary or "")


def test_mixed_success_and_failure_is_partial(db: Engine) -> None:
    summary = make_pipeline(db).ingest_companies([DEVICES, "0000000042"])
    assert summary.status == "partial"
    assert summary.counters.companies_failed == 1


def test_facts_failure_after_metadata_rolls_back_company_facts(db: Engine) -> None:
    routes = fixture_routes()
    routes[f"https://data.sec.gov/api/xbrl/companyfacts/CIK{DEVICES}.json"] = json.dumps(
        {"cik": "123", "facts": {}}
    ).encode()  # wrong CIK: parse error
    summary = make_pipeline(db, FixtureTransport(routes)).ingest_companies([DEVICES])
    assert summary.status == "partial"
    assert summary.companies[0].facts == "failed"
    assert count(db, SecRawFact) == 0
    assert count(db, NormalizedFact) == 0
    assert count(db, Company) == 1


def test_server_errors_are_retried_then_recorded(db: Engine) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(503)

    pipeline = make_pipeline(db, httpx.MockTransport(handler), sec_max_retries=2)
    summary = pipeline.ingest_companies([DEVICES])
    assert summary.status == "failed"
    assert len(calls) == 3
    assert summary.counters.api_requests == 3


def test_reprocess_uses_stored_raw_facts_without_network(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    with Session(db) as session, session.begin():
        session.execute(text("DELETE FROM normalized_facts"))
    transport = FixtureTransport()
    summary = make_pipeline(db, transport).reprocess([DEVICES])
    assert summary.status == "succeeded"
    assert transport.requests == []
    assert summary.counters.normalized_facts_created > 0
    assert normalized(db, DEVICES, "revenue", "FY", "annual", 2024).value == Decimal("421500000")


def test_reprocess_all_companies_skips_those_without_facts(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES, SHELL])
    summary = make_pipeline(db).reprocess()
    # The shell company never had companyfacts retrieved, so there is nothing to re-normalize.
    assert {c.cik for c in summary.companies} == {DEVICES}
    assert summary.status == "succeeded"


def test_ticker_map_refresh_and_resolution(db: Engine) -> None:
    pipeline = make_pipeline(db)
    summary = pipeline.refresh_ticker_map()
    assert summary.status == "succeeded"
    assert summary.counters.records_skipped == 1
    assert pipeline.resolve_ticker("fxdv") == DEVICES
    with pytest.raises(TickerResolutionError, match="not in the stored SEC ticker map"):
        pipeline.resolve_ticker("NOPE")


def test_ambiguous_ticker_is_refused(db: Engine) -> None:
    routes = fixture_routes()
    doc = json.loads(routes["https://www.sec.gov/files/company_tickers_exchange.json"])
    doc["data"].append([int(INDUSTRIAL), "Fixture Industrial Corp.", "FXDV", "NYSE"])
    routes["https://www.sec.gov/files/company_tickers_exchange.json"] = json.dumps(doc).encode()
    pipeline = make_pipeline(db, FixtureTransport(routes))
    pipeline.refresh_ticker_map()
    with pytest.raises(TickerResolutionError, match="several CIKs"):
        pipeline.resolve_ticker("FXDV")


def test_identifier_history_tracks_ticker_and_name_changes(db: Engine) -> None:
    make_pipeline(db).ingest_companies([DEVICES])
    routes = fixture_routes()
    url = f"https://data.sec.gov/submissions/CIK{DEVICES}.json"
    doc = json.loads(routes[url])
    doc["tickers"] = ["FXDN"]
    doc["name"] = "Fixture Devices Holdings (SYNTHETIC)"
    routes[url] = json.dumps(doc).encode()
    make_pipeline(db, FixtureTransport(routes)).ingest_companies([DEVICES])
    with Session(db) as session:
        rows = session.scalars(
            select(CompanyIdentifier).where(
                CompanyIdentifier.cik == DEVICES,
                CompanyIdentifier.source == "sec_submissions",
            )
        ).all()
        current = {(r.identifier_type, r.value) for r in rows if r.is_current}
        retired = {(r.identifier_type, r.value) for r in rows if not r.is_current}
        assert ("ticker", "FXDN") in current
        assert ("ticker", "FXDV") in retired
        assert ("name", "Fixture Devices Holdings (SYNTHETIC)") in current
        assert session.get_one(Company, DEVICES).tickers == ["FXDN"]


def test_abandoned_running_runs_are_closed(db: Engine) -> None:
    stale = insert_run(
        db, status="running", started_at=datetime.now(UTC) - timedelta(hours=7), completed_at=None
    )
    make_pipeline(db).ingest_companies([DEVICES])
    with Session(db) as session:
        run = session.get_one(IngestionRun, stale)
        assert run.status == "failed"
        assert run.error_summary and "did not complete" in run.error_summary


def test_disabled_source_refuses_to_run(db: Engine) -> None:
    with Session(db) as session, session.begin():
        session.execute(text("UPDATE data_sources SET enabled = false WHERE code = 'sec_edgar'"))
    with pytest.raises(SecConfigurationError, match="disabled"):
        make_pipeline(db).ingest_companies([DEVICES])
    assert count(db, IngestionRun) == 0
