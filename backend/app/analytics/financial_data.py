"""Read access to one company's normalized facts, organised by view and fiscal period.

This is the only place where analytics decide *which* normalized value is an input for a
period. Rules (docs/FINANCIAL_METHODOLOGY.md §3):

* Views: ``annual`` (fiscal years), ``quarterly`` (discrete fiscal quarters) and ``ttm``
  (trailing twelve months ending at each fiscal quarter).
* Flows (income statement, cash flow statement):
  annual → the ``annual`` observation; quarterly → the ``quarterly`` observation;
  ttm → the sum of the four discrete quarters ending at the period. Non-additive flows
  (EPS) have no TTM value.
* Balances (balance sheet instants) are taken at the period end. The fiscal-year-end
  balance is also the fourth quarter's balance.
* Opening balances for averages: the balance one year earlier (prior fiscal year end, or
  the same quarter of the prior year, which is where a trailing-twelve-month window starts).
* One reporting currency per company: the currency of most of its currency observations.
  A value available only in another currency is never converted; it is reported as such.

Nothing here substitutes zero for a missing value.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from app.reference.sec_mappings import METRICS

View = Literal["annual", "quarterly", "ttm"]
VIEWS: tuple[View, ...] = ("annual", "quarterly", "ttm")
FiscalPeriod = Literal["FY", "Q1", "Q2", "Q3", "Q4"]
QUARTERS: tuple[FiscalPeriod, ...] = ("Q1", "Q2", "Q3", "Q4")

ValueStatus = Literal["ok", "missing", "invalid", "other_currency", "not_additive"]


@dataclass(frozen=True)
class FactValue:
    """One normalized fact, as stored in ``normalized_facts``."""

    id: int
    metric: str
    frequency: str
    fiscal_year: int
    fiscal_period: str
    period_start: date | None
    period_end: date
    value: Decimal | None
    unit: str
    currency: str | None
    validation_status: str
    derivation: str
    is_restated: bool = False


@dataclass(frozen=True, order=True)
class PeriodKey:
    fiscal_year: int
    fiscal_period: str

    @property
    def label(self) -> str:
        if self.fiscal_period == "FY":
            return f"FY{self.fiscal_year}"
        return f"{self.fiscal_period} FY{self.fiscal_year}"

    def year_earlier(self) -> PeriodKey:
        return PeriodKey(self.fiscal_year - 1, self.fiscal_period)

    def previous_quarter(self) -> PeriodKey:
        index = QUARTERS.index(self.fiscal_period)
        if index == 0:
            return PeriodKey(self.fiscal_year - 1, "Q4")
        return PeriodKey(self.fiscal_year, QUARTERS[index - 1])


@dataclass(frozen=True)
class Resolved:
    """The value of one metric for one period in one view, with its provenance."""

    metric: str
    period: PeriodKey
    status: ValueStatus
    value: Decimal | None = None
    period_end: date | None = None
    period_start: date | None = None
    currency: str | None = None
    fact_ids: tuple[int, ...] = ()
    derivation: str | None = None
    has_warning: bool = False
    is_restated: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _sort_key(period: PeriodKey) -> tuple[int, int]:
    order = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4, "FY": 4}
    return (period.fiscal_year, order[period.fiscal_period])


class CompanyFinancials:
    """Index of a company's current normalized facts for analytics."""

    def __init__(self, cik: str, facts: Iterable[FactValue]) -> None:
        self.cik = cik
        self._facts: list[FactValue] = list(facts)
        currencies = Counter(f.currency for f in self._facts if f.currency is not None)
        self.reporting_currency: str | None = (
            sorted(currencies.items(), key=lambda item: (-item[1], item[0]))[0][0]
            if currencies
            else None
        )
        # (metric, frequency, fiscal_year, fiscal_period) -> facts (one per currency/unit)
        self._index: dict[tuple[str, str, int, str], list[FactValue]] = {}
        for fact in self._facts:
            key = (fact.metric, fact.frequency, fact.fiscal_year, fact.fiscal_period)
            self._index.setdefault(key, []).append(fact)
        self.reported_metrics: frozenset[str] = frozenset(
            f.metric for f in self._facts if f.value is not None
        )

    # ------------------------------------------------------------------ periods

    def periods(self, view: View) -> list[PeriodKey]:
        """Fiscal periods with at least one value in the view, oldest first."""
        keys: set[PeriodKey] = set()
        for fact in self._facts:
            if view == "annual":
                if fact.fiscal_period == "FY" and fact.frequency in ("annual", "point_in_time"):
                    keys.add(PeriodKey(fact.fiscal_year, "FY"))
            elif fact.frequency == "quarterly" or (
                fact.frequency == "point_in_time" and fact.fiscal_period != "FY"
            ):
                keys.add(PeriodKey(fact.fiscal_year, fact.fiscal_period))
        if view == "ttm":
            keys = {key for key in keys if self._any_ttm(key)}
        return sorted(keys, key=_sort_key)

    def period_end(self, period: PeriodKey, view: View) -> date | None:
        """Latest period end among the company's values for ``period`` in ``view``."""
        ends: list[date] = []
        for fact in self._facts:
            if fact.fiscal_year != period.fiscal_year:
                continue
            if view == "annual":
                matches = fact.fiscal_period == "FY" and fact.frequency in (
                    "annual",
                    "point_in_time",
                )
            else:
                matches = fact.fiscal_period == period.fiscal_period and fact.frequency in (
                    "quarterly",
                    "point_in_time",
                )
            if matches:
                ends.append(fact.period_end)
        return max(ends) if ends else None

    def _any_ttm(self, period: PeriodKey) -> bool:
        return any(
            self.flow(code, period, "ttm").ok
            for code, metric in METRICS.items()
            if metric.period_type == "duration" and metric.additive
        )

    # ------------------------------------------------------------------ lookups

    def _pick(self, metric: str, frequency: str, period: PeriodKey) -> Resolved:
        candidates = self._index.get((metric, frequency, period.fiscal_year, period.fiscal_period))
        if not candidates:
            return Resolved(metric, period, "missing")
        same_currency = [
            c for c in candidates if c.currency == self.reporting_currency or c.currency is None
        ]
        if not same_currency:
            other = candidates[0]
            return Resolved(
                metric,
                period,
                "other_currency",
                period_end=other.period_end,
                currency=other.currency,
                fact_ids=(other.id,),
            )
        fact = same_currency[0]
        if fact.value is None:
            return Resolved(
                metric,
                period,
                "invalid",
                period_end=fact.period_end,
                currency=fact.currency,
                fact_ids=(fact.id,),
                derivation=fact.derivation,
            )
        return Resolved(
            metric,
            period,
            "ok",
            value=fact.value,
            period_end=fact.period_end,
            period_start=fact.period_start,
            currency=fact.currency,
            fact_ids=(fact.id,),
            derivation=fact.derivation,
            has_warning=fact.validation_status == "warning",
            is_restated=fact.is_restated,
        )

    def balance(self, metric: str, period: PeriodKey) -> Resolved:
        """Balance at the end of ``period`` (the fiscal year end for FY and Q4)."""
        fiscal_period = "FY" if period.fiscal_period in ("FY", "Q4") else period.fiscal_period
        resolved = self._pick(metric, "point_in_time", PeriodKey(period.fiscal_year, fiscal_period))
        return _with_period(resolved, period)

    def opening_balance(self, metric: str, period: PeriodKey) -> Resolved:
        """Balance one year before the end of ``period`` (start of a twelve-month window)."""
        return _with_period(self.balance(metric, period.year_earlier()), period.year_earlier())

    def flow(self, metric: str, period: PeriodKey, view: View) -> Resolved:
        if view == "annual":
            return self._pick(metric, "annual", PeriodKey(period.fiscal_year, "FY"))
        if view == "quarterly":
            return self._pick(metric, "quarterly", period)
        return self._ttm(metric, period)

    def _ttm(self, metric: str, period: PeriodKey) -> Resolved:
        definition = METRICS.get(metric)
        if definition is not None and not definition.additive:
            return Resolved(metric, period, "not_additive")
        quarters: list[Resolved] = []
        key = period
        for _ in range(4):
            quarters.append(self._pick(metric, "quarterly", key))
            key = key.previous_quarter()
        for status in ("invalid", "other_currency", "missing"):
            failed = [q for q in quarters if q.status == status]
            if failed:
                return Resolved(
                    metric,
                    period,
                    failed[0].status,
                    fact_ids=tuple(i for q in quarters for i in q.fact_ids),
                )
        total = sum((q.value for q in quarters if q.value is not None), Decimal(0))
        return Resolved(
            metric,
            period,
            "ok",
            value=total,
            period_end=quarters[0].period_end,
            period_start=quarters[-1].period_start,
            currency=quarters[0].currency,
            fact_ids=tuple(i for q in reversed(quarters) for i in q.fact_ids),
            derivation="ttm_sum_of_four_quarters",
            has_warning=any(q.has_warning for q in quarters),
            is_restated=any(q.is_restated for q in quarters),
        )

    def value(self, metric: str, period: PeriodKey, view: View) -> Resolved:
        """Flow or balance, depending on the metric's period type."""
        definition = METRICS[metric]
        if definition.period_type == "instant":
            return self.balance(metric, period)
        return self.flow(metric, period, view)


def _with_period(resolved: Resolved, period: PeriodKey) -> Resolved:
    if resolved.period == period:
        return resolved
    return Resolved(
        resolved.metric,
        period,
        resolved.status,
        value=resolved.value,
        period_end=resolved.period_end,
        period_start=resolved.period_start,
        currency=resolved.currency,
        fact_ids=resolved.fact_ids,
        derivation=resolved.derivation,
        has_warning=resolved.has_warning,
        is_restated=resolved.is_restated,
    )


def statement_metrics(statement: str) -> Sequence[str]:
    return [code for code, metric in METRICS.items() if metric.statement == statement]
