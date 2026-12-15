"""Portfolio accounting from the transaction ledger (docs/FINANCIAL_METHODOLOGY.md §4).

Pure functions over Decimals: no database, no clock, no floats. The service layer loads the
ledger and one price series per security and calls these.

Rules, in brief:

* The ledger is replayed in (trade_date, id) order. Voided transactions are not passed in.
* Cost basis is FIFO or average cost, per portfolio. Buy fees are added to the basis; sell
  fees reduce the proceeds. Realized P&L = net proceeds − relieved basis.
* A split multiplies the quantity by the ratio and leaves the total basis unchanged, so the
  per-unit basis is divided by the ratio.
* Dividends are cash income on the transaction date. Stand-alone fees reduce cash.
* Deposits and withdrawals are the only external cash flows.
* Selling more than is held, or splitting a position that is not held, is a ledger error:
  nothing is computed from a ledger with errors.
* Cash may go negative (purchases recorded without the deposit that paid for them). That is
  a warning, and performance is not computed, because returns on borrowed-looking money would
  be meaningless.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

ZERO = Decimal(0)
ONE = Decimal(1)
STALE_PRICE_DAYS = 7
# XIRR is an annual rate; over a few days it turns ordinary moves into absurd percentages.
XIRR_MIN_DAYS = 30

CostBasisMethod = Literal["fifo", "average_cost"]


@dataclass(frozen=True)
class LedgerEntry:
    id: int
    txn_type: str
    trade_date: date
    symbol: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    fees: Decimal = ZERO
    amount: Decimal | None = None
    split_ratio: Decimal | None = None


@dataclass(frozen=True)
class LedgerIssue:
    code: str
    message: str
    transaction_id: int | None = None
    trade_date: date | None = None
    symbol: str | None = None


class LedgerError(Exception):
    def __init__(self, issue: LedgerIssue) -> None:
        super().__init__(issue.message)
        self.issue = issue


@dataclass
class _Lot:
    quantity: Decimal
    cost: Decimal


@dataclass
class Position:
    symbol: str
    lots: list[_Lot] = field(default_factory=list)
    realized_pnl: Decimal = ZERO
    dividends: Decimal = ZERO
    fees: Decimal = ZERO

    @property
    def quantity(self) -> Decimal:
        return sum((lot.quantity for lot in self.lots), ZERO)

    @property
    def cost_basis(self) -> Decimal:
        return sum((lot.cost for lot in self.lots), ZERO)


@dataclass
class LedgerState:
    method: CostBasisMethod
    cash: Decimal = ZERO
    deposits: Decimal = ZERO
    withdrawals: Decimal = ZERO
    standalone_fees: Decimal = ZERO
    positions: dict[str, Position] = field(default_factory=dict)
    first_negative_cash: date | None = None
    lowest_cash: Decimal = ZERO

    def position(self, symbol: str) -> Position:
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol)
        return self.positions[symbol]

    @property
    def realized_pnl(self) -> Decimal:
        return sum((p.realized_pnl for p in self.positions.values()), ZERO)

    @property
    def dividends(self) -> Decimal:
        return sum((p.dividends for p in self.positions.values()), ZERO)

    @property
    def trading_fees(self) -> Decimal:
        return sum((p.fees for p in self.positions.values()), ZERO)

    def apply(self, entry: LedgerEntry) -> None:
        kind = entry.txn_type
        if kind == "deposit":
            amount = _required(entry.amount, entry)
            self.cash += amount
            self.deposits += amount
        elif kind == "withdrawal":
            amount = _required(entry.amount, entry)
            self.cash -= amount
            self.withdrawals += amount
        elif kind == "fee":
            amount = _required(entry.amount, entry)
            self.cash -= amount
            self.standalone_fees += amount
        elif kind == "dividend":
            amount = _required(entry.amount, entry)
            self.cash += amount
            self.position(_symbol(entry)).dividends += amount
        elif kind == "buy":
            self._buy(entry)
        elif kind == "sell":
            self._sell(entry)
        elif kind == "split":
            self._split(entry)
        else:
            raise LedgerError(
                LedgerIssue("unknown_type", f"Unknown transaction type {kind!r}.", entry.id)
            )
        if self.cash < ZERO and self.first_negative_cash is None:
            self.first_negative_cash = entry.trade_date
        self.lowest_cash = min(self.lowest_cash, self.cash)

    def _buy(self, entry: LedgerEntry) -> None:
        quantity = _required(entry.quantity, entry)
        price = _required(entry.price, entry)
        cost = quantity * price + entry.fees
        self.cash -= cost
        position = self.position(_symbol(entry))
        position.fees += entry.fees
        if self.method == "fifo" or not position.lots:
            position.lots.append(_Lot(quantity, cost))
        else:
            lot = position.lots[0]
            position.lots = [_Lot(lot.quantity + quantity, lot.cost + cost)]

    def _sell(self, entry: LedgerEntry) -> None:
        symbol = _symbol(entry)
        quantity = _required(entry.quantity, entry)
        price = _required(entry.price, entry)
        position = self.position(symbol)
        held = position.quantity
        if quantity > held:
            raise LedgerError(
                LedgerIssue(
                    "sell_exceeds_holding",
                    f"Selling {quantity} {symbol} on {entry.trade_date.isoformat()} but only "
                    f"{held} are held then.",
                    entry.id,
                    entry.trade_date,
                    symbol,
                )
            )
        proceeds = quantity * price - entry.fees
        relieved = ZERO
        remaining = quantity
        while remaining > ZERO:
            lot = position.lots[0]
            if lot.quantity <= remaining:
                relieved += lot.cost
                remaining -= lot.quantity
                position.lots.pop(0)
            else:
                portion = lot.cost * remaining / lot.quantity
                relieved += portion
                lot.cost -= portion
                lot.quantity -= remaining
                remaining = ZERO
        self.cash += proceeds
        position.fees += entry.fees
        position.realized_pnl += proceeds - relieved

    def _split(self, entry: LedgerEntry) -> None:
        symbol = _symbol(entry)
        ratio = _required(entry.split_ratio, entry)
        position = self.position(symbol)
        if position.quantity == ZERO:
            raise LedgerError(
                LedgerIssue(
                    "split_without_holding",
                    f"A split of {symbol} on {entry.trade_date.isoformat()} has no shares to "
                    "apply to.",
                    entry.id,
                    entry.trade_date,
                    symbol,
                )
            )
        for lot in position.lots:
            lot.quantity *= ratio


def _required(value: Decimal | None, entry: LedgerEntry) -> Decimal:
    if value is None:
        raise LedgerError(
            LedgerIssue("incomplete_transaction", "A required value is missing.", entry.id)
        )
    return value


def _symbol(entry: LedgerEntry) -> str:
    if entry.symbol is None:
        raise LedgerError(
            LedgerIssue("incomplete_transaction", "The security is missing.", entry.id)
        )
    return entry.symbol


def ordered(entries: Iterable[LedgerEntry]) -> list[LedgerEntry]:
    return sorted(entries, key=lambda e: (e.trade_date, e.id))


def replay(
    entries: Iterable[LedgerEntry], method: CostBasisMethod, *, through: date | None = None
) -> LedgerState:
    """Apply the ledger. Raises LedgerError at the first transaction that cannot apply."""
    state = LedgerState(method=method)
    for entry in ordered(entries):
        if through is not None and entry.trade_date > through:
            break
        state.apply(entry)
    return state


# ---------------------------------------------------------------------------- prices


@dataclass(frozen=True)
class PricePoint:
    price_date: date
    close: Decimal
    adj_close: Decimal | None = None


class PriceSeries:
    """One security's prices from one source, sorted by date."""

    def __init__(self, points: Sequence[PricePoint]) -> None:
        self.points = sorted(points, key=lambda p: p.price_date)
        self._dates = [p.price_date for p in self.points]

    def on_or_before(self, day: date) -> PricePoint | None:
        index = bisect_right(self._dates, day)
        return self.points[index - 1] if index else None

    def before(self, day: date) -> PricePoint | None:
        index = bisect_left(self._dates, day)
        return self.points[index - 1] if index else None

    @property
    def dates(self) -> list[date]:
        return list(self._dates)


