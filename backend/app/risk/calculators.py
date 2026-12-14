"""Risk calculators (docs/FINANCIAL_METHODOLOGY.md §5). Pure functions over level series.

* A level series is ``[(date, level)]`` sorted by date with every level > 0: adjusted closes for
  a security, or a growth index (1 + cumulative time-weighted return) for a portfolio.
* Returns are computed between consecutive levels. Two series are compared only on the dates
  both have a level; their returns are then computed over those shared dates, so a day one of
  them skipped never pairs a two-day return with a one-day return.
* Statistics use the sample (n − 1) standard deviation and IEEE floats; results are rounded by
  the caller. A measure needs ``min_observations`` returns (60 by default) or it is
  ``unavailable`` with a reason; nothing is extrapolated or filled in.
* The daily risk-free rate for a return dated t is (1 + y/100)^(1/252) − 1, where y is the
  latest rate observation on or before t and no more than ``RF_MAX_AGE_DAYS`` calendar days
  older than t. A return date without such an observation makes Sharpe and beta unavailable.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Literal

TRADING_DAYS = 252
MIN_OBSERVATIONS = 60
DOWNSIDE_HORIZON = 21
QUANTILE = 0.05
RF_MAX_AGE_DAYS = 7

Status = Literal["available", "unavailable"]
Levels = Sequence[tuple[date, float]]
Returns = list[tuple[date, float]]


@dataclass(frozen=True)
class Measure:
    status: Status
    value: float | None
    observations: int
    reason: str | None = None
    detail: str | None = None


def unavailable(reason: str, detail: str, observations: int = 0) -> Measure:
    return Measure("unavailable", None, observations, reason, detail)


def _too_few(observations: int, minimum: int) -> Measure:
    return unavailable(
        "insufficient_data",
        f"{observations} return observation(s) in the window; at least {minimum} are needed.",
        observations,
    )


# ---------------------------------------------------------------------------- series helpers


def window(levels: Levels, size: int, end: date | None = None) -> list[tuple[date, float]]:
    """The last ``size`` returns' worth of levels (``size + 1`` levels) on or before ``end``."""
    kept = [(d, v) for d, v in levels if end is None or d <= end]
    return kept[-(size + 1) :] if size >= 0 else kept


def simple_returns(levels: Levels) -> Returns:
    return [(d, v / p - 1.0) for (_, p), (d, v) in pairwise(levels)]


def log_returns(levels: Levels) -> Returns:
    return [(d, math.log(v / p)) for (_, p), (d, v) in pairwise(levels)]


def align(a: Levels, b: Levels) -> tuple[list[tuple[date, float]], list[tuple[date, float]]]:
    """Both series restricted to the dates they share."""
    other = dict(b)
    shared = [(d, v) for d, v in a if d in other]
    return shared, [(d, other[d]) for d, _ in shared]


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _sample_std(values: Sequence[float]) -> float:
    mean = _mean(values)
    return math.sqrt(math.fsum((x - mean) ** 2 for x in values) / (len(values) - 1))


def _covariance(x: Sequence[float], y: Sequence[float]) -> float:
    mx, my = _mean(x), _mean(y)
    return math.fsum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / (len(x) - 1)


def quantile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (Hyndman–Fan type 7, the spreadsheet and
    NumPy default): position (n − 1)·q in the sorted values."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


# ---------------------------------------------------------------------------- risk-free rate


class RiskFreeRates:
    """Rate observations in percent per year, e.g. DTB3, for one series and one source."""

    def __init__(self, points: Sequence[tuple[date, Decimal]]) -> None:
        ordered = sorted(points)
        self._dates = [d for d, _ in ordered]
        self._values = [float(v) for _, v in ordered]

    def __bool__(self) -> bool:
        return bool(self._dates)

    def annual_percent(self, day: date) -> float | None:
        index = bisect_right(self._dates, day)
        if not index or (day - self._dates[index - 1]).days > RF_MAX_AGE_DAYS:
            return None
        return self._values[index - 1]

    def daily(self, day: date) -> float | None:
        annual = self.annual_percent(day)
        return None if annual is None else (1.0 + annual / 100.0) ** (1.0 / TRADING_DAYS) - 1.0

    def first_uncovered(self, days: Sequence[date]) -> date | None:
        return next((d for d in days if self.annual_percent(d) is None), None)

    def mean_annual_percent(self, days: Sequence[date]) -> float | None:
        values = [self.annual_percent(d) for d in days]
        known = [v for v in values if v is not None]
        return _mean(known) if known and len(known) == len(values) else None


