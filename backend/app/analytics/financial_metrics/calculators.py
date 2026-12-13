"""Company metric calculators (docs/FINANCIAL_METHODOLOGY.md §3).

Each calculator takes a company's normalized data, a fiscal period and a view, and returns a
``MetricResult``: an exact ``Decimal`` value with status ``ok``, or a status and reason. It
also lists every input it looked at, with the normalized fact ids behind each one.

Shared rules:

* A missing, invalid or other-currency input makes the result ``unavailable`` and is named
  in the reason (``missing_input:<line item>``). Missing values are never zero.
* A zero denominator is ``not_meaningful`` (``zero_denominator``); a negative one, where the
  methodology says so, is ``not_meaningful`` with a specific reason.
* ``not_applicable`` is decided per company: an input the company has never reported in any
  period (for example inventory at a software company) makes the metric not applicable,
  while one missing for a single period makes it unavailable.
* Flow/balance ratios use the average of the opening and closing balance. In quarterly and
  TTM views the flow is the trailing twelve months and the opening balance is the balance one
  year earlier.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from app.analytics.financial_data import (
    CompanyFinancials,
    PeriodKey,
    Resolved,
    ValueStatus,
    View,
)
from app.analytics.results import (
    InputRole,
    InputStatus,
    MetricInputValue,
    MetricResult,
    MetricStatus,
)

TWO = Decimal(2)
ZERO = Decimal(0)


@dataclass
class _Inputs:
    """Collects the inputs of one calculation and decides whether they are usable."""

    period: PeriodKey
    items: list[MetricInputValue] = field(default_factory=list)
    problem: str | None = None

    def add(self, resolved: Resolved, role: InputRole, *, optional: bool = False) -> Decimal | None:
        status: InputStatus = _INPUT_STATUS[resolved.status]
        if optional and status == "missing":
            status = "not_reported"
        self.items.append(
            MetricInputValue(
                line_item=resolved.metric,
                role=role,
                status=status,
                fiscal_year=resolved.period.fiscal_year,
                fiscal_period=resolved.period.fiscal_period,
                period_end=resolved.period_end,
                value=resolved.value,
                fact_ids=resolved.fact_ids,
            )
        )
        if status in ("used", "not_reported"):
            return resolved.value
        if self.problem is None:
            self.problem = _reason_for(resolved)
        return None

    def result(
        self,
        metric_id: str,
        status: MetricStatus,
        value: Decimal | None = None,
        reason: str | None = None,
    ) -> MetricResult:
        return MetricResult(metric_id, status, value, reason, tuple(self.items))

    def unavailable(self, metric_id: str) -> MetricResult:
        return self.result(
            metric_id, MetricStatus.UNAVAILABLE, reason=self.problem or "missing_input"
        )


_INPUT_STATUS: dict[ValueStatus, InputStatus] = {
    "ok": "used",
    "missing": "missing",
    "invalid": "invalid",
    "other_currency": "other_currency",
    "not_additive": "not_additive",
}


def _reason_for(resolved: Resolved) -> str:
    if resolved.status == "other_currency":
        return "currency_mismatch"
    if resolved.status == "invalid":
        return f"invalid_input:{resolved.metric}"
    if resolved.status == "not_additive":
        return f"not_additive:{resolved.metric}"
    return f"missing_input:{resolved.metric}"


def _divide(
    inputs: _Inputs,
    metric_id: str,
    numerator: Decimal | None,
    denominator: Decimal | None,
    *,
    negative_reason: str | None = None,
) -> MetricResult:
    """numerator / denominator with the shared status rules."""
    if inputs.problem is not None or numerator is None or denominator is None:
        return inputs.unavailable(metric_id)
    if denominator == ZERO:
        return inputs.result(metric_id, MetricStatus.NOT_MEANINGFUL, reason="zero_denominator")
    if denominator < ZERO and negative_reason is not None:
        return inputs.result(metric_id, MetricStatus.NOT_MEANINGFUL, reason=negative_reason)
    return inputs.result(metric_id, MetricStatus.OK, value=numerator / denominator)


def _not_applicable(inputs: _Inputs, metric_id: str, reason: str) -> MetricResult:
    return inputs.result(metric_id, MetricStatus.NOT_APPLICABLE, reason=reason)


def _flow_view(view: View) -> View:
    """Flow basis for flow/balance ratios: a full year in every view."""
    return "annual" if view == "annual" else "ttm"


def _average_balance(
    data: CompanyFinancials, inputs: _Inputs, metric: str, period: PeriodKey
) -> Decimal | None:
    closing = inputs.add(data.balance(metric, period), "period_end")
    opening = inputs.add(data.opening_balance(metric, period), "opening_balance")
    if closing is None or opening is None:
        return None
    return (opening + closing) / TWO


# --------------------------------------------------------------------------- profitability


def _margin(metric_id: str, numerator_metric: str) -> Calculator:
    def calculate(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
        inputs = _Inputs(period)
        numerator = inputs.add(data.flow(numerator_metric, period, view), "period")
        revenue = inputs.add(data.flow("revenue", period, view), "period")
        return _divide(
            inputs, metric_id, numerator, revenue, negative_reason="non_positive_revenue"
        )

    return calculate


def gross_margin(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    if not {"gross_profit", "cost_of_revenue"} & data.reported_metrics:
        inputs.add(data.flow("gross_profit", period, view), "period")
        return _not_applicable(inputs, "gross_margin", "cost_of_revenue_not_reported")
    return _margin("gross_margin", "gross_profit")(data, period, view)


def return_on_assets(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    income = inputs.add(data.flow("net_income", period, _flow_view(view)), "period")
    average = _average_balance(data, inputs, "total_assets", period)
    return _divide(
        inputs, "return_on_assets", income, average, negative_reason="non_positive_average_assets"
    )


def return_on_equity(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    income = inputs.add(data.flow("net_income", period, _flow_view(view)), "period")
    average = _average_balance(data, inputs, "stockholders_equity", period)
    return _divide(
        inputs, "return_on_equity", income, average, negative_reason="non_positive_average_equity"
    )


# --------------------------------------------------------------------------- liquidity


def current_ratio(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    assets = inputs.add(data.balance("current_assets", period), "period_end")
    liabilities = inputs.add(data.balance("current_liabilities", period), "period_end")
    if not {"current_assets", "current_liabilities"} <= data.reported_metrics:
        return _not_applicable(inputs, "current_ratio", "unclassified_balance_sheet")
    return _divide(inputs, "current_ratio", assets, liabilities)


def quick_ratio(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    cash = inputs.add(data.balance("cash_and_equivalents", period), "period_end")
    investments = inputs.add(
        data.balance("short_term_investments", period), "period_end", optional=True
    )
    receivables = inputs.add(data.balance("receivables", period), "period_end")
    liabilities = inputs.add(data.balance("current_liabilities", period), "period_end")
    if "current_liabilities" not in data.reported_metrics:
        return _not_applicable(inputs, "quick_ratio", "unclassified_balance_sheet")
    if inputs.problem is not None or cash is None or receivables is None:
        return inputs.unavailable("quick_ratio")
    numerator = cash + receivables + (investments if investments is not None else ZERO)
    return _divide(inputs, "quick_ratio", numerator, liabilities)


# --------------------------------------------------------------------------- leverage


def debt_to_equity(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    short = inputs.add(data.balance("short_term_debt", period), "period_end", optional=True)
    long = inputs.add(data.balance("long_term_debt", period), "period_end", optional=True)
    equity = inputs.add(data.balance("stockholders_equity", period), "period_end")
    if inputs.problem is not None:
        return inputs.unavailable("debt_to_equity")
    if short is None and long is None:
        return inputs.result(
            "debt_to_equity", MetricStatus.UNAVAILABLE, reason="missing_input:total_debt"
        )
    debt = (short if short is not None else ZERO) + (long if long is not None else ZERO)
    return _divide(inputs, "debt_to_equity", debt, equity, negative_reason="non_positive_equity")


def debt_ratio(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    liabilities = inputs.add(data.balance("total_liabilities", period), "period_end")
    assets = inputs.add(data.balance("total_assets", period), "period_end")
    return _divide(inputs, "debt_ratio", liabilities, assets, negative_reason="non_positive_assets")


# --------------------------------------------------------------------------- efficiency


def asset_turnover(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    revenue = inputs.add(data.flow("revenue", period, _flow_view(view)), "period")
    average = _average_balance(data, inputs, "total_assets", period)
    return _divide(
        inputs, "asset_turnover", revenue, average, negative_reason="non_positive_average_assets"
    )


def inventory_turnover(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    cost = inputs.add(data.flow("cost_of_revenue", period, _flow_view(view)), "period")
    average = _average_balance(data, inputs, "inventory", period)
    if "inventory" not in data.reported_metrics:
        return _not_applicable(inputs, "inventory_turnover", "inventory_not_reported")
    return _divide(
        inputs,
        "inventory_turnover",
        cost,
        average,
        negative_reason="non_positive_average_inventory",
    )


# --------------------------------------------------------------------------- growth


def _growth(metric_id: str, line_item: str) -> Calculator:
    def calculate(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
        inputs = _Inputs(period)
        current = inputs.add(data.flow(line_item, period, view), "period")
        prior = inputs.add(data.flow(line_item, period.year_earlier(), view), "prior_period")
        if inputs.problem is not None or current is None or prior is None:
            return inputs.unavailable(metric_id)
        if prior == ZERO:
            return inputs.result(metric_id, MetricStatus.NOT_MEANINGFUL, reason="zero_denominator")
        if prior < ZERO:
            return inputs.result(
                metric_id, MetricStatus.NOT_MEANINGFUL, reason="non_positive_prior_period"
            )
        return inputs.result(metric_id, MetricStatus.OK, value=(current - prior) / prior)

    return calculate


# --------------------------------------------------------------------------- cash flow


def free_cash_flow(data: CompanyFinancials, period: PeriodKey, view: View) -> MetricResult:
    inputs = _Inputs(period)
    value = inputs.add(data.flow("free_cash_flow", period, view), "period")
    if value is None:
        return inputs.unavailable("free_cash_flow")
    return inputs.result("free_cash_flow", MetricStatus.OK, value=value)


Calculator = Callable[[CompanyFinancials, PeriodKey, View], MetricResult]

CALCULATORS: dict[str, Calculator] = {
    "gross_margin": gross_margin,
    "operating_margin": _margin("operating_margin", "operating_income"),
    "net_profit_margin": _margin("net_profit_margin", "net_income"),
    "return_on_assets": return_on_assets,
    "return_on_equity": return_on_equity,
    "current_ratio": current_ratio,
    "quick_ratio": quick_ratio,
    "debt_to_equity": debt_to_equity,
    "debt_ratio": debt_ratio,
    "asset_turnover": asset_turnover,
    "inventory_turnover": inventory_turnover,
    "revenue_growth": _growth("revenue_growth", "revenue"),
    "operating_income_growth": _growth("operating_income_growth", "operating_income"),
    "net_income_growth": _growth("net_income_growth", "net_income"),
    "free_cash_flow": free_cash_flow,
    "operating_cash_flow_margin": _margin("operating_cash_flow_margin", "operating_cash_flow"),
    "free_cash_flow_margin": _margin("free_cash_flow_margin", "free_cash_flow"),
}


def calculate(
    data: CompanyFinancials, metric_id: str, period: PeriodKey, view: View
) -> MetricResult:
    return CALCULATORS[metric_id](data, period, view)


def calculate_all(
    data: CompanyFinancials,
    metric_ids: Sequence[str],
    periods: Sequence[PeriodKey],
    view: View,
) -> dict[str, list[MetricResult]]:
    return {
        metric_id: [calculate(data, metric_id, period, view) for period in periods]
        for metric_id in metric_ids
    }
