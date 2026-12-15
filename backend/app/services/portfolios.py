"""Portfolio CRUD, the ledger, holdings and performance.

Every write that touches the ledger replays the whole ledger with the change applied first, so a
back-dated sale, or voiding the buy a later sale depends on, is refused before it is stored.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import (
    ConflictError,
    InvalidRequestError,
    LedgerConflictError,
    NotFoundError,
)
from app.market_data.provider import normalize_symbol
from app.models import Portfolio, PortfolioTransaction, Security
from app.portfolio.accounting import (
    CostBasisMethod,
    LedgerEntry,
    LedgerError,
    PriceSeries,
    performance,
    replay,
    value_holdings,
)
from app.reports.policy import ExportPolicy
from app.schemas.market import PriceSourceRef
from app.schemas.portfolios import (
    BenchmarkOut,
    ClosedPositionOut,
    HoldingOut,
    Holdings,
    HoldingsTotals,
    PerformancePoint,
    PortfolioIn,
    PortfolioList,
    PortfolioOut,
    PortfolioPatch,
    PortfolioWarning,
    TransactionIn,
    TransactionList,
    TransactionOut,
    VoidRequest,
)
from app.schemas.portfolios import Performance as PerformanceOut
from app.services.market import ValuationPrices, valuation_prices

OWNER_NOTE = (
    "FinSight has no accounts yet. Portfolios belong to the single local owner and are served "
    "only in a development or test environment."
)
DEMO_NOTE = (
    "FinSight has no accounts yet, so this deployment serves only demo portfolios, read-only. "
    "They hold invented DEMO-* securities with synthetic prices, not market data."
)
BENCHMARK_NOTE = (
    "An ETF's adjusted close is used as a total-return proxy for its index. The fund's fees "
    "make it trail the index slightly; index levels themselves are licensed separately."
)
METHODOLOGY = (
    "Daily valuation at the latest unadjusted close on or before each day, one price source per "
    "security; time-weighted return chain-linked with deposits and withdrawals at the start of "
    "the day; XIRR from deposits, withdrawals and the ending value "
    "(docs/FINANCIAL_METHODOLOGY.md §4)."
)
MONEY = Decimal("0.000001")
RATIO = Decimal("0.0000000001")
QUANTITY = Decimal("0.00000001")


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY)


def _money_or_none(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(MONEY)


def _ratio(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(RATIO)


def _method(value: str) -> CostBasisMethod:
    return "average_cost" if value == "average_cost" else "fifo"


def _today() -> date:
    return datetime.now(UTC).date()


# ---------------------------------------------------------------------------- securities


def _symbol(value: str) -> str:
    try:
        return normalize_symbol(value)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None


def _get_or_create_security(session: Session, symbol: str) -> Security:
    normalized = _symbol(symbol)
    security = session.scalars(select(Security).where(Security.symbol == normalized)).first()
    if security is None:
        # Recorded with no currency, name or prices: nothing is assumed about it.
        security = Security(symbol=normalized, security_type="other")
        session.add(security)
        session.flush()
    return security


# ---------------------------------------------------------------------------- portfolios


def _portfolio(session: Session, portfolio_id: int) -> Portfolio:
    portfolio = session.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise NotFoundError(f"No portfolio {portfolio_id}.")
    return portfolio


def _portfolio_out(session: Session, portfolio: Portfolio) -> PortfolioOut:
    count, first = session.execute(
        select(func.count(), func.min(PortfolioTransaction.trade_date)).where(
            PortfolioTransaction.portfolio_id == portfolio.id,
            PortfolioTransaction.voided_at.is_(None),
        )
    ).one()
    benchmark = (
        session.get(Security, portfolio.benchmark_security_id)
        if portfolio.benchmark_security_id
        else None
    )
    return PortfolioOut(
        id=portfolio.id,
        name=portfolio.name,
        description=portfolio.description,
        base_currency=portfolio.base_currency,
        cost_basis_method=portfolio.cost_basis_method,
        benchmark_symbol=benchmark.symbol if benchmark else None,
        is_demo=portfolio.is_demo,
        transaction_count=count,
        first_trade_date=first,
        created_at=portfolio.created_at,
        updated_at=portfolio.updated_at,
    )


def list_portfolios(
    session: Session, *, demo_only: bool = False, read_only: bool = False
) -> PortfolioList:
    query = select(Portfolio).order_by(func.lower(Portfolio.name))
    if demo_only:
        query = query.where(Portfolio.is_demo.is_(True))
    portfolios = session.scalars(query).all()
    return PortfolioList(
        items=[
            _portfolio_out(session, p).model_copy(update={"read_only": read_only})
            for p in portfolios
        ],
        owner_note=DEMO_NOTE if demo_only else OWNER_NOTE,
        read_only=read_only,
    )


def withhold_raw_prices(result: Holdings, policy: ExportPolicy) -> Holdings:
    """What a shared deployment may show of a demo portfolio's holdings: the same export rule
    as reports. A raw price from a source whose licence forbids redistribution is left out;
    the market value and returns derived from it stay, with the source named."""
    withheld: list[str] = []
    rows: list[HoldingOut] = []
    for row in result.holdings:
        source = policy.use(row.price_source.code) if row.price_source else None
        if row.price is not None and source is not None and not source.raw_values_allowed:
            withheld.append(row.symbol)
            row = row.model_copy(update={"price": None})
        rows.append(row)
    if not withheld:
        return result
    warning = PortfolioWarning(
        code="prices_withheld",
        message=f"Raw prices for {', '.join(withheld)} are not shown here: their source's "
        "licence does not allow redistribution. Values derived from them are shown.",
    )
    return result.model_copy(update={"holdings": rows, "warnings": [*result.warnings, warning]})


def get_portfolio(session: Session, portfolio_id: int) -> PortfolioOut:
    return _portfolio_out(session, _portfolio(session, portfolio_id))


def _name_taken(session: Session, name: str, exclude_id: int | None = None) -> bool:
    query = select(Portfolio.id).where(func.lower(Portfolio.name) == name.lower())
    if exclude_id is not None:
        query = query.where(Portfolio.id != exclude_id)
    return session.scalars(query).first() is not None


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise ConflictError("A portfolio with this name already exists.") from None


def create_portfolio(session: Session, body: PortfolioIn) -> PortfolioOut:
    name = body.name.strip()
    if not name:
        raise InvalidRequestError("The name cannot be blank.")
    if _name_taken(session, name):
        raise ConflictError(f"A portfolio named {name!r} already exists.")
    portfolio = Portfolio(
        name=name,
        description=(body.description or "").strip() or None,
        cost_basis_method=body.cost_basis_method,
        benchmark_security_id=(
            _get_or_create_security(session, body.benchmark_symbol).id
            if body.benchmark_symbol
            else None
        ),
    )
    session.add(portfolio)
    _commit(session)
    session.refresh(portfolio)
    return _portfolio_out(session, portfolio)


def update_portfolio(session: Session, portfolio_id: int, body: PortfolioPatch) -> PortfolioOut:
    portfolio = _portfolio(session, portfolio_id)
    fields = body.model_fields_set
    if "name" in fields and body.name is not None:
        name = body.name.strip()
        if not name:
            raise InvalidRequestError("The name cannot be blank.")
        if _name_taken(session, name, portfolio.id):
            raise ConflictError(f"A portfolio named {name!r} already exists.")
        portfolio.name = name
    if "description" in fields:
        portfolio.description = (body.description or "").strip() or None
    if "cost_basis_method" in fields and body.cost_basis_method is not None:
        portfolio.cost_basis_method = body.cost_basis_method
    if "benchmark_symbol" in fields:
        portfolio.benchmark_security_id = (
            _get_or_create_security(session, body.benchmark_symbol).id
            if body.benchmark_symbol
            else None
        )
    _commit(session)
    session.refresh(portfolio)
    return _portfolio_out(session, portfolio)


def delete_portfolio(session: Session, portfolio_id: int) -> None:
    session.delete(_portfolio(session, portfolio_id))
    session.commit()


# ---------------------------------------------------------------------------- ledger


def _cash_effect(txn: PortfolioTransaction) -> Decimal:
    fees = txn.fees
    if txn.txn_type == "buy":
        return -((txn.quantity or 0) * (txn.price or 0) + fees)
    if txn.txn_type == "sell":
        return (txn.quantity or 0) * (txn.price or 0) - fees
    if txn.txn_type in ("deposit", "dividend"):
        return txn.amount or Decimal(0)
    if txn.txn_type in ("withdrawal", "fee"):
        return -(txn.amount or Decimal(0))
    return Decimal(0)


def _rows(
    session: Session, portfolio_id: int, *, include_voided: bool
) -> list[tuple[PortfolioTransaction, str | None]]:
    query = (
        select(PortfolioTransaction, Security.symbol)
        .outerjoin(Security, Security.id == PortfolioTransaction.security_id)
        .where(PortfolioTransaction.portfolio_id == portfolio_id)
        .order_by(PortfolioTransaction.trade_date, PortfolioTransaction.id)
    )
    if not include_voided:
        query = query.where(PortfolioTransaction.voided_at.is_(None))
    return [(row[0], row[1]) for row in session.execute(query)]


def _entry(txn: PortfolioTransaction, symbol: str | None) -> LedgerEntry:
    return LedgerEntry(
        id=txn.id,
        txn_type=txn.txn_type,
        trade_date=txn.trade_date,
        symbol=symbol,
        quantity=txn.quantity,
        price=txn.price,
        fees=txn.fees,
        amount=txn.amount,
        split_ratio=txn.split_ratio,
    )


def _ledger(session: Session, portfolio_id: int) -> list[LedgerEntry]:
    return [_entry(t, s) for t, s in _rows(session, portfolio_id, include_voided=False)]


def _transaction_out(txn: PortfolioTransaction, symbol: str | None) -> TransactionOut:
    return TransactionOut(
        id=txn.id,
        txn_type=txn.txn_type,
        trade_date=txn.trade_date,
        symbol=symbol,
        quantity=txn.quantity,
        price=txn.price,
        fees=txn.fees,
        amount=txn.amount,
        split_ratio=txn.split_ratio,
        currency=txn.currency,
        cash_effect=_money(_cash_effect(txn)),
        note=txn.note,
        voided_at=txn.voided_at,
        void_reason=txn.void_reason,
        created_at=txn.created_at,
    )


def list_transactions(
    session: Session, portfolio_id: int, *, include_voided: bool
) -> TransactionList:
    _portfolio(session, portfolio_id)
    return TransactionList(
        items=[
            _transaction_out(t, s)
            for t, s in _rows(session, portfolio_id, include_voided=include_voided)
        ]
    )


def _check_ledger(entries: list[LedgerEntry], method: str) -> None:
    try:
        replay(entries, _method(method))
    except LedgerError as exc:
        raise LedgerConflictError(str(exc)) from None


def add_transaction(session: Session, portfolio_id: int, body: TransactionIn) -> TransactionOut:
    portfolio = _portfolio(session, portfolio_id)
    if body.trade_date > _today():
        raise InvalidRequestError("The trade date is in the future.")
    security = _get_or_create_security(session, body.symbol) if body.symbol else None
    txn = PortfolioTransaction(
        portfolio_id=portfolio.id,
        txn_type=body.txn_type,
        trade_date=body.trade_date,
        security_id=security.id if security else None,
        quantity=body.quantity,
        price=body.price,
        fees=body.fees,
        amount=body.amount,
        split_ratio=body.split_ratio,
        currency=portfolio.base_currency,
        note=(body.note or "").strip() or None,
    )
    session.add(txn)
    session.flush()  # assigns the id, so same-day ordering matches what will be stored
    _check_ledger(_ledger(session, portfolio.id), portfolio.cost_basis_method)
    portfolio.updated_at = datetime.now(UTC)
    session.commit()
    session.refresh(txn)
    return _transaction_out(txn, security.symbol if security else None)


def void_transaction(
    session: Session, portfolio_id: int, transaction_id: int, body: VoidRequest
) -> TransactionOut:
    portfolio = _portfolio(session, portfolio_id)
    txn = session.get(PortfolioTransaction, transaction_id)
    if txn is None or txn.portfolio_id != portfolio.id:
        raise NotFoundError(f"No transaction {transaction_id} in portfolio {portfolio_id}.")
    if txn.voided_at is not None:
        raise ConflictError("This transaction is already voided.")
    remaining = [e for e in _ledger(session, portfolio.id) if e.id != txn.id]
    _check_ledger(remaining, portfolio.cost_basis_method)
    txn.voided_at = datetime.now(UTC)
    txn.void_reason = body.reason.strip()
    portfolio.updated_at = datetime.now(UTC)
    session.commit()
    security = session.get(Security, txn.security_id) if txn.security_id else None
    return _transaction_out(txn, security.symbol if security else None)


# ---------------------------------------------------------------------------- valuation


def _prices(
    session: Session,
    entries: list[LedgerEntry],
    extra_security_ids: list[int],
    *,
    latest_on_or_before: date | None = None,
) -> tuple[dict[str, ValuationPrices], dict[str, Security]]:
    symbols = sorted({e.symbol for e in entries if e.symbol})
    securities = {
        s.symbol: s for s in session.scalars(select(Security).where(Security.symbol.in_(symbols)))
    }
    ids = [s.id for s in securities.values()] + extra_security_ids
    by_id = valuation_prices(session, ids, latest_on_or_before=latest_on_or_before)
    prices = {symbol: by_id[s.id] for symbol, s in securities.items() if s.id in by_id}
    return prices, securities


def _usable_series(
    prices: dict[str, ValuationPrices], base_currency: str, warnings: list[PortfolioWarning]
) -> dict[str, PriceSeries]:
    usable: dict[str, PriceSeries] = {}
    for symbol, found in sorted(prices.items()):
        if found.currency != base_currency:
            warnings.append(
                PortfolioWarning(
                    code="currency_mismatch",
                    symbol=symbol,
                    message=f"{symbol} is priced in {found.currency}, not {base_currency}. "
                    "FinSight does not convert currencies, so it is left unvalued.",
                )
            )
            continue
        usable[symbol] = found.series
    return usable


def holdings(session: Session, portfolio_id: int, as_of: date | None) -> Holdings:
    portfolio = _portfolio(session, portfolio_id)
    day = as_of or _today()
    entries = _ledger(session, portfolio.id)
    method = _method(portfolio.cost_basis_method)
    try:
        state = replay(entries, method, through=day)
    except LedgerError as exc:
        raise LedgerConflictError(str(exc)) from None
    warnings: list[PortfolioWarning] = []
    # A valuation on one day reads one price per security: fetch only that one.
    prices, securities = _prices(session, entries, [], latest_on_or_before=day)
    usable = _usable_series(prices, portfolio.base_currency, warnings)
    valuation = value_holdings(state, usable, day)
    denominator = valuation.total_value
    out: list[HoldingOut] = []
    user_provided: list[str] = []
    for holding in valuation.holdings:
        found = prices.get(holding.symbol)
        source = found.source if found and holding.price is not None else None
        if source is not None and source.user_provided:
            user_provided.append(holding.symbol)
        if holding.price is None and not any(
            w.code == "currency_mismatch" and w.symbol == holding.symbol for w in warnings
        ):
            warnings.append(
                PortfolioWarning(
                    code="unpriced_position",
                    symbol=holding.symbol,
                    message=f"No price for {holding.symbol} on or before {day.isoformat()}. "
                    "It is excluded from market value and totals; import its prices.",
                )
            )
        if holding.price_stale and holding.price is not None:
            warnings.append(
                PortfolioWarning(
                    code="stale_price",
                    symbol=holding.symbol,
                    message=f"The latest price for {holding.symbol} is from "
                    f"{holding.price.price_date.isoformat()}, more than 7 days before "
                    f"{day.isoformat()}.",
                )
            )
        weight = (
            holding.market_value / denominator
            if holding.market_value is not None and denominator > 0
            else None
        )
        security = securities.get(holding.symbol)
        out.append(
            HoldingOut(
                symbol=holding.symbol,
                name=security.name if security else None,
                quantity=holding.quantity.quantize(QUANTITY),
                cost_basis=_money(holding.cost_basis),
                average_cost=_money(holding.average_cost),
                price=holding.price.close if holding.price else None,
                price_date=holding.price.price_date if holding.price else None,
                price_source=source,
                price_stale=holding.price_stale,
                market_value=_money_or_none(holding.market_value),
                unrealized_pnl=_money_or_none(holding.unrealized_pnl),
                unrealized_return=_ratio(holding.unrealized_return),
                weight=_ratio(weight),
                realized_pnl=_money(holding.realized_pnl),
                dividends=_money(holding.dividends),
            )
        )
    if user_provided:
        warnings.append(
            PortfolioWarning(
                code="user_provided_prices",
                message="Valued with user-provided prices (CSV import) for "
                f"{', '.join(user_provided)}. FinSight has not verified them.",
            )
        )
    if valuation.negative_cash_since is not None:
        warnings.append(
            PortfolioWarning(
                code="negative_cash",
                message=f"Cash went below zero on {valuation.negative_cash_since.isoformat()}. "
                "Record the deposits that paid for purchases; performance is not computed "
                "until then.",
            )
        )
    return Holdings(
        portfolio_id=portfolio.id,
        as_of=day,
        base_currency=portfolio.base_currency,
        cost_basis_method=method,
        holdings=out,
        closed_positions=[
            ClosedPositionOut(
                symbol=p.symbol,
                realized_pnl=_money(p.realized_pnl),
                dividends=_money(p.dividends),
            )
            for p in valuation.closed
        ],
        totals=HoldingsTotals(
            cash=_money(valuation.cash),
            market_value=_money(valuation.market_value),
            total_value=_money(valuation.total_value),
            cost_basis=_money(valuation.cost_basis),
            unrealized_pnl=_money(valuation.unrealized_pnl),
            realized_pnl=_money(valuation.realized_pnl),
            dividends=_money(valuation.dividends),
            fees=_money(valuation.fees),
            deposits=_money(valuation.deposits),
            withdrawals=_money(valuation.withdrawals),
            unpriced_positions=len(valuation.unpriced),
        ),
        warnings=warnings,
    )


def _default_end(entries: list[LedgerEntry], prices: dict[str, PriceSeries]) -> date:
    """The latest day every security still held has a price for (never before the last
    transaction, never after today)."""
    last_txn = max(e.trade_date for e in entries)
    try:
        state = replay(entries, "fifo")
    except LedgerError:
        return last_txn
    held = [s for s, p in state.positions.items() if p.quantity != 0]
    latest = [prices[s].points[-1].price_date for s in held if s in prices and prices[s].points]
    end = min(latest) if latest and len(latest) == len(held) else last_txn
    return min(max(end, last_txn), _today())


def portfolio_performance(session: Session, portfolio_id: int, end: date | None) -> PerformanceOut:
    portfolio = _portfolio(session, portfolio_id)
    entries = _ledger(session, portfolio.id)
    method = _method(portfolio.cost_basis_method)
    benchmark_security = (
        session.get(Security, portfolio.benchmark_security_id)
        if portfolio.benchmark_security_id
        else None
    )
    extra = [benchmark_security.id] if benchmark_security else []
    prices, _ = _prices(session, entries, extra)
    series = _usable_series(prices, portfolio.base_currency, [])
    benchmark_prices = (
        valuation_prices(session, [benchmark_security.id]).get(benchmark_security.id)
        if benchmark_security
        else None
    )
    empty = PerformanceOut(
        portfolio_id=portfolio.id,
        status="unavailable",
        reason="no_transactions",
        detail="The ledger has no transactions.",
        start=None,
        end=None,
        twr=None,
        twr_annualized=None,
        xirr=None,
        xirr_note=None,
        end_value=None,
        net_external_flows=None,
        benchmark=None,
        benchmark_reason=None,
        stale_price_days=0,
        points=[],
        price_sources=[],
        methodology=METHODOLOGY,
    )
    if not entries:
        return empty
    day = end or _default_end(entries, series)
    try:
        result = performance(
            entries,
            method,
            series,
            day,
            benchmark_prices.series if benchmark_prices else None,
        )
    except LedgerError as exc:
        return empty.model_copy(update={"reason": "ledger_error", "detail": str(exc)})
    sources: dict[str, PriceSourceRef] = {}
    for found in prices.values():
        sources[found.source.code] = found.source
    benchmark = None
    if benchmark_security is not None:
        benchmark = BenchmarkOut(
            symbol=benchmark_security.symbol,
            basis=result.benchmark_basis,
            total_return=_ratio(result.benchmark_return),
            source=benchmark_prices.source if benchmark_prices else None,
            note=BENCHMARK_NOTE,
        )
    benchmark_reason = result.benchmark_reason
    if benchmark_security is not None and benchmark_prices is None:
        benchmark_reason = f"No prices are stored for the benchmark {benchmark_security.symbol}."
    return PerformanceOut(
        portfolio_id=portfolio.id,
        status=result.status,
        reason=result.reason,
        detail=result.detail,
        start=result.start,
        end=result.end,
        twr=_ratio(result.twr),
        twr_annualized=_ratio(result.twr_annualized),
        xirr=_ratio(result.xirr),
        xirr_note=result.xirr_reason,
        end_value=_money_or_none(result.end_value),
        net_external_flows=_money_or_none(result.net_external_flows),
        benchmark=benchmark,
        benchmark_reason=benchmark_reason if result.status == "available" else None,
        stale_price_days=result.stale_price_days,
        points=[
            PerformancePoint(
                date=p.day,
                value=_money(p.value),
                net_flow=_money(p.net_flow),
                cumulative_return=_ratio(p.cumulative_return) or Decimal(0),
                benchmark_cumulative_return=_ratio(p.benchmark_cumulative_return),
            )
            for p in result.points
        ],
        price_sources=sorted(sources.values(), key=lambda s: s.code),
        methodology=METHODOLOGY,
    )