def _excess(
    returns: Returns, rf: RiskFreeRates | None
) -> tuple[list[float] | None, Measure | None]:
    if rf is None or not rf:
        return None, unavailable(
            "no_risk_free_rate",
            "No risk-free rate is stored. Import DTB3 (CSV, or FRED with FRED_API_KEY).",
            len(returns),
        )
    missing = rf.first_uncovered([d for d, _ in returns])
    if missing is not None:
        return None, unavailable(
            "no_risk_free_rate",
            f"No risk-free rate for this window: nothing on or within {RF_MAX_AGE_DAYS} days "
            f"before {missing.isoformat()}.",
            len(returns),
        )
    excess = []
    for d, r in returns:
        daily = rf.daily(d)
        if daily is None:  # pragma: no cover - first_uncovered already checked every date
            raise ValueError("uncovered date")
        excess.append(r - daily)
    return excess, None


# ---------------------------------------------------------------------------- measures


def volatility(levels: Levels, *, min_observations: int = MIN_OBSERVATIONS) -> Measure:
    """Annualized: sample standard deviation of daily log returns × √252."""
    returns = [r for _, r in log_returns(levels)]
    if len(returns) < max(min_observations, 2):
        return _too_few(len(returns), max(min_observations, 2))
    return Measure("available", _sample_std(returns) * math.sqrt(TRADING_DAYS), len(returns))


@dataclass(frozen=True)
class Drawdown:
    measure: Measure
    peak_date: date | None = None
    trough_date: date | None = None
    recovered_on: date | None = None


def max_drawdown(levels: Levels, *, min_observations: int = MIN_OBSERVATIONS) -> Drawdown:
    """min over t of (Lₜ / max₍ₛ≤ₜ₎ Lₛ − 1). A series that never falls below a prior peak has
    a maximum drawdown of 0 with no peak or trough date."""
    observations = max(len(levels) - 1, 0)
    if observations < min_observations:
        return Drawdown(_too_few(observations, min_observations))
    peak_date, peak = levels[0]
    worst = 0.0
    worst_peak: date | None = None
    worst_trough: date | None = None
    for day, level in levels:
        if level > peak:
            peak_date, peak = day, level
        depth = level / peak - 1.0
        if depth < worst:
            worst, worst_peak, worst_trough = depth, peak_date, day
    recovered = None
    if worst_trough is not None and worst_peak is not None:
        peak_level = dict(levels)[worst_peak]
        recovered = next((d for d, v in levels if d > worst_trough and v >= peak_level), None)
    return Drawdown(Measure("available", worst, observations), worst_peak, worst_trough, recovered)


@dataclass(frozen=True)
class Downside:
    status: Status
    observations: int
    reason: str | None = None
    detail: str | None = None
    worst_day: float | None = None
    worst_day_date: date | None = None
    worst_period: float | None = None
    worst_period_end: date | None = None
    quantile_5: float | None = None


def downside(levels: Levels, *, min_observations: int = MIN_OBSERVATIONS) -> Downside:
    """Worst one-day and worst 21-observation simple return, and the historical 5 % quantile of
    daily simple returns (type 7)."""
    returns = simple_returns(levels)
    if len(returns) < max(min_observations, DOWNSIDE_HORIZON):
        too_few = _too_few(len(returns), max(min_observations, DOWNSIDE_HORIZON))
        return Downside("unavailable", len(returns), too_few.reason, too_few.detail)
    worst_date, worst = min(returns, key=lambda item: item[1])
    periods = [
        (levels[i][0], levels[i][1] / levels[i - DOWNSIDE_HORIZON][1] - 1.0)
        for i in range(DOWNSIDE_HORIZON, len(levels))
    ]
    period_end, period = min(periods, key=lambda item: item[1])
    return Downside(
        "available",
        len(returns),
        worst_day=worst,
        worst_day_date=worst_date,
        worst_period=period,
        worst_period_end=period_end,
        quantile_5=quantile([r for _, r in returns], QUANTILE),
    )


def sharpe(
    levels: Levels, rf: RiskFreeRates | None, *, min_observations: int = MIN_OBSERVATIONS
) -> Measure:
    """(mean daily excess return × 252) / (sample std of daily excess return × √252)."""
    returns = simple_returns(levels)
    if len(returns) < max(min_observations, 2):
        return _too_few(len(returns), max(min_observations, 2))
    excess, problem = _excess(returns, rf)
    if problem is not None or excess is None:
        return problem or unavailable("no_risk_free_rate", "No risk-free rate.")
    spread = _sample_std(excess)
    if spread == 0.0:
        return unavailable("zero_variance", "Excess returns do not vary.", len(excess))
    value = (_mean(excess) * TRADING_DAYS) / (spread * math.sqrt(TRADING_DAYS))
    return Measure("available", value, len(excess))