# ---------------------------------------------------------------------------- holdings


@dataclass(frozen=True)
class Holding:
    symbol: str
    quantity: Decimal
    cost_basis: Decimal
    average_cost: Decimal
    price: PricePoint | None
    market_value: Decimal | None
    unrealized_pnl: Decimal | None
    unrealized_return: Decimal | None
    realized_pnl: Decimal
    dividends: Decimal
    price_stale: bool


@dataclass(frozen=True)
class Valuation:
    as_of: date
    holdings: list[Holding]
    closed: list[Position]
    cash: Decimal
    market_value: Decimal
    total_value: Decimal
    cost_basis: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    dividends: Decimal
    fees: Decimal
    deposits: Decimal
    withdrawals: Decimal
    unpriced: list[str]
    negative_cash_since: date | None


def value_holdings(state: LedgerState, prices: dict[str, PriceSeries], as_of: date) -> Valuation:
    holdings: list[Holding] = []
    closed: list[Position] = []
    unpriced: list[str] = []
    market_value = ZERO
    priced_basis = ZERO
    for symbol in sorted(state.positions):
        position = state.positions[symbol]
        quantity = position.quantity
        if quantity == ZERO:
            closed.append(position)
            continue
        basis = position.cost_basis
        series = prices.get(symbol)
        point = series.on_or_before(as_of) if series else None
        if point is None:
            unpriced.append(symbol)
            value = pnl = ret = None
        else:
            value = quantity * point.close
            pnl = value - basis
            ret = pnl / basis if basis != ZERO else None
            market_value += value
            priced_basis += basis
        holdings.append(
            Holding(
                symbol=symbol,
                quantity=quantity,
                cost_basis=basis,
                average_cost=basis / quantity,
                price=point,
                market_value=value,
                unrealized_pnl=pnl,
                unrealized_return=ret,
                realized_pnl=position.realized_pnl,
                dividends=position.dividends,
                price_stale=(
                    point is not None and (as_of - point.price_date).days > STALE_PRICE_DAYS
                ),
            )
        )
    return Valuation(
        as_of=as_of,
        holdings=holdings,
        closed=closed,
        cash=state.cash,
        market_value=market_value,
        total_value=state.cash + market_value,
        cost_basis=priced_basis,
        unrealized_pnl=market_value - priced_basis,
        realized_pnl=state.realized_pnl,
        dividends=state.dividends,
        fees=state.trading_fees + state.standalone_fees,
        deposits=state.deposits,
        withdrawals=state.withdrawals,
        unpriced=unpriced,
        negative_cash_since=state.first_negative_cash,
    )


