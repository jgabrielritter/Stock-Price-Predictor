"""Central registry of financial metric definitions.

Definitions only: no values are computed here, and none are computed anywhere until Phase 3
has real SEC data to compute from. Each definition mirrors docs/FINANCIAL_METHODOLOGY.md;
tests/unit/test_metric_definitions.py checks that the referenced sections exist.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

METHODOLOGY_DOC = "docs/FINANCIAL_METHODOLOGY.md"


class MetricCategory(StrEnum):
    PROFITABILITY = "profitability"
    LIQUIDITY = "liquidity"
    LEVERAGE = "leverage"
    GROWTH = "growth"
    CASH_FLOW = "cash_flow"


class MetricUnit(StrEnum):
    RATIO = "ratio"
    CURRENCY = "currency"


class InputBasis(StrEnum):
    PERIOD = "period"
    PERIOD_END = "period_end"
    AVERAGE_BALANCE = "average_balance"
    PRIOR_PERIOD = "prior_period"


@dataclass(frozen=True)
class MetricInput:
    line_item: str
    display_name: str
    basis: InputBasis
    optional: bool = False


@dataclass(frozen=True)
class MetricDefinition:
    id: str
    display_name: str
    category: MetricCategory
    description: str
    formula: str
    required_inputs: tuple[MetricInput, ...]
    unit: MetricUnit
    unit_description: str
    calculation_notes: tuple[str, ...]
    limitations: tuple[str, ...]
    methodology_section: str

    @property
    def methodology_reference(self) -> str:
        return f"{METHODOLOGY_DOC}#{self.methodology_section}"


_FRACTION = "Decimal fraction (0.253 means 25.3%)."
_TIMES = "Multiple, expressed as a decimal (1.5 means 1.5×)."
_USD = "Reporting currency (USD in v0.1)."
_NEG_REVENUE = "Not meaningful when revenue is zero or negative."

_REVENUE = MetricInput("revenue", "Revenue", InputBasis.PERIOD)
_NET_INCOME = MetricInput("net_income", "Net income attributable to parent", InputBasis.PERIOD)

_DEFINITIONS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        id="revenue_growth",
        display_name="Revenue growth",
        category=MetricCategory.GROWTH,
        description="Change in revenue relative to the comparable prior period.",
        formula="(Revenue_t − Revenue_t−1) / Revenue_t−1",
        required_inputs=(
            _REVENUE,
            MetricInput("revenue", "Revenue, comparable prior period", InputBasis.PRIOR_PERIOD),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Annual view compares fiscal year over fiscal year.",
            "Quarterly view compares with the same fiscal quarter of the prior year, not the "
            "preceding quarter, to avoid seasonality.",
        ),
        limitations=(
            "Not meaningful when prior-period revenue is zero or negative.",
            "Acquisitions, divestitures and accounting changes (e.g. ASC 606 adoption) can "
            "distort comparability.",
        ),
        methodology_section="35-growth",
    ),
    MetricDefinition(
        id="gross_margin",
        display_name="Gross margin",
        category=MetricCategory.PROFITABILITY,
        description="Share of revenue remaining after the direct cost of producing it.",
        formula="Gross profit / Revenue",
        required_inputs=(
            MetricInput("gross_profit", "Gross profit", InputBasis.PERIOD),
            _REVENUE,
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "If gross profit is not reported, it is derived as revenue − cost of revenue, "
            "only when both are reported for the same period, and flagged as derived.",
        ),
        limitations=(
            _NEG_REVENUE,
            "Not applicable to companies that do not report cost of revenue (many banks, "
            "insurers and REITs).",
            "Classification of costs between cost of revenue and operating expenses differs "
            "across companies.",
        ),
        methodology_section="31-profitability",
    ),
    MetricDefinition(
        id="operating_margin",
        display_name="Operating margin",
        category=MetricCategory.PROFITABILITY,
        description="Share of revenue remaining after operating costs, before interest and tax.",
        formula="Operating income / Revenue",
        required_inputs=(
            MetricInput("operating_income", "Operating income", InputBasis.PERIOD),
            _REVENUE,
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=("Uses operating income as reported (GAAP), not adjusted figures.",),
        limitations=(
            _NEG_REVENUE,
            "Some companies, notably financial institutions, do not report operating income.",
        ),
        methodology_section="31-profitability",
    ),
    MetricDefinition(
        id="net_profit_margin",
        display_name="Net profit margin",
        category=MetricCategory.PROFITABILITY,
        description="Share of revenue that becomes net income attributable to the parent.",
        formula="Net income attributable to parent / Revenue",
        required_inputs=(_NET_INCOME, _REVENUE),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Uses net income attributable to the parent company, excluding non-controlling "
            "interests.",
        ),
        limitations=(
            _NEG_REVENUE,
            "One-off items (impairments, tax changes, disposals) can dominate a single period.",
        ),
        methodology_section="31-profitability",
    ),
    MetricDefinition(
        id="current_ratio",
        display_name="Current ratio",
        category=MetricCategory.LIQUIDITY,
        description="Ability to cover obligations due within a year with current assets.",
        formula="Current assets / Current liabilities",
        required_inputs=(
            MetricInput("current_assets", "Current assets", InputBasis.PERIOD_END),
            MetricInput("current_liabilities", "Current liabilities", InputBasis.PERIOD_END),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=("Both balances are taken at the same balance-sheet date.",),
        limitations=(
            "Not applicable to unclassified balance sheets (banks, insurers, many REITs and "
            "utilities), which do not report current assets or liabilities.",
            "Not meaningful when current liabilities are zero.",
        ),
        methodology_section="32-liquidity",
    ),
    MetricDefinition(
        id="quick_ratio",
        display_name="Quick ratio",
        category=MetricCategory.LIQUIDITY,
        description="Ability to cover current liabilities with the most liquid assets only.",
        formula=(
            "(Cash and equivalents + Short-term investments + Accounts receivable, net) "
            "/ Current liabilities"
        ),
        required_inputs=(
            MetricInput("cash_and_equivalents", "Cash and cash equivalents", InputBasis.PERIOD_END),
            MetricInput(
                "short_term_investments",
                "Short-term investments",
                InputBasis.PERIOD_END,
                optional=True,
            ),
            MetricInput("receivables", "Accounts receivable, net", InputBasis.PERIOD_END),
            MetricInput("current_liabilities", "Current liabilities", InputBasis.PERIOD_END),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=(
            "Short-term investments is the only optional input: when not reported it is left "
            "out of the numerator and listed as not reported in the result.",
            "Missing cash or receivables makes the metric unavailable.",
        ),
        limitations=(
            "Not applicable to unclassified balance sheets.",
            "Not meaningful when current liabilities are zero.",
        ),
        methodology_section="32-liquidity",
    ),
    MetricDefinition(
        id="debt_to_equity",
        display_name="Debt-to-equity",
        category=MetricCategory.LEVERAGE,
        description="Interest-bearing debt relative to shareholders' equity.",
        formula=(
            "Total debt / Total equity, where Total debt = Short-term borrowings + Current "
            "portion of long-term debt + Long-term debt"
        ),
        required_inputs=(
            MetricInput("total_debt", "Total debt", InputBasis.PERIOD_END),
            MetricInput("total_equity", "Total equity", InputBasis.PERIOD_END),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=(
            "Total debt sums the debt components that are reported; if none is reported, the "
            "metric is unavailable (debt is never assumed to be zero).",
            "Operating lease liabilities are excluded.",
        ),
        limitations=(
            "Not meaningful when equity is zero or negative.",
            "Other sources define the ratio as total liabilities / equity; FinSight uses "
            "interest-bearing debt.",
        ),
        methodology_section="33-leverage",
    ),
    MetricDefinition(
        id="return_on_assets",
        display_name="Return on assets (ROA)",
        category=MetricCategory.PROFITABILITY,
        description="Net income generated per unit of assets employed.",
        formula="Net income attributable to parent / Average total assets",
        required_inputs=(
            _NET_INCOME,
            MetricInput("total_assets", "Total assets", InputBasis.AVERAGE_BALANCE),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Average total assets = (opening balance + closing balance) / 2.",
            "Quarterly views use trailing-twelve-month net income.",
        ),
        limitations=(
            "Not meaningful when average total assets are zero or negative.",
            "Requires the prior period's balance sheet; the first available period has no ROA.",
        ),
        methodology_section="31-profitability",
    ),
    MetricDefinition(
        id="return_on_equity",
        display_name="Return on equity (ROE)",
        category=MetricCategory.PROFITABILITY,
        description="Net income generated per unit of shareholders' equity.",
        formula="Net income attributable to parent / Average equity attributable to parent",
        required_inputs=(
            _NET_INCOME,
            MetricInput(
                "total_equity", "Equity attributable to parent", InputBasis.AVERAGE_BALANCE
            ),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Average equity = (opening balance + closing balance) / 2.",
            "Quarterly views use trailing-twelve-month net income.",
        ),
        limitations=(
            "Not meaningful when average equity is zero or negative; a negative-equity ROE is "
            "uninterpretable.",
            "Share buybacks shrink equity and can inflate ROE without improved profitability.",
        ),
        methodology_section="31-profitability",
    ),
    MetricDefinition(
        id="free_cash_flow",
        display_name="Free cash flow",
        category=MetricCategory.CASH_FLOW,
        description="Operating cash flow left after capital expenditure on property and equipment.",
        formula="Operating cash flow − Capital expenditures",
        required_inputs=(
            MetricInput(
                "operating_cash_flow", "Net cash from operating activities", InputBasis.PERIOD
            ),
            MetricInput(
                "capex", "Payments to acquire property, plant and equipment", InputBasis.PERIOD
            ),
        ),
        unit=MetricUnit.CURRENCY,
        unit_description=_USD,
        calculation_notes=(
            "Capital expenditures are stored as a positive outflow and subtracted.",
            "Quarterly values for Q2 and Q3 are derived from year-to-date filings by differencing.",
        ),
        limitations=(
            "Uses the narrow definition (PP&E only); capitalized software and acquisitions are "
            "not deducted, so values differ from some data vendors.",
        ),
        methodology_section="36-cash-flow",
    ),
)

METRIC_DEFINITIONS: MappingProxyType[str, MetricDefinition] = MappingProxyType(
    {definition.id: definition for definition in _DEFINITIONS}
)
if len(METRIC_DEFINITIONS) != len(_DEFINITIONS):
    raise RuntimeError("duplicate metric id in registry")


def get_metric_definition(metric_id: str) -> MetricDefinition | None:
    return METRIC_DEFINITIONS.get(metric_id)