def beta(
    asset: Levels,
    market: Levels,
    rf: RiskFreeRates | None,
    *,
    min_observations: int = MIN_OBSERVATIONS,
) -> Measure:
    """Cov(rᵢ − r_f, r_m − r_f) / Var(r_m − r_f) on the dates both series have a level."""
    a, m = align(asset, market)
    ra, rm = simple_returns(a), simple_returns(m)
    if len(ra) < max(min_observations, 2):
        return _too_few(len(ra), max(min_observations, 2))
    ea, problem = _excess(ra, rf)
    em, _ = _excess(rm, rf)
    if problem is not None or ea is None or em is None:
        return problem or unavailable("no_risk_free_rate", "No risk-free rate.")
    variance = _covariance(em, em)
    if variance == 0.0:
        return unavailable("zero_variance", "Benchmark excess returns do not vary.", len(ea))
    return Measure("available", _covariance(ea, em) / variance, len(ea))


def correlation(a: Levels, b: Levels, *, min_observations: int = MIN_OBSERVATIONS) -> Measure:
    """Pearson correlation of daily simple returns on the dates both series have a level."""
    x, y = align(a, b)
    rx, ry = [r for _, r in simple_returns(x)], [r for _, r in simple_returns(y)]
    if len(rx) < max(min_observations, 2):
        return _too_few(len(rx), max(min_observations, 2))
    sx, sy = _sample_std(rx), _sample_std(ry)
    if sx == 0.0 or sy == 0.0:
        return unavailable("zero_variance", "One of the series does not vary.", len(rx))
    value = _covariance(rx, ry) / (sx * sy)
    return Measure("available", max(-1.0, min(1.0, value)), len(rx))


# ---------------------------------------------------------------------------- concentration


@dataclass(frozen=True)
class Concentration:
    status: Status
    reason: str | None = None
    detail: str | None = None
    hhi: float | None = None
    effective_n: float | None = None
    top_1: float | None = None
    top_1_name: str | None = None
    top_5: float | None = None
    weights: list[tuple[str, float]] = field(default_factory=list)


def _weights(values: Mapping[str, Decimal]) -> list[tuple[str, float]]:
    positive = {k: float(v) for k, v in values.items() if v > 0}
    total = math.fsum(positive.values())
    return sorted(((k, v / total) for k, v in positive.items()), key=lambda kv: (-kv[1], kv[0]))


def concentration(market_values: Mapping[str, Decimal]) -> Concentration:
    """Weights by market value of the priced holdings (cash excluded): HHI = Σw², effective
    N = 1/HHI, and the largest and five largest weights."""
    weights = _weights(market_values)
    if not weights:
        return Concentration(
            "unavailable", "no_priced_holdings", "No holding has a market value to weigh."
        )
    hhi = math.fsum(w * w for _, w in weights)
    return Concentration(
        "available",
        hhi=hhi,
        effective_n=1.0 / hhi,
        top_1=weights[0][1],
        top_1_name=weights[0][0],
        top_5=math.fsum(w for _, w in weights[:5]),
        weights=weights,
    )


def sector_concentration(
    market_values: Mapping[str, Decimal], division_of: Mapping[str, str | None]
) -> tuple[Concentration, float]:
    """The same measures over SIC divisions. Returns (result, unclassified weight). HHI is
    reported only when every holding is classified: lumping unknown holdings into one bucket
    would overstate concentration, and leaving them out would understate it."""
    by_division: dict[str, Decimal] = {}
    unclassified = Decimal(0)
    for symbol, value in market_values.items():
        if value <= 0:
            continue
        division = division_of.get(symbol)
        if division is None:
            unclassified += value
        else:
            by_division[division] = by_division.get(division, Decimal(0)) + value
    total = sum(by_division.values(), unclassified)
    if total <= 0:
        return (
            Concentration(
                "unavailable", "no_priced_holdings", "No holding has a market value to weigh."
            ),
            0.0,
        )
    unclassified_weight = float(unclassified / total)
    weights = sorted(
        ((k, float(v / total)) for k, v in by_division.items()), key=lambda kv: (-kv[1], kv[0])
    )
    if unclassified > 0:
        return (
            Concentration(
                "unavailable",
                "unclassified_holdings",
                "Some holdings have no SIC code on record (ingest the company from SEC EDGAR "
                "to classify it), so sector concentration is not computed.",
                weights=weights,
            ),
            unclassified_weight,
        )
    result = concentration(by_division)
    return result, 0.0