# ---------------------------------------------------------------------------- performance


@dataclass(frozen=True)
class SeriesPoint:
    day: date
    value: Decimal
    net_flow: Decimal
    daily_return: Decimal
    cumulative_return: Decimal
    benchmark_cumulative_return: Decimal | None


@dataclass(frozen=True)
class Performance:
    status: Literal["available", "unavailable"]
    reason: str | None
    detail: str | None
    start: date | None = None
    end: date | None = None
    points: list[SeriesPoint] = field(default_factory=list)
    twr: Decimal | None = None
    twr_annualized: Decimal | None = None
    xirr: Decimal | None = None
    xirr_reason: str | None = None
    benchmark_return: Decimal | None = None
    benchmark_basis: Literal["adjusted_close", "close"] | None = None
    benchmark_reason: str | None = None
    stale_price_days: int = 0
    end_value: Decimal | None = None
    net_external_flows: Decimal | None = None


def _unavailable(reason: str, detail: str) -> Performance:
    return Performance(status="unavailable", reason=reason, detail=detail)


def valuation_dates(
    entries: Sequence[LedgerEntry], prices: dict[str, PriceSeries], end: date
) -> list[date]:
    ledger = ordered(entries)
    if not ledger:
        return []
    start = ledger[0].trade_date
    symbols = {e.symbol for e in ledger if e.symbol}
    days = {e.trade_date for e in ledger}
    for symbol in symbols:
        series = prices.get(symbol)
        if series:
            days.update(series.dates)
    return sorted(d for d in days if start <= d <= end)


