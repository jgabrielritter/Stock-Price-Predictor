"""Securities, price coverage and the one-source-per-security rule."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import BigInteger, case, column, func, select, true, tuple_, values
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import InvalidRequestError, NotFoundError, PriceFileRejectedError
from app.market_data import csv_prices
from app.market_data.errors import PriceFileError
from app.market_data.pipeline import PricePipeline
from app.market_data.provider import normalize_symbol
from app.models import DataSource, MarketPrice, Security
from app.portfolio.accounting import PricePoint, PriceSeries
from app.schemas.market import (
    FindingOut,
    PriceCoverage,
    PriceHistory,
    PriceImportRequest,
    PriceImportResult,
    PriceRow,
    PriceSourceRef,
    SecurityList,
    SecurityOut,
)


def source_ref(source: DataSource) -> PriceSourceRef:
    config: dict[str, Any] = source.configuration
    return PriceSourceRef(
        code=source.code,
        source_name=source.source_name,
        user_provided=bool(config.get("user_provided", False)),
        attribution=config.get("attribution"),
        adjustment_basis=config.get("adjustment_basis"),
    )


@dataclass(frozen=True)
class _Coverage:
    source: DataSource
    coverage: PriceCoverage
    currency: str  # of the latest price


def _coverage(session: Session, security_ids: list[int] | None) -> dict[int, list[_Coverage]]:
    """Coverage per security and source, with each latest close, in one query."""
    grouped = select(
        MarketPrice.security_id,
        MarketPrice.data_source_id,
        func.count().label("prices"),
        func.min(MarketPrice.price_date).label("first"),
        func.max(MarketPrice.price_date).label("last"),
        func.sum(case((MarketPrice.validation_status == "warning", 1), else_=0)).label("warnings"),
    ).group_by(MarketPrice.security_id, MarketPrice.data_source_id)
    if security_ids is not None:
        grouped = grouped.where(MarketPrice.security_id.in_(security_ids))
    g = grouped.subquery()
    latest = MarketPrice.__table__.alias("latest")
    query = select(
        g.c.security_id,
        g.c.data_source_id,
        g.c.prices,
        g.c.first,
        g.c.last,
        g.c.warnings,
        latest.c.close,
        latest.c.currency,
    ).join(
        latest,
        (latest.c.security_id == g.c.security_id)
        & (latest.c.data_source_id == g.c.data_source_id)
        & (latest.c.price_date == g.c.last),
    )
    sources = {s.id: s for s in session.scalars(select(DataSource))}
    result: dict[int, list[_Coverage]] = {}
    for security_id, source_id, count, first, last, warnings, close, currency in session.execute(
        query
    ):
        source = sources[source_id]
        result.setdefault(security_id, []).append(
            _Coverage(
                source,
                PriceCoverage(
                    source=source_ref(source),
                    prices=count,
                    first_date=first,
                    last_date=last,
                    latest_close=close,
                    warnings=int(warnings or 0),
                ),
                currency,
            )
        )
    for items in result.values():
        items.sort(key=lambda c: c.source.id)
    return result


def _valuation_source(items: list[_Coverage]) -> DataSource | None:
    """The source with the most recent price; ties go to the earlier-registered source."""
    if not items:
        return None
    return min(items, key=lambda c: (-c.coverage.last_date.toordinal(), c.source.id)).source


def list_securities(session: Session) -> SecurityList:
    coverage = _coverage(session, None)
    securities = session.scalars(select(Security).order_by(Security.symbol)).all()
    items = []
    for security in securities:
        found = coverage.get(security.id, [])
        chosen = _valuation_source(found)
        items.append(
            SecurityOut(
                symbol=security.symbol,
                name=security.name,
                exchange=security.exchange,
                currency=security.currency,
                security_type=security.security_type,
                coverage=[c.coverage for c in found],
                valuation_source=chosen.code if chosen else None,
            )
        )
    return SecurityList(items=items)


def _security(session: Session, symbol: str) -> Security:
    try:
        normalized = normalize_symbol(symbol)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None
    security = session.scalars(select(Security).where(Security.symbol == normalized)).first()
    if security is None:
        raise NotFoundError(f"No security {normalized} is recorded.")
    return security


def price_history(
    session: Session, symbol: str, source_code: str | None, start: date | None, end: date | None
) -> PriceHistory:
    security = _security(session, symbol)
    found = _coverage(session, [security.id]).get(security.id, [])
    if not found:
        raise NotFoundError(f"No prices are stored for {security.symbol}.")
    chosen = _valuation_source(found)
    if source_code is None and chosen is not None:
        source = chosen
    else:
        match = [c.source for c in found if c.source.code == source_code]
        if not match:
            raise NotFoundError(f"No prices for {security.symbol} from source {source_code}.")
        source = match[0]
    query = select(MarketPrice).where(
        MarketPrice.security_id == security.id, MarketPrice.data_source_id == source.id
    )
    if start is not None:
        query = query.where(MarketPrice.price_date >= start)
    if end is not None:
        query = query.where(MarketPrice.price_date <= end)
    rows = session.scalars(query.order_by(MarketPrice.price_date)).all()
    currency = security.currency or (rows[0].currency if rows else "")
    return PriceHistory(
        symbol=security.symbol,
        currency=currency,
        source=source_ref(source),
        available_sources=[c.source.code for c in found],
        prices=[
            PriceRow(
                date=row.price_date,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                adj_close=row.adj_close,
                volume=row.volume,
                validation_status=row.validation_status,
            )
            for row in rows
        ],
    )


@dataclass(frozen=True)
class ValuationPrices:
    source: PriceSourceRef
    series: PriceSeries
    currency: str


def valuation_prices(
    session: Session,
    security_ids: list[int],
    *,
    latest_on_or_before: date | None = None,
) -> dict[int, ValuationPrices]:
    """One price series per security, from its valuation source only, in one query.

    With ``latest_on_or_before`` each series holds only the latest price on or before that
    day (empty if there is none), which is all a valuation on that day reads.
    """
    if not security_ids:
        return {}
    chosen: dict[int, _Coverage] = {}
    for security_id, items in _coverage(session, security_ids).items():
        source = _valuation_source(items)
        if source is not None:
            chosen[security_id] = next(c for c in items if c.source.id == source.id)
    if not chosen:
        return {}
    pairs = [(security_id, c.source.id) for security_id, c in chosen.items()]
    if latest_on_or_before is None:
        query = (
            select(
                MarketPrice.security_id,
                MarketPrice.price_date,
                MarketPrice.close,
                MarketPrice.adj_close,
            )
            .where(tuple_(MarketPrice.security_id, MarketPrice.data_source_id).in_(pairs))
            .order_by(MarketPrice.security_id, MarketPrice.price_date)
        )
    else:
        # One backward primary-key probe per security instead of sorting every stored price.
        keys = values(
            column("security_id", BigInteger), column("source_id", BigInteger), name="keys"
        ).data(pairs)
        latest = (
            select(MarketPrice.price_date, MarketPrice.close, MarketPrice.adj_close)
            .where(
                MarketPrice.security_id == keys.c.security_id,
                MarketPrice.data_source_id == keys.c.source_id,
                MarketPrice.price_date <= latest_on_or_before,
            )
            .order_by(MarketPrice.price_date.desc())
            .limit(1)
            .lateral("latest")
        )
        query = select(
            keys.c.security_id, latest.c.price_date, latest.c.close, latest.c.adj_close
        ).join_from(keys, latest, true())
    points: dict[int, list[PricePoint]] = {security_id: [] for security_id in chosen}
    for security_id, price_date, close, adj_close in session.execute(query):
        points[security_id].append(PricePoint(price_date, close, adj_close))
    return {
        security_id: ValuationPrices(
            source=source_ref(c.source),
            series=PriceSeries(points[security_id]),
            currency=c.currency,
        )
        for security_id, c in chosen.items()
    }


def import_csv(factory: sessionmaker[Session], request: PriceImportRequest) -> PriceImportResult:
    content = request.csv.encode("utf-8")
    try:
        frame = csv_prices.parse_price_csv(
            content,
            csv_prices.CsvImportRequest(
                symbol=request.symbol,
                currency=request.currency,
                name=request.name,
                exchange=request.exchange,
                security_type=request.security_type,
            ),
        )
    except PriceFileError as exc:
        raise PriceFileRejectedError(
            f"{len(exc.problems)} problem(s) found; nothing was stored.", exc.problems
        ) from None
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None
    summary = PricePipeline(factory).import_prices(
        csv_prices.CsvPriceProvider(frame),
        frame.symbol,
        run_type="price_import",
        trigger="api",
        parameters={
            "file_name": (request.file_name or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1] or None,
            "file_sha256": hashlib.sha256(content).hexdigest(),
            "file_bytes": len(content),
            "currency": frame.currency,
        },
        security_type=request.security_type,
    )
    return PriceImportResult(
        run_id=summary.run_id,
        status=summary.status,
        source=summary.source,
        symbol=summary.symbol,
        rows_received=summary.rows_received,
        rows_stored=summary.rows_stored,
        rows_inserted=summary.rows_inserted,
        rows_updated=summary.rows_updated,
        rows_unchanged=summary.rows_unchanged,
        rows_excluded=summary.rows_excluded,
        first_date=summary.first_date,
        last_date=summary.last_date,
        validation_warnings=summary.validation_warnings,
        validation_failures=summary.validation_failures,
        error_summary=summary.error_summary,
        findings=[FindingOut(**f) for f in summary.findings],
    )
