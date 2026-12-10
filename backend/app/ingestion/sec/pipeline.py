"""SEC EDGAR ingestion pipeline: orchestration, run tracking and incremental updates.

Workflow per company (docs/SEC_INGESTION.md §6):

1. submissions  -> company profile, identifier history, filings      (one transaction)
2. companyfacts -> source document, concepts, filings, raw facts,
                   normalized facts and lineage                      (one transaction)
3. validation results and company status                             (one transaction)

A failure in step 2 leaves step 1 committed and marks the company ``partial``; a failure in
step 1 skips step 2 and marks it ``failed``. The run is ``succeeded`` only when every company
succeeded, ``failed`` when none produced anything, and ``partial`` otherwise.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.version import APP_VERSION
from app.ingestion.sec import repository as repo
from app.ingestion.sec.client import (
    SecClient,
    SecDocument,
    company_tickers_exchange_url,
    companyfacts_url,
    submissions_page_url,
    submissions_url,
)
from app.ingestion.sec.errors import SecConfigurationError, SecError, SecNotFoundError
from app.ingestion.sec.parsers import (
    ParsedSubmissions,
    normalize_cik,
    parse_company_tickers_exchange,
    parse_companyfacts,
    parse_filing_columns,
    parse_submissions,
)
from app.models import (
    Company,
    DataSource,
    IngestionRun,
    SecFiling,
    SecRawFact,
    SecTickerMapEntry,
)
from app.reference.sec_mappings import NORMALIZATION_VERSION
from app.transforms.sec_normalization import normalize_company
from app.validation.sec_rules import (
    ValidationRecord,
    validate_companyfacts,
    validate_normalization,
    validate_submissions,
)

logger = logging.getLogger("app.ingestion.sec.pipeline")

SOURCE_CODE = "sec_edgar"
ABANDONED_RUN_AFTER = timedelta(hours=6)
MAX_ERROR_SUMMARY = 2000
# Forms whose arrival can change company facts.
FACT_BEARING_FORMS = ("10-K", "10-Q", "20-F", "40-F", "10-KT", "10-QT")

CompanyStatus = Literal["succeeded", "partial", "failed"]
FactsPolicy = Literal["skip", "if_changed", "always"]


class TickerResolutionError(SecError):
    """A ticker could not be resolved to exactly one CIK."""


@dataclass
class RunCounters:
    companies_processed: int = 0
    companies_failed: int = 0
    filings_processed: int = 0
    raw_facts_retrieved: int = 0
    raw_facts_inserted: int = 0
    normalized_facts_created: int = 0
    records_skipped: int = 0
    validation_warnings: int = 0
    validation_failures: int = 0
    api_requests: int = 0
    records_failed: int = 0
    reference_records: int = 0  # ticker-map rows

    @property
    def records_processed(self) -> int:
        return self.filings_processed + self.raw_facts_retrieved + self.reference_records


@dataclass
class CompanyOutcome:
    cik: str
    status: CompanyStatus = "succeeded"
    metadata: str = "not_requested"  # refreshed | failed | not_requested
    facts: str = "not_requested"  # ingested | unchanged | up_to_date | unavailable | failed | ...
    normalized_facts: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "cik": self.cik,
            "status": self.status,
            "metadata": self.metadata,
            "facts": self.facts,
            "normalized_facts": self.normalized_facts,
            "errors": self.errors,
        }


@dataclass
class RunSummary:
    run_id: int
    run_type: str
    status: str
    counters: RunCounters
    companies: list[CompanyOutcome]
    duration_seconds: float
    error_summary: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "run_type": self.run_type,
            "status": self.status,
            "duration_seconds": round(self.duration_seconds, 3),
            "counters": {
                **self.counters.__dict__,
                "records_processed": self.counters.records_processed,
            },
            "companies": [c.as_dict() for c in self.companies],
            "error_summary": self.error_summary,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def _summarize_error(exc: BaseException) -> str:
    logger.warning(
        "sec step failed",
        exc_info=exc,
        extra={"fields": {"event": "sec_step_failed", "error_class": type(exc).__name__}},
    )
    return f"{type(exc).__name__}: {exc}"[:500]


class SecPipeline:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        client: SecClient | None = None,
        *,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._sessions = session_factory
        self._settings = settings
        self._client = client
        self._clock = clock

    # ------------------------------------------------------------------ public jobs

    def ingest_companies(
        self,
        ciks: Sequence[str],
        *,
        run_type: str = "company_ingest",
        refresh_metadata: bool = True,
        facts_policy: FactsPolicy = "if_changed",
        force: bool = False,
        all_filing_pages: bool = False,
        requested_tickers: dict[str, str] | None = None,
    ) -> RunSummary:
        client = self._require_client()
        normalized = [normalize_cik(c) for c in ciks]
        parameters = {
            "ciks": normalized,
            "refresh_metadata": refresh_metadata,
            "facts_policy": facts_policy,
            "force": force,
            "all_filing_pages": all_filing_pages,
        }

        def work(run_id: int, counters: RunCounters) -> list[CompanyOutcome]:
            outcomes = []
            for cik in normalized:
                outcome = self._ingest_company(
                    client,
                    run_id,
                    counters,
                    cik,
                    refresh_metadata=refresh_metadata,
                    facts_policy="always" if force else facts_policy,
                    force=force,
                    all_filing_pages=all_filing_pages,
                    requested_ticker=(requested_tickers or {}).get(cik),
                )
                outcomes.append(outcome)
            return outcomes

        return self._run(run_type, parameters, work, client)

    def reprocess(self, ciks: Sequence[str] | None = None) -> RunSummary:
        """Re-normalize stored raw facts with the current mapping version (no network)."""
        with self._sessions() as session:
            if ciks:
                targets = [normalize_cik(c) for c in ciks]
            else:
                targets = list(
                    session.scalars(
                        select(Company.cik).where(Company.facts_retrieved_at.is_not(None))
                    )
                )

        def work(run_id: int, counters: RunCounters) -> list[CompanyOutcome]:
            outcomes = []
            for cik in targets:
                outcome = CompanyOutcome(cik=cik, facts="reprocessed")
                try:
                    with self._sessions.begin() as session:
                        company = session.get(Company, cik)
                        if company is None or not repo.has_raw_facts(session, cik):
                            raise LookupError(f"No stored raw facts for CIK {cik}.")
                        records = self._normalize(session, company, run_id, counters, outcome)
                        self._record(session, run_id, counters, records)
                except Exception as exc:  # each company is isolated
                    outcome.status = "failed"
                    outcome.facts = "failed"
                    outcome.errors.append(_summarize_error(exc))
                self._finish_company(run_id, counters, outcome)
                outcomes.append(outcome)
            return outcomes

        return self._run(
            "reprocess",
            {"ciks": targets, "normalization_version": NORMALIZATION_VERSION},
            work,
            None,
        )

    def refresh_ticker_map(self) -> RunSummary:
        client = self._require_client()

        def work(run_id: int, counters: RunCounters) -> list[CompanyOutcome]:
            document = client.get_json(company_tickers_exchange_url())
            records, rejected = parse_company_tickers_exchange(document.data)
            with self._sessions.begin() as session:
                doc_id = repo.store_document(
                    session, document, "company_tickers_exchange", None, run_id
                )
                repo.upsert_ticker_map(session, records, doc_id, self._clock())
                warnings, failures = repo.record_validations(
                    session,
                    run_id,
                    [
                        ValidationRecord(
                            "ticker_map_structure",
                            "warning" if rejected else "passed",
                            rejected,
                            f"{len(records)} ticker mapping(s) stored; {rejected} row(s) rejected.",
                            subject_type="source_document",
                        )
                    ],
                )
            counters.validation_warnings += warnings
            counters.validation_failures += failures
            counters.reference_records += len(records) + rejected
            counters.records_skipped += rejected
            return []

        return self._run("ticker_map_refresh", {}, work, client)

    # ------------------------------------------------------------------ ticker resolution

    def resolve_ticker(self, ticker: str) -> str:
        symbol = ticker.strip().upper()
        with self._sessions() as session:
            ciks = set(
                session.scalars(
                    select(SecTickerMapEntry.cik).where(
                        SecTickerMapEntry.ticker == symbol, SecTickerMapEntry.is_current.is_(True)
                    )
                )
            )
            if not ciks:
                ciks = set(
                    session.scalars(select(Company.cik).where(Company.tickers.contains([symbol])))
                )
        if len(ciks) == 1:
            return ciks.pop()
        if not ciks:
            raise TickerResolutionError(
                f"Ticker {symbol} is not in the stored SEC ticker map. Run "
                "'python -m app.cli sec refresh-tickers' first, or ingest by CIK."
            )
        raise TickerResolutionError(
            f"Ticker {symbol} maps to several CIKs ({', '.join(sorted(ciks))}); ingest by CIK."
        )

    # ------------------------------------------------------------------ run lifecycle

    def _require_client(self) -> SecClient:
        if self._client is None:
            raise SecConfigurationError("This job needs an SEC client (SEC_USER_AGENT).")
        return self._client

    def _run(
        self,
        run_type: str,
        parameters: dict[str, Any],
        work: Callable[[int, RunCounters], list[CompanyOutcome]],
        client: SecClient | None,
    ) -> RunSummary:
        started = time.perf_counter()
        requests_before = client.request_count if client else 0
        run_id = self._start_run(run_type, parameters)
        counters = RunCounters()
        outcomes: list[CompanyOutcome] = []
        error: str | None = None
        try:
            outcomes = work(run_id, counters)
        except Exception as exc:
            error = _summarize_error(exc)
            logger.exception(
                "sec run failed", extra={"fields": {"event": "sec_run_failed", "run_id": run_id}}
            )
        counters.api_requests = (client.request_count - requests_before) if client else 0
        status = self._run_status(outcomes, error, run_type)
        errors = [f"{o.cik}: {e}" for o in outcomes for e in o.errors]
        if error:
            errors.insert(0, error)
        summary_text = "; ".join(errors)[:MAX_ERROR_SUMMARY] or None
        self._complete_run(run_id, status, counters, outcomes, summary_text)
        duration = time.perf_counter() - started
        logger.info(
            "sec run completed",
            extra={
                "fields": {
                    "event": "sec_run_completed",
                    "run_id": run_id,
                    "run_type": run_type,
                    "status": status,
                    "duration_seconds": round(duration, 3),
                    "api_requests": counters.api_requests,
                }
            },
        )
        return RunSummary(run_id, run_type, status, counters, outcomes, duration, summary_text)

    @staticmethod
    def _run_status(outcomes: list[CompanyOutcome], error: str | None, run_type: str) -> str:
        if error is not None:
            return "partial" if any(o.status != "failed" for o in outcomes) else "failed"
        if run_type == "ticker_map_refresh":
            return "succeeded"
        if not outcomes:
            return "succeeded"
        statuses = {o.status for o in outcomes}
        if statuses == {"succeeded"}:
            return "succeeded"
        if statuses == {"failed"}:
            return "failed"
        return "partial"

    def _start_run(self, run_type: str, parameters: dict[str, Any]) -> int:
        with self._sessions.begin() as session:
            source = session.scalars(
                select(DataSource).where(DataSource.code == SOURCE_CODE)
            ).first()
            if source is None:
                raise SecConfigurationError(
                    "The sec_edgar data source is not registered; run 'alembic upgrade head'."
                )
            if not source.enabled:
                raise SecConfigurationError("The sec_edgar data source is disabled.")
            self._close_abandoned_runs(session, source.id)
            run = IngestionRun(
                data_source_id=source.id,
                status="running",
                started_at=self._clock(),
                run_type=run_type,
                execution_metadata={
                    "trigger": "cli",
                    "app_version": APP_VERSION,
                    "normalization_version": NORMALIZATION_VERSION,
                    "parameters": parameters,
                },
            )
            session.add(run)
            session.flush()
            return run.id

    def _close_abandoned_runs(self, session: Session, source_id: int) -> None:
        cutoff = self._clock() - ABANDONED_RUN_AFTER
        session.execute(
            update(IngestionRun)
            .where(
                IngestionRun.data_source_id == source_id,
                IngestionRun.status == "running",
                IngestionRun.started_at < cutoff,
            )
            .values(
                status="failed",
                completed_at=self._clock(),
                error_summary="Run did not complete: the process exited before finishing.",
            )
        )

    def _complete_run(
        self,
        run_id: int,
        status: str,
        counters: RunCounters,
        outcomes: list[CompanyOutcome],
        error_summary: str | None,
    ) -> None:
        with self._sessions.begin() as session:
            run = session.get_one(IngestionRun, run_id)
            run.status = status
            run.completed_at = max(self._clock(), run.started_at)
            run.records_processed = counters.records_processed
            run.records_failed = min(counters.records_failed, counters.records_processed)
            run.error_summary = error_summary
            for name in (
                "companies_processed",
                "companies_failed",
                "filings_processed",
                "raw_facts_retrieved",
                "raw_facts_inserted",
                "normalized_facts_created",
                "records_skipped",
                "validation_warnings",
                "validation_failures",
                "api_requests",
            ):
                setattr(run, name, getattr(counters, name))
            metadata = dict(run.execution_metadata)
            metadata["companies"] = [o.as_dict() for o in outcomes[:200]]
            run.execution_metadata = json.loads(json.dumps(metadata, default=str))

    # ------------------------------------------------------------------ per company

    def _ingest_company(
        self,
        client: SecClient,
        run_id: int,
        counters: RunCounters,
        cik: str,
        *,
        refresh_metadata: bool,
        facts_policy: FactsPolicy,
        force: bool,
        all_filing_pages: bool,
        requested_ticker: str | None,
    ) -> CompanyOutcome:
        outcome = CompanyOutcome(cik=cik)
        new_fact_filings = 0
        if refresh_metadata:
            try:
                new_fact_filings = self._refresh_metadata(
                    client, run_id, counters, cik, all_filing_pages, requested_ticker
                )
                outcome.metadata = "refreshed"
            except Exception as exc:
                outcome.metadata = "failed"
                outcome.status = "failed"
                outcome.errors.append(_summarize_error(exc))
                self._finish_company(run_id, counters, outcome)
                return outcome

        with self._sessions() as session:
            company = session.get(Company, cik)
            registered = company is not None
            needs_facts, reason = self._needs_facts(company, facts_policy, new_fact_filings)
        if not registered:
            outcome.status = "failed"
            outcome.facts = "skipped"
            outcome.errors.append(
                "Company metadata has never been retrieved; run a metadata refresh first."
            )
        elif needs_facts:
            try:
                outcome.facts = self._refresh_facts(client, run_id, counters, cik, force, outcome)
            except SecNotFoundError:
                outcome.facts = "unavailable"
                outcome.status = "partial"
                outcome.errors.append(
                    "SEC has no companyfacts (XBRL financial data) for this CIK (HTTP 404)."
                )
            except Exception as exc:
                outcome.facts = "failed"
                outcome.status = "partial" if outcome.metadata == "refreshed" else "failed"
                outcome.errors.append(_summarize_error(exc))
        else:
            outcome.facts = reason
        self._finish_company(run_id, counters, outcome)
        return outcome

    def _needs_facts(
        self, company: Company | None, policy: FactsPolicy, new_fact_filings: int
    ) -> tuple[bool, str]:
        if policy == "skip" or company is None:
            return False, "not_requested"
        if policy == "always":
            return True, ""
        if company.facts_retrieved_at is None or company.last_ingestion_status != "succeeded":
            return True, ""
        if new_fact_filings:
            return True, ""
        if company.normalization_version != NORMALIZATION_VERSION:
            return True, ""
        age = self._clock() - company.facts_retrieved_at
        if age > timedelta(days=self._settings.sec_facts_max_age_days):
            return True, ""
        return False, "up_to_date"

    def _refresh_metadata(
        self,
        client: SecClient,
        run_id: int,
        counters: RunCounters,
        cik: str,
        all_filing_pages: bool,
        requested_ticker: str | None,
    ) -> int:
        document = client.get_json(submissions_url(cik))
        parsed = parse_submissions(document.data, cik)
        pages: list[tuple[SecDocument, int]] = []
        if all_filing_pages:
            for name in parsed.additional_pages:
                page = client.get_json(submissions_page_url(name))
                filings, rejected = parse_filing_columns(page.data)
                parsed.filings.extend(filings)
                parsed.rejected_filings += rejected
                pages.append((page, len(filings)))
        with self._sessions.begin() as session:
            repo.upsert_company(session, parsed.profile, document.retrieved_at)
            repo.store_document(session, document, "submissions", cik, run_id)
            for page, _ in pages:
                repo.store_document(session, page, "submissions_page", cik, run_id)
            created = repo.upsert_filings(session, cik, parsed.filings, run_id)
            new_fact_filings = self._count_new_fact_filings(session, cik, parsed, created)
            latest = max((f.filing_date for f in parsed.filings), default=None)
            company = session.get_one(Company, cik)
            if latest and (
                company.latest_filing_date is None or latest > company.latest_filing_date
            ):
                company.latest_filing_date = latest
            self._record(
                session,
                run_id,
                counters,
                validate_submissions(parsed, requested_ticker=requested_ticker),
            )
        counters.filings_processed += len(parsed.filings) + parsed.rejected_filings
        counters.records_failed += parsed.rejected_filings
        return new_fact_filings

    @staticmethod
    def _count_new_fact_filings(
        session: Session, cik: str, parsed: ParsedSubmissions, created: int
    ) -> int:
        if not created:
            return 0
        accessions = [
            f.accession_number
            for f in parsed.filings
            if f.form.removesuffix("/A") in FACT_BEARING_FORMS
        ]
        if not accessions:
            return 0
        # Filings first seen in this transaction have no raw facts yet.
        return int(
            session.scalar(
                select(SecFiling.id)
                .where(
                    SecFiling.cik == cik,
                    SecFiling.accession_number.in_(accessions),
                    ~SecFiling.id.in_(select(SecRawFact.filing_id).where(SecRawFact.cik == cik)),
                )
                .limit(1)
            )
            is not None
        )

    def _refresh_facts(
        self,
        client: SecClient,
        run_id: int,
        counters: RunCounters,
        cik: str,
        force: bool,
        outcome: CompanyOutcome,
    ) -> str:
        document = client.get_json(companyfacts_url(cik))
        with self._sessions.begin() as session:
            company = session.get_one(Company, cik)
            unchanged = (
                not force
                and company.facts_sha256 == document.sha256
                and company.normalization_version == NORMALIZATION_VERSION
            )
            doc_id = repo.store_document(session, document, "companyfacts", cik, run_id)
            company.facts_retrieved_at = document.retrieved_at
            if unchanged:
                return "unchanged"

            parsed = parse_companyfacts(document.data, cik)
            known = set(repo.filing_ids(session, cik))
            repo.upsert_concepts(session, parsed.concepts)
            accession_ids = repo.ensure_filings_for_facts(session, cik, parsed.facts, run_id)
            inserted = repo.insert_raw_facts(session, parsed.facts, accession_ids, doc_id, run_id)
            company.facts_sha256 = document.sha256
            company.reporting_taxonomies = parsed.taxonomies
            records = validate_companyfacts(parsed, known)
            retrieved = len(parsed.facts) + len(parsed.rejected) + parsed.duplicates
            counters.raw_facts_retrieved += retrieved
            counters.raw_facts_inserted += inserted
            counters.records_skipped += parsed.duplicates + (len(parsed.facts) - inserted)
            counters.records_failed += len(parsed.rejected)
            if parsed.rejected:
                outcome.status = "partial"
                outcome.errors.append(
                    f"{len(parsed.rejected)} fact(s) could not be stored in typed form."
                )
            records += self._normalize(session, company, run_id, counters, outcome)
            self._record(session, run_id, counters, records)
        return "ingested"

    def _normalize(
        self,
        session: Session,
        company: Company,
        run_id: int,
        counters: RunCounters,
        outcome: CompanyOutcome,
    ) -> list[ValidationRecord]:
        facts = repo.load_fact_inputs(session, company.cik)
        result = normalize_company(facts, company.fiscal_year_end)
        created, total = repo.replace_normalized_facts(
            session, company.cik, result.observations, NORMALIZATION_VERSION, run_id
        )
        counters.normalized_facts_created += created
        outcome.normalized_facts = total
        company.normalization_version = NORMALIZATION_VERSION
        company.latest_period_end = max(
            (o.period_end for o in result.observations), default=company.latest_period_end
        )
        return validate_normalization(company.cik, result)

    @staticmethod
    def _record(
        session: Session, run_id: int, counters: RunCounters, records: Iterable[ValidationRecord]
    ) -> None:
        warnings, failures = repo.record_validations(session, run_id, records)
        counters.validation_warnings += warnings
        counters.validation_failures += failures

    def _finish_company(self, run_id: int, counters: RunCounters, outcome: CompanyOutcome) -> None:
        counters.companies_processed += 1
        if outcome.status == "failed":
            counters.companies_failed += 1
        logger.info(
            "sec company processed",
            extra={"fields": {"event": "sec_company", "run_id": run_id, **outcome.as_dict()}},
        )
        with self._sessions.begin() as session:
            company = session.get(Company, outcome.cik)
            if company is None:
                return
            company.last_ingestion_run_id = run_id
            company.last_ingestion_status = outcome.status
            if outcome.status == "succeeded":
                company.last_successful_ingestion_at = self._clock()