def performance(
    entries: Sequence[LedgerEntry],
    method: CostBasisMethod,
    prices: dict[str, PriceSeries],
    end: date,
    benchmark: PriceSeries | None = None,
) -> Performance:
    """Daily time-weighted return, chain-linked, with external flows at the start of the day:
    r_t = V_t / (V_{t-1} + F_t) − 1. Valuation days are every transaction day and every day
    with a price for a security the portfolio has held, up to ``end``. Prices are carried
    forward from the latest earlier close."""
    ledger = ordered(entries)
    if not ledger:
        return _unavailable("no_transactions", "The ledger has no transactions.")
    days = valuation_dates(ledger, prices, end)
    if not days:
        return _unavailable("no_transactions", "No transactions on or before the end date.")

    state = LedgerState(method=method)
    index = 0
    previous_value = ZERO
    growth = ONE
    points: list[SeriesPoint] = []
    stale_days = 0
    flows: list[tuple[date, Decimal]] = []
    # Quantities change only on transaction days, so they are summed then, not every day.
    held: list[tuple[str, Decimal]] = []

    for day in days:
        net_flow = ZERO
        applied = index
        while index < len(ledger) and ledger[index].trade_date <= day:
            entry = ledger[index]
            state.apply(entry)  # LedgerError propagates: errors are checked by the caller
            if entry.txn_type == "deposit" and entry.amount is not None:
                net_flow += entry.amount
            elif entry.txn_type == "withdrawal" and entry.amount is not None:
                net_flow -= entry.amount
            index += 1
        if state.first_negative_cash is not None:
            return _unavailable(
                "negative_cash",
                f"Cash goes below zero on {state.first_negative_cash.isoformat()}. Record the "
                "deposits that paid for purchases; performance needs every external flow.",
            )
        if index != applied:
            held = [
                (symbol, quantity)
                for symbol, position in state.positions.items()
                if (quantity := position.quantity) != ZERO
            ]
        value = state.cash
        stale = False
        for symbol, quantity in held:
            series = prices.get(symbol)
            point = series.on_or_before(day) if series else None
            if point is None:
                return _unavailable(
                    "missing_price",
                    f"No price for {symbol} on or before {day.isoformat()}, while it is held. "
                    "Import prices that cover the whole holding period.",
                )
            if (day - point.price_date).days > STALE_PRICE_DAYS:
                stale = True
            value += quantity * point.close
        stale_days += int(stale)
        base = previous_value + net_flow
        if base == ZERO:
            if value != ZERO:
                return _unavailable(
                    "no_capital",
                    f"The portfolio has value on {day.isoformat()} without any capital paid "
                    "in. Record the deposit that funded it.",
                )
            daily = ZERO
        elif base < ZERO:
            return _unavailable(
                "negative_capital",
                f"Withdrawals exceed the portfolio value on {day.isoformat()}.",
            )
        else:
            daily = value / base - ONE
        growth *= ONE + daily
        if net_flow != ZERO:
            flows.append((day, net_flow))
        points.append(SeriesPoint(day, value, net_flow, daily, growth - ONE, None))
        previous_value = value

    start, last = points[0].day, points[-1].day
    twr = growth - ONE
    span = (last - start).days
    annualized = None
    if span >= 365 and growth > ZERO:
        annualized = growth ** (Decimal(365) / Decimal(span)) - ONE

    bench_points, bench_return, basis, bench_reason = _benchmark(points, benchmark)
    xirr, xirr_reason = _xirr(flows, last, points[-1].value)
    return Performance(
        status="available",
        reason=None,
        detail=None,
        start=start,
        end=last,
        points=bench_points,
        twr=twr,
        twr_annualized=annualized,
        xirr=xirr,
        xirr_reason=xirr_reason,
        benchmark_return=bench_return,
        benchmark_basis=basis,
        benchmark_reason=bench_reason,
        stale_price_days=stale_days,
        end_value=points[-1].value,
        net_external_flows=sum((f for _, f in flows), ZERO),
    )


