"""Run-tracked price imports.

Every import or refresh is an ``ingestion_runs`` row for the price source, with counters,
validation results and the outcome, exactly like an SEC ingestion run:

* ``succeeded``: every row passed the hard checks (warnings allowed).
* ``partial``: some rows were excluded by a hard check; the rest were stored.
* ``failed``: the provider failed, nothing usable came back, or storing failed. A provider
  failure never leaves an empty frame behind as if it were data.

Rows are keyed by (security, date, source). Re-importing a date from the same source replaces
that row (a corrected file, or a provider's re-adjusted ``adj_close``); rows from other sources
are never touched.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.version import APP_VERSION
from app.market_data.errors import MarketDataConfigurationError, MarketDataError
from app.market_data.provider import MarketDataProvider, PriceBar, PriceFrame, normalize_symbol
from app.market_data.validation import ValidationOutcome, validate_bars
from app.models import (
    CorporateAction,
    DataSource,
    IngestionRun,
    MarketPrice,
    Security,
    ValidationResult,
)

ABANDONED_RUN_AFTER = timedelta(hours=2)
DEFAULT_REFRESH_DAYS = 365
_PRICE_FIELDS = ("open", "high", "low", "close", "adj_close", "volume", "currency")


@dataclass
class PriceRunSummary:
    run_id: int
    run_type: str
    source: str
    symbol: str
    status: str
    rows_received: int = 0
    rows_stored: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_unchanged: int = 0
    rows_excluded: int = 0
    first_date: date | None = None
    last_date: date | None = None
    validation_warnings: int = 0
    validation_failures: int = 0
    api_requests: int = 0
    error_summary: str | None = None
    findings: list[dict[str, Any]] = field(default_factory=list)
    duration_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        data = dict(self.__dict__)
        data["first_date"] = self.first_date.isoformat() if self.first_date else None
        data["last_date"] = self.last_date.isoformat() if self.last_date else None
        data["duration_seconds"] = round(self.duration_seconds, 3)
        return data


def _now() -> datetime:
    return datetime.now(UTC)


class PricePipeline:
    def __init__(
        self, sessions: sessionmaker[Session], *, clock: Callable[[], datetime] = _now
    ) -> None:
        self._sessions = sessions
        self._clock = clock

    # ------------------------------------------------------------------ entry points

    def import_prices(
        self,
        provider: MarketDataProvider,
        symbol: str,
        *,
        run_type: str,
        start: date | None = None,
        end: date | None = None,
        trigger: str = "cli",
        parameters: dict[str, Any] | None = None,
        security_type: str | None = None,
    ) -> PriceRunSummary:
        symbol = normalize_symbol(symbol)
        began = time.monotonic()
        run_id = self._start_run(
            provider.source_code,
            run_type,
            trigger,
            {
                "symbol": symbol,
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
                **(parameters or {}),
            },
        )
        summary = PriceRunSummary(
            run_id=run_id,
            run_type=run_type,
            source=provider.source_code,
            symbol=symbol,
            status="running",
        )
        try:
            frame = provider.daily_prices(symbol, start, end)
        except MarketDataError as exc:
            summary.status = "failed"
            summary.error_summary = str(exc)[:2000]
        else:
            try:
                self._store(run_id, provider.source_code, frame, summary, security_type)
            except MarketDataError as exc:
                summary.status = "failed"
                summary.error_summary = str(exc)[:2000]
            except Exception as exc:
                summary.status = "failed"
                summary.error_summary = (
                    f"Storing prices failed ({type(exc).__name__}); nothing from this run was "
                    "stored."
                )
                summary.api_requests = int(getattr(provider, "requests_made", 0))
                summary.duration_seconds = time.monotonic() - began
                self._complete_run(summary)
                raise
        summary.api_requests = int(getattr(provider, "requests_made", 0))
        summary.duration_seconds = time.monotonic() - began
        self._complete_run(summary)
        return summary

    def default_refresh_start(self, symbol: str, source_code: str) -> date:
        """Refresh re-fetches the whole stored range so a provider's re-adjusted ``adj_close``
        replaces every stored day, not only the new ones (one adjustment basis per source)."""
        with self._sessions() as session:
            earliest = session.scalar(
                select(func.min(MarketPrice.price_date))
                .join(Security, Security.id == MarketPrice.security_id)
                .join(DataSource, DataSource.id == MarketPrice.data_source_id)
                .where(Security.symbol == normalize_symbol(symbol), DataSource.code == source_code)
            )
        return earliest or (self._clock().date() - timedelta(days=DEFAULT_REFRESH_DAYS))

    # ------------------------------------------------------------------ storage

    def _store(
        self,
        run_id: int,
        source_code: str,
        frame: PriceFrame,
        summary: PriceRunSummary,
        security_type: str | None,
    ) -> None:
        summary.rows_received = len(frame.bars)
        retrieved_at = self._clock()
        with self._sessions.begin() as session:
            source_id = session.scalars(
                select(DataSource.id).where(DataSource.code == source_code)
            ).one()
            security = self._upsert_security(session, frame, security_type)
            first = frame.bars[0].price_date if frame.bars else None
            previous = self._previous_bar(session, security.id, source_id, first)
            split_dates = frozenset(
                session.scalars(
                    select(CorporateAction.ex_date).where(
                        CorporateAction.security_id == security.id,
                        CorporateAction.data_source_id == source_id,
                        CorporateAction.action_type == "split",
                    )
                ).all()
            )
            outcome = validate_bars(
                frame.bars,
                as_of=retrieved_at.date(),
                previous=previous,
                known_split_dates=split_dates,
            )
            self._write_prices(session, run_id, source_id, security.id, frame, outcome, summary)
            self._write_actions(session, run_id, source_id, security.id, outcome, retrieved_at)
            for finding in outcome.findings:
                session.add(
                    ValidationResult(
                        ingestion_run_id=run_id,
                        validation_type=finding.validation_type,
                        status=finding.status,
                        affected_records=finding.affected_records,
                        message=finding.message,
                        details={"symbol": frame.symbol, **finding.details},
                        subject_type=finding.subject_type,
                        security_id=security.id,
                    )
                )
            summary.findings = [
                {
                    "validation_type": f.validation_type,
                    "status": f.status,
                    "message": f.message,
                    "affected_records": f.affected_records,
                }
                for f in outcome.findings
            ]
            summary.rows_excluded = len(outcome.excluded)
            summary.rows_stored = len(outcome.accepted)
            summary.validation_warnings = outcome.warnings
            summary.validation_failures = outcome.failures
            if outcome.accepted:
                summary.first_date = outcome.accepted[0][0].price_date
                summary.last_date = outcome.accepted[-1][0].price_date
            if not frame.bars:
                summary.status = "succeeded"
            elif not outcome.accepted:
                summary.status = "failed"
                summary.error_summary = "Every price row failed a hard check; nothing was stored."
            elif outcome.excluded:
                summary.status = "partial"
                summary.error_summary = (
                    f"{len(outcome.excluded)} of {len(frame.bars)} price rows failed a hard "
                    "check and were not stored."
                )
            else:
                summary.status = "succeeded"
            metadata_extra = {
                "weekdays_without_price": outcome.weekdays_without_price,
                "security_id": security.id,
            }
            run = session.get_one(IngestionRun, run_id)
            metadata = dict(run.execution_metadata)
            metadata.update(metadata_extra)
            run.execution_metadata = metadata

    def _upsert_security(
        self, session: Session, frame: PriceFrame, security_type: str | None
    ) -> Security:
        security = session.scalars(
            select(Security).where(Security.symbol == frame.symbol).with_for_update()
        ).first()
        if security is None:
            security = Security(
                symbol=frame.symbol,
                name=frame.name,
                exchange=frame.exchange,
                currency=frame.currency,
                security_type=security_type or frame.security_type or "other",
            )
            session.add(security)
            session.flush()
            return security
        if security.currency is not None and security.currency != frame.currency:
            raise MarketDataConfigurationError(
                f"{frame.symbol} is recorded in {security.currency}, but these prices are in "
                f"{frame.currency}. FinSight does not mix currencies for one security."
            )
        security.currency = frame.currency
        if security.name is None and frame.name:
            security.name = frame.name
        if security.exchange is None and frame.exchange:
            security.exchange = frame.exchange
        chosen_type = security_type or frame.security_type
        if chosen_type and security.security_type == "other":
            security.security_type = chosen_type
        return security

    @staticmethod
    def _previous_bar(
        session: Session, security_id: int, source_id: int, before: date | None
    ) -> PriceBar | None:
        if before is None:
            return None
        row = session.scalars(
            select(MarketPrice)
            .where(
                MarketPrice.security_id == security_id,
                MarketPrice.data_source_id == source_id,
                MarketPrice.price_date < before,
            )
            .order_by(MarketPrice.price_date.desc())
            .limit(1)
        ).first()
        if row is None:
            return None
        return PriceBar(price_date=row.price_date, close=row.close)

    @staticmethod
    def _write_prices(
        session: Session,
        run_id: int,
        source_id: int,
        security_id: int,
        frame: PriceFrame,
        outcome: ValidationOutcome,
        summary: PriceRunSummary,
    ) -> None:
        if not outcome.accepted:
            return
        dates = [bar.price_date for bar, _ in outcome.accepted]
        existing = {
            row.price_date: row
            for row in session.scalars(
                select(MarketPrice).where(
                    MarketPrice.security_id == security_id,
                    MarketPrice.data_source_id == source_id,
                    MarketPrice.price_date.between(min(dates), max(dates)),
                )
            )
        }
        retrieved_at = datetime.now(UTC)
        for bar, status in outcome.accepted:
            values: dict[str, Any] = {
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "adj_close": bar.adj_close,
                "volume": bar.volume,
                "currency": frame.currency,
            }
            row = existing.get(bar.price_date)
            if row is None:
                session.add(
                    MarketPrice(
                        security_id=security_id,
                        price_date=bar.price_date,
                        data_source_id=source_id,
                        validation_status=status,
                        ingestion_run_id=run_id,
                        retrieved_at=retrieved_at,
                        **values,
                    )
                )
                summary.rows_inserted += 1
                continue
            changed = any(getattr(row, name) != values[name] for name in _PRICE_FIELDS)
            if changed or row.validation_status != status:
                for name, value in values.items():
                    setattr(row, name, value)
                row.validation_status = status
                row.ingestion_run_id = run_id
                row.retrieved_at = retrieved_at
                summary.rows_updated += 1
            else:
                summary.rows_unchanged += 1

    @staticmethod
    def _write_actions(
        session: Session,
        run_id: int,
        source_id: int,
        security_id: int,
        outcome: ValidationOutcome,
        retrieved_at: datetime,
    ) -> None:
        for bar, _ in outcome.accepted:
            for action_type, split_ratio, cash in (
                ("split", bar.split_ratio, None),
                ("cash_dividend", None, bar.dividend),
            ):
                if split_ratio is None and cash is None:
                    continue
                if split_ratio is not None and split_ratio == 1:
                    continue
                row = session.scalars(
                    select(CorporateAction).where(
                        CorporateAction.security_id == security_id,
                        CorporateAction.data_source_id == source_id,
                        CorporateAction.action_type == action_type,
                        CorporateAction.ex_date == bar.price_date,
                    )
                ).first()
                if row is None:
                    row = CorporateAction(
                        security_id=security_id,
                        data_source_id=source_id,
                        action_type=action_type,
                        ex_date=bar.price_date,
                    )
                    session.add(row)
                row.split_ratio = split_ratio
                row.cash_amount = cash
                row.ingestion_run_id = run_id
                row.retrieved_at = retrieved_at

    # ------------------------------------------------------------------ run bookkeeping

    def _start_run(
        self, source_code: str, run_type: str, trigger: str, parameters: dict[str, Any]
    ) -> int:
        with self._sessions.begin() as session:
            source = session.scalars(
                select(DataSource).where(DataSource.code == source_code)
            ).first()
            if source is None:
                raise MarketDataConfigurationError(
                    f"The {source_code} data source is not registered; run 'alembic upgrade head'."
                )
            if not source.enabled:
                raise MarketDataConfigurationError(f"The {source_code} data source is disabled.")
            session.execute(
                update(IngestionRun)
                .where(
                    IngestionRun.data_source_id == source.id,
                    IngestionRun.status == "running",
                    IngestionRun.started_at < self._clock() - ABANDONED_RUN_AFTER,
                )
                .values(
                    status="failed",
                    completed_at=self._clock(),
                    error_summary="Run did not complete: the process exited before finishing.",
                )
            )
            run = IngestionRun(
                data_source_id=source.id,
                status="running",
                started_at=self._clock(),
                run_type=run_type,
                execution_metadata={
                    "trigger": trigger,
                    "app_version": APP_VERSION,
                    "parameters": parameters,
                },
            )
            session.add(run)
            session.flush()
            return run.id

    def _complete_run(self, summary: PriceRunSummary) -> None:
        with self._sessions.begin() as session:
            run = session.get_one(IngestionRun, summary.run_id)
            run.status = summary.status
            run.completed_at = max(self._clock(), run.started_at)
            run.records_processed = summary.rows_received
            run.records_failed = min(summary.rows_excluded, summary.rows_received)
            run.records_skipped = 0
            run.validation_warnings = summary.validation_warnings
            run.validation_failures = summary.validation_failures
            run.api_requests = summary.api_requests
            run.error_summary = summary.error_summary
            metadata = dict(run.execution_metadata)
            metadata.update(
                {
                    "symbol": summary.symbol,
                    "rows_inserted": summary.rows_inserted,
                    "rows_updated": summary.rows_updated,
                    "rows_unchanged": summary.rows_unchanged,
                    "first_date": summary.first_date,
                    "last_date": summary.last_date,
                }
            )
            run.execution_metadata = json.loads(json.dumps(metadata, default=str))
