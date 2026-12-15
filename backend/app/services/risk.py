"""Risk analytics for one security, a portfolio, or a set of securities
(docs/FINANCIAL_METHODOLOGY.md §5).

* Prices: each security's valuation source only (one source per security, as in portfolios).
  A window uses adjusted closes when every price in it has one, else unadjusted closes, and
  says which.
* Portfolios: the daily time-weighted return series from portfolio performance (§4), turned
  into a growth index, so deposits and withdrawals never count as returns.
* Risk-free rate: DTB3 from its most recent source. Without rates covering every return date,
  Sharpe and beta are unavailable; they are never computed with an assumed rate.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import InvalidRequestError, LedgerConflictError, NotFoundError
from app.market_data.provider import normalize_symbol
from app.models import Company, CompanyIdentifier, Security
from app.portfolio.accounting import LedgerError, PricePoint, performance, replay, value_holdings
from app.risk import calculators as calc
from app.risk.sectors import DIVISION_NAMES, sic_division
from app.schemas.market import PriceSourceRef
from app.schemas.portfolios import PortfolioWarning
from app.schemas.risk import (
    BenchmarkRef,
    ConcentrationOut,
    CorrelationCell,
    CorrelationMatrix,
    DownsideOut,
    DrawdownOut,
    HoldingWeight,
    PortfolioRisk,
    ReturnMeasures,
    RiskFreeRef,
    RiskMeasure,
    RiskWarning,
    RiskWindow,
    SectorConcentrationOut,
    SectorWeight,
    SecurityRisk,
)
from app.services.market import ValuationPrices, valuation_prices
from app.services.portfolios import (
    _default_end,
    _ledger,
    _method,
    _portfolio,
    _prices,
    _usable_series,
)
from app.services.reference_rates import RISK_FREE_SERIES, risk_free_series

DEFAULT_BENCHMARK = "SPY"
MAX_CORRELATION_SYMBOLS = 10
VALUE = Decimal("0.0000000001")
MONEY = Decimal("0.000001")
RF_CONVERSION = (
    "Daily rate for a return dated t: (1 + y/100)^(1/252) − 1, where y is the latest DTB3 "
    f"value on or no more than {calc.RF_MAX_AGE_DAYS} days before t. DTB3 is quoted on a "
    "discount basis and used as published."
)
SECURITY_METHOD = (
    "Daily returns over the last N price dates of the security's valuation source "
    "(docs/FINANCIAL_METHODOLOGY.md §5). Volatility: sample std of daily log returns × √252. "
    "Sharpe: annualized mean excess return / annualized std of excess returns. Beta and "
    "correlation: on dates both the security and the benchmark have a price."
)
PORTFOLIO_METHOD = (
    "Daily time-weighted returns (deposits and withdrawals removed) from portfolio performance, "
    "over the last N valuation days; concentration by market value of priced holdings at the "
    "window end, cash excluded; sectors by SIC division of the SEC company profile "
    "(docs/FINANCIAL_METHODOLOGY.md §5)."
)
CORRELATION_METHOD = (
    "Pearson correlation of daily simple returns, per pair, over the last N+1 price dates both "
    "securities share on or before the end date (without one, each pair ends on its own latest "
    "shared date; docs/FINANCIAL_METHODOLOGY.md §5)."
)
Basis = Literal["adjusted_close", "close"]


# ---------------------------------------------------------------------------- conversions


def _num(value: float | None) -> Decimal | None:
    if value is None or not math.isfinite(value):
        return None
    return Decimal(repr(value)).quantize(VALUE)


def _measure(m: calc.Measure) -> RiskMeasure:
    return RiskMeasure(
        status=m.status,
        value=_num(m.value),
        observations=m.observations,
        reason=m.reason,
        detail=m.detail,
    )


def _unavailable(reason: str, detail: str, observations: int = 0) -> RiskMeasure:
    return _measure(calc.unavailable(reason, detail, observations))


def _drawdown(d: calc.Drawdown) -> DrawdownOut:
    return DrawdownOut(
        measure=_measure(d.measure),
        peak_date=d.peak_date,
        trough_date=d.trough_date,
        recovered_on=d.recovered_on,
    )


def _downside(d: calc.Downside) -> DownsideOut:
    return DownsideOut(
        status=d.status,
        observations=d.observations,
        reason=d.reason,
        detail=d.detail,
        worst_day=_num(d.worst_day),
        worst_day_date=d.worst_day_date,
        worst_21_day=_num(d.worst_period),
        worst_21_day_end=d.worst_period_end,
        quantile_5=_num(d.quantile_5),
    )


def _concentration(c: calc.Concentration) -> ConcentrationOut:
    return ConcentrationOut(
        status=c.status,
        reason=c.reason,
        detail=c.detail,
        hhi=_num(c.hhi),
        effective_n=_num(c.effective_n),
        top_1=_num(c.top_1),
        top_1_name=c.top_1_name,
        top_5=_num(c.top_5),
    )


def _window(size: int, levels: calc.Levels) -> RiskWindow:
    return RiskWindow(
        requested_observations=size,
        observations=max(len(levels) - 1, 0),
        start=levels[0][0] if levels else None,
        end=levels[-1][0] if levels else None,
    )


def _levels(points: list[PricePoint]) -> tuple[list[tuple[date, float]], Basis | None]:
    if not points:
        return [], None
    adjusted = all(p.adj_close is not None for p in points)
    return (
        [
            (p.price_date, float(p.adj_close if adjusted and p.adj_close else p.close))
            for p in points
        ],
        "adjusted_close" if adjusted else "close",
    )


def _window_points(prices: ValuationPrices, size: int, end: date | None) -> list[PricePoint]:
    kept = [p for p in prices.series.points if end is None or p.price_date <= end]
    return kept[-(size + 1) :]


def _security(session: Session, symbol: str) -> Security:
    try:
        normalized = normalize_symbol(symbol)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None
    security = session.scalars(select(Security).where(Security.symbol == normalized)).first()
    if security is None:
        raise NotFoundError(f"No security {normalized} is recorded.")
    return security


def _risk_free(session: Session) -> tuple[calc.RiskFreeRates | None, RiskFreeRef]:
    found = risk_free_series(session)
    ref = RiskFreeRef(
        series=RISK_FREE_SERIES,
        source=found.source if found else None,
        mean_annual_percent=None,
        conversion=RF_CONVERSION,
    )
    return (calc.RiskFreeRates(found.points) if found else None), ref


def _with_mean_rate(
    ref: RiskFreeRef, rates: calc.RiskFreeRates | None, levels: calc.Levels
) -> RiskFreeRef:
    if rates is None or len(levels) < 2:
        return ref
    mean = rates.mean_annual_percent([d for d, _ in levels[1:]])
    return ref.model_copy(update={"mean_annual_percent": _num(mean)})


def _benchmark_prices(
    session: Session, symbol: str
) -> tuple[Security | None, ValuationPrices | None]:
    security = session.scalars(select(Security).where(Security.symbol == symbol)).first()
    if security is None:
        return None, None
    return security, valuation_prices(session, [security.id]).get(security.id)


def _relative_measures(
    levels: calc.Levels,
    currency: str | None,
    benchmark_symbol: str,
    benchmark: ValuationPrices | None,
    rates: calc.RiskFreeRates | None,
) -> tuple[RiskMeasure, RiskMeasure, RiskMeasure, BenchmarkRef]:
    """Sharpe, beta and correlation, and the benchmark reference."""
    if currency not in (None, "USD"):
        detail = f"Prices are in {currency}; the risk-free rate (DTB3) is a USD rate."
        sharpe = _unavailable("currency_mismatch", detail, max(len(levels) - 1, 0))
    else:
        sharpe = _measure(calc.sharpe(levels, rates))
    if benchmark is None:
        detail = f"No prices are stored for the benchmark {benchmark_symbol}."
        missing = _unavailable("no_benchmark_prices", detail)
        ref = BenchmarkRef(symbol=benchmark_symbol, basis=None, source=None, reason=detail)
        return sharpe, missing, missing, ref
    start, end = (levels[0][0], levels[-1][0]) if levels else (None, None)
    points = [
        p
        for p in benchmark.series.points
        if start is not None and end is not None and start <= p.price_date <= end
    ]
    bench_levels, basis = _levels(points)
    ref = BenchmarkRef(symbol=benchmark_symbol, basis=basis, source=benchmark.source, reason=None)
    if currency is not None and benchmark.currency != currency:
        detail = (
            f"The benchmark is priced in {benchmark.currency}, the series in {currency}. "
            "FinSight does not convert currencies."
        )
        mismatch = _unavailable("currency_mismatch", detail)
        return sharpe, mismatch, mismatch, ref.model_copy(update={"reason": detail})
    if currency not in (None, "USD"):
        beta = _unavailable("currency_mismatch", "Beta uses the USD risk-free rate (DTB3).")
    else:
        beta = _measure(calc.beta(levels, bench_levels, rates))
    correlation = _measure(calc.correlation(levels, bench_levels))
    return sharpe, beta, correlation, ref


def _source_warnings(sources: list[PriceSourceRef], rf: RiskFreeRef) -> list[RiskWarning]:
    warnings: list[RiskWarning] = []
    user = sorted({s.source_name for s in sources if s.user_provided})
    if user:
        warnings.append(
            RiskWarning(
                code="user_provided_prices",
                message="Computed from user-provided prices (CSV import), not verified by "
                "FinSight.",
            )
        )
    if rf.source is not None and rf.source.user_provided:
        warnings.append(
            RiskWarning(
                code="user_provided_rates",
                message="The risk-free rate is user-provided (CSV import), not verified by "
                "FinSight.",
            )
        )
    if rf.source is None:
        warnings.append(
            RiskWarning(
                code="no_risk_free_rate",
                message="No DTB3 rates are stored, so Sharpe and beta are unavailable. Import "
                "a DTB3 CSV, or set FRED_API_KEY and run 'rates refresh'.",
            )
        )
    return warnings


# ---------------------------------------------------------------------------- endpoints


def security_risk(
    session: Session, symbol: str, size: int, benchmark_symbol: str | None, end: date | None
) -> SecurityRisk:
    security = _security(session, symbol)
    bench_symbol = _benchmark_symbol(benchmark_symbol)
    found = valuation_prices(session, [security.id]).get(security.id)
    if found is None:
        raise NotFoundError(f"No prices are stored for {security.symbol}.")
    levels, basis = _levels(_window_points(found, size, end))
    rates, rf = _risk_free(session)
    rf = _with_mean_rate(rf, rates, levels)
    _, bench_prices = _benchmark_prices(session, bench_symbol)
    sharpe, beta, correlation, bench_ref = _relative_measures(
        levels, found.currency, bench_symbol, bench_prices, rates
    )
    warnings = _source_warnings(
        [found.source] + ([bench_prices.source] if bench_prices else []), rf
    )
    if basis == "close":
        warnings.append(
            RiskWarning(
                code="unadjusted_prices",
                message="Some prices in the window have no adjusted close, so returns use "
                "unadjusted closes: splits and dividends distort them.",
            )
        )
    return SecurityRisk(
        symbol=security.symbol,
        currency=found.currency,
        price_basis=basis,
        price_source=found.source,
        window=_window(size, levels),
        benchmark=bench_ref,
        risk_free=rf,
        measures=ReturnMeasures(
            volatility=_measure(calc.volatility(levels)),
            max_drawdown=_drawdown(calc.max_drawdown(levels)),
            sharpe=sharpe,
            beta=beta,
            correlation=correlation,
            downside=_downside(calc.downside(levels)),
        ),
        warnings=warnings,
        methodology=SECURITY_METHOD,
    )


def _benchmark_symbol(value: str | None) -> str:
    try:
        return normalize_symbol(value or DEFAULT_BENCHMARK)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from None


def _divisions(session: Session, symbols: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """(SIC code, division) per symbol, from the SEC company profile. A symbol is classified
    only through its own recorded CIK or a ticker that maps to exactly one ingested company."""
    result: dict[str, tuple[str | None, str | None]] = dict.fromkeys(symbols, (None, None))
    securities = {
        s.symbol: s for s in session.scalars(select(Security).where(Security.symbol.in_(symbols)))
    }
    unlinked = [symbol for symbol in symbols if not getattr(securities.get(symbol), "cik", None)]
    by_ticker: dict[str, set[str]] = {}
    if unlinked:
        for ticker, cik in session.execute(
            select(CompanyIdentifier.value, CompanyIdentifier.cik).where(
                CompanyIdentifier.identifier_type == "ticker",
                CompanyIdentifier.value.in_(unlinked),
                CompanyIdentifier.is_current.is_(True),
            )
        ):
            by_ticker.setdefault(ticker, set()).add(cik)
    chosen: dict[str, str] = {}
    for symbol in symbols:
        security = securities.get(symbol)
        ciks = {security.cik} if security is not None and security.cik else by_ticker.get(symbol)
        if ciks and len(ciks) == 1:
            chosen[symbol] = next(iter(ciks))
    if not chosen:
        return result
    rows = session.execute(
        select(Company.cik, Company.sic_code).where(Company.cik.in_(set(chosen.values())))
    ).all()
    sic_codes = dict(rows)
    for symbol, cik in chosen.items():
        sic = sic_codes.get(cik)
        if sic:
            result[symbol] = (sic, sic_division(sic))
    return result


def portfolio_risk(
    session: Session, portfolio_id: int, size: int, end: date | None
) -> PortfolioRisk:
    portfolio = _portfolio(session, portfolio_id)
    entries = _ledger(session, portfolio.id)
    method = _method(portfolio.cost_basis_method)
    prices, _ = _prices(session, entries, [])
    currency_warnings: list[PortfolioWarning] = []
    series = _usable_series(prices, portfolio.base_currency, currency_warnings)
    warnings = [RiskWarning(code=w.code, message=w.message) for w in currency_warnings]
    rates, rf = _risk_free(session)

    bench_security = (
        session.get(Security, portfolio.benchmark_security_id)
        if portfolio.benchmark_security_id
        else None
    )
    bench_symbol = bench_security.symbol if bench_security else DEFAULT_BENCHMARK
    _, bench_prices = _benchmark_prices(session, bench_symbol)

    levels: list[tuple[date, float]] = []
    unavailable_reason: tuple[str, str] | None = None
    day: date | None = None
    if not entries:
        unavailable_reason = ("no_transactions", "The ledger has no transactions.")
    else:
        day = end or _default_end(entries, series)
        try:
            result = performance(entries, method, series, day)
        except LedgerError as exc:
            raise LedgerConflictError(str(exc)) from None
        if result.status == "unavailable":
            unavailable_reason = (result.reason or "unavailable", result.detail or "")
        else:
            index = [(p.day, 1.0 + float(p.cumulative_return)) for p in result.points]
            if any(level <= 0 for _, level in index):
                unavailable_reason = (
                    "non_positive_value",
                    "The portfolio's growth index reaches zero; returns are undefined.",
                )
            else:
                levels = index[-(size + 1) :]

    if unavailable_reason is not None:
        reason, detail = unavailable_reason
        blocked = _unavailable(reason, detail)
        measures = ReturnMeasures(
            volatility=blocked,
            max_drawdown=DrawdownOut(
                measure=blocked, peak_date=None, trough_date=None, recovered_on=None
            ),
            sharpe=blocked,
            beta=blocked,
            correlation=blocked,
            downside=DownsideOut(
                status="unavailable",
                observations=0,
                reason=reason,
                detail=detail,
                worst_day=None,
                worst_day_date=None,
                worst_21_day=None,
                worst_21_day_end=None,
                quantile_5=None,
            ),
        )
        bench_ref = None
    else:
        rf = _with_mean_rate(rf, rates, levels)
        sharpe, beta, correlation, bench_ref = _relative_measures(
            levels, portfolio.base_currency, bench_symbol, bench_prices, rates
        )
        measures = ReturnMeasures(
            volatility=_measure(calc.volatility(levels)),
            max_drawdown=_drawdown(calc.max_drawdown(levels)),
            sharpe=sharpe,
            beta=beta,
            correlation=correlation,
            downside=_downside(calc.downside(levels)),
        )

    as_of = levels[-1][0] if levels else day
    holdings: list[HoldingWeight] = []
    market_values: dict[str, Decimal] = {}
    if entries and as_of is not None:
        try:
            state = replay(entries, method, through=as_of)
        except LedgerError as exc:
            raise LedgerConflictError(str(exc)) from None
        valuation = value_holdings(state, series, as_of)
        market_values = {
            h.symbol: h.market_value for h in valuation.holdings if h.market_value is not None
        }
        if valuation.unpriced:
            warnings.append(
                RiskWarning(
                    code="unpriced_holdings",
                    message=f"No price on or before {as_of.isoformat()} for "
                    f"{', '.join(valuation.unpriced)}; left out of concentration.",
                )
            )
    division_info = _divisions(session, sorted(market_values))
    weights = dict(calc.concentration(market_values).weights)
    for symbol in sorted(market_values, key=lambda s: (-market_values[s], s)):
        sic, division = division_info.get(symbol, (None, None))
        holdings.append(
            HoldingWeight(
                symbol=symbol,
                market_value=market_values[symbol].quantize(MONEY),
                weight=_num(weights.get(symbol, 0.0)) or Decimal(0),
                sic_code=sic,
                division=division,
                division_name=DIVISION_NAMES.get(division) if division else None,
            )
        )
    sector, unclassified = calc.sector_concentration(
        market_values, {s: d for s, (_, d) in division_info.items()}
    )
    sources = sorted(
        {found.source.code: found.source for found in prices.values()}.values(),
        key=lambda s: s.code,
    )
    warnings = _source_warnings(sources, rf) + warnings
    return PortfolioRisk(
        portfolio_id=portfolio.id,
        base_currency=portfolio.base_currency,
        as_of=as_of,
        window=_window(size, levels),
        benchmark=bench_ref,
        risk_free=rf,
        measures=measures,
        concentration=_concentration(calc.concentration(market_values)),
        sector_concentration=SectorConcentrationOut(
            concentration=_concentration(sector),
            divisions=[
                SectorWeight(division=d, division_name=DIVISION_NAMES[d], weight=_num(w) or 0)
                for d, w in sector.weights
            ],
            unclassified_weight=_num(unclassified) or Decimal(0),
            classification="SIC division from the SEC company profile (2-digit major group). "
            "A holding is classified only when it maps to exactly one ingested company.",
        ),
        holdings=holdings,
        price_sources=sources,
        warnings=warnings,
        methodology=PORTFOLIO_METHOD,
    )


def correlation_matrix(
    session: Session, symbols: list[str], size: int, end: date | None
) -> CorrelationMatrix:
    normalized: list[str] = []
    for raw in symbols:
        symbol = _benchmark_symbol(raw)
        if symbol not in normalized:
            normalized.append(symbol)
    if not 2 <= len(normalized) <= MAX_CORRELATION_SYMBOLS:
        raise InvalidRequestError(
            f"Give between 2 and {MAX_CORRELATION_SYMBOLS} different symbols."
        )
    securities = [_security(session, s) for s in normalized]
    found = valuation_prices(session, [s.id for s in securities])
    missing = [s.symbol for s in securities if s.id not in found]
    if missing:
        raise NotFoundError(f"No prices are stored for {', '.join(missing)}.")
    by_symbol = {s.symbol: found[s.id] for s in securities}
    warnings: list[RiskWarning] = []
    currencies = {p.currency for p in by_symbol.values()}
    if len(currencies) > 1:
        warnings.append(
            RiskWarning(
                code="mixed_currencies",
                message=f"The securities are priced in {', '.join(sorted(currencies))}; "
                "correlations mix currency moves with price moves.",
            )
        )
    full = {
        symbol: _levels([p for p in prices.series.points if end is None or p.price_date <= end])
        for symbol, prices in by_symbol.items()
    }
    if any(basis == "close" for _, basis in full.values()):
        warnings.append(
            RiskWarning(
                code="unadjusted_prices",
                message="Some securities have prices without an adjusted close; their returns "
                "use unadjusted closes.",
            )
        )
    cells: list[CorrelationCell] = []
    starts: list[date] = []
    ends: list[date] = []
    counts: list[int] = []
    for i, a in enumerate(normalized):
        for b in normalized[i + 1 :]:
            left, right = calc.align(full[a][0], full[b][0])
            left, right = left[-(size + 1) :], right[-(size + 1) :]
            result = calc.correlation(left, right)
            if left:
                starts.append(left[0][0])
                ends.append(left[-1][0])
            counts.append(max(len(left) - 1, 0))
            cells.append(
                CorrelationCell(
                    a=a,
                    b=b,
                    status=result.status,
                    value=_num(result.value),
                    observations=result.observations,
                    reason=result.reason,
                )
            )
    _, rf = _risk_free(session)
    unique = {prices.source.code: prices.source for prices in by_symbol.values()}
    sources = sorted(unique.values(), key=lambda source: source.code)
    warnings = [
        w for w in _source_warnings(sources, rf) if w.code == "user_provided_prices"
    ] + warnings
    return CorrelationMatrix(
        symbols=normalized,
        window=RiskWindow(
            requested_observations=size,
            observations=min(counts) if counts else 0,
            start=min(starts) if starts else None,
            end=end or (max(ends) if ends else None),
        ),
        cells=cells,
        price_sources=sources,
        warnings=warnings,
        methodology=CORRELATION_METHOD,
    )