def _benchmark(
    points: list[SeriesPoint], benchmark: PriceSeries | None
) -> tuple[
    list[SeriesPoint], Decimal | None, Literal["adjusted_close", "close"] | None, str | None
]:
    if benchmark is None:
        return points, None, None, "No benchmark is set for this portfolio."
    start, end = points[0].day, points[-1].day
    window = [p for p in benchmark.points if p.price_date <= end]
    base_point = benchmark.before(start) or benchmark.on_or_before(start)
    if not window or base_point is None:
        return (
            points,
            None,
            None,
            f"The benchmark has no price on or before {start.isoformat()}.",
        )
    relevant = [p for p in window if p.price_date >= base_point.price_date]
    adjusted = all(p.adj_close is not None for p in relevant)
    basis: Literal["adjusted_close", "close"] = "adjusted_close" if adjusted else "close"

    def level(point: PricePoint) -> Decimal:
        if adjusted and point.adj_close is not None:
            return point.adj_close
        return point.close

    base = level(base_point)
    result: list[SeriesPoint] = []
    for point in points:
        found = benchmark.on_or_before(point.day)
        cumulative = level(found) / base - ONE if found is not None else None
        result.append(
            SeriesPoint(
                point.day,
                point.value,
                point.net_flow,
                point.daily_return,
                point.cumulative_return,
                cumulative,
            )
        )
    reason = None
    if basis == "close":
        reason = "The benchmark source has no adjusted close, so this is a price return only."
    return result, result[-1].benchmark_cumulative_return, basis, reason


def _npv(rate: Decimal, flows: list[tuple[date, Decimal]], origin: date) -> Decimal:
    total = ZERO
    for day, amount in flows:
        years = Decimal((day - origin).days) / Decimal(365)
        total += amount / (ONE + rate) ** years
    return total


def _xirr(
    external: list[tuple[date, Decimal]], end: date, end_value: Decimal
) -> tuple[Decimal | None, str | None]:
    """Money-weighted annual return. Investor view: deposits are negative, withdrawals and the
    ending value positive. Solved by bisection on [−99%, +100,000%]."""
    flows = [(day, -amount) for day, amount in external]
    flows.append((end, end_value))
    if not any(a < ZERO for _, a in flows) or not any(a > ZERO for _, a in flows):
        return None, "XIRR needs at least one deposit and a positive ending value or withdrawal."
    origin = flows[0][0]
    if (end - origin).days < XIRR_MIN_DAYS:
        return None, (
            f"XIRR is an annual rate and is not shown for periods under {XIRR_MIN_DAYS} days."
        )
    low, high = Decimal("-0.99"), Decimal("1000")
    npv_low, npv_high = _npv(low, flows, origin), _npv(high, flows, origin)
    if (npv_low > ZERO) == (npv_high > ZERO):
        return None, "No rate between −99% and +100,000% a year balances these flows."
    for _ in range(200):
        mid = (low + high) / 2
        npv_mid = _npv(mid, flows, origin)
        if npv_mid == ZERO or high - low < Decimal("1e-12"):
            return mid, None
        if (npv_mid > ZERO) == (npv_low > ZERO):
            low, npv_low = mid, npv_mid
        else:
            high = mid
    return (low + high) / 2, None
