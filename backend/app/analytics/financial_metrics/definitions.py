"""Central registry of financial metric definitions.

Definitions only: the calculators are in ``calculators.py``. Each definition mirrors
docs/FINANCIAL_METHODOLOGY.md §3; tests check that the referenced sections exist, that every
input names a normalized metric (app/reference/sec_mappings.py), and that every definition
has a calculator.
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
    EFFICIENCY = "efficiency"
    GROWTH = "growth"
    CASH_FLOW = "cash_flow"


class MetricUnit(StrEnum):
    RATIO = "ratio"
    CURRENCY = "currency"


class DisplayFormat(StrEnum):
    """How the UI presents a value. Calculation is unaffected: values stay exact decimals."""

    PERCENT = "percent"
    MULTIPLE = "multiple"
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
    def display_format(self) -> DisplayFormat:
        if self.unit is MetricUnit.CURRENCY:
            return DisplayFormat.CURRENCY
        if self.unit_description == _TIMES:
            return DisplayFormat.MULTIPLE
        return DisplayFormat.PERCENT

    @property
    def methodology_reference(self) -> str:
        return f"{METHODOLOGY_DOC}#{self.methodology_section}"


_FRACTION = "Decimal fraction (0.253 means 25.3%)."
_TIMES = "Multiple, expressed as a decimal (1.5 means 1.5×)."
_USD = "Reporting currency (USD in v0.1)."
_NEG_REVENUE = "Not meaningful when revenue is zero or negative."

_REVENUE = MetricInput("revenue", "Revenue", InputBasis.PERIOD)
_NET_INCOME = MetricInput("net_income", "Net income attributable to parent", InputBasis.PERIOD)

_GROWTH_NOTES = (
    "Annual view compares fiscal year over fiscal year.",
    "Quarterly view compares with the same fiscal quarter of the prior year, not the "
    "preceding quarter, to avoid seasonality. The TTM view compares with the trailing twelve "
    "months one year earlier.",
)
_RETURN_NOTES_QUARTERLY = (
    "Quarterly and TTM views use the trailing-twelve-month flow and the average of the balance "
    "one year earlier (the start of the window) and at the period end."
)
_EQUITY = MetricInput(
    "stockholders_equity", "Stockholders' equity attributable to parent", InputBasis.PERIOD_END
)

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
        calculation_notes=_GROWTH_NOTES,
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
            "Total debt / Stockholders' equity, where Total debt = Short-term debt (debt due "
            "within one year, including current maturities) + Long-term debt (non-current)"
        ),
        required_inputs=(
            MetricInput("short_term_debt", "Short-term debt", InputBasis.PERIOD_END, True),
            MetricInput("long_term_debt", "Long-term debt", InputBasis.PERIOD_END, True),
            _EQUITY,
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=(
            "Total debt sums the debt components that are reported; if none is reported, the "
            "metric is unavailable (debt is never assumed to be zero). A component that is not "
            "reported is listed as not reported in the result.",
            "Equity is stockholders' equity attributable to the parent; non-controlling "
            "interests are excluded.",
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
            _RETURN_NOTES_QUARTERLY,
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
                "stockholders_equity", "Equity attributable to parent", InputBasis.AVERAGE_BALANCE
            ),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Average equity = (opening balance + closing balance) / 2.",
            _RETURN_NOTES_QUARTERLY,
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
                "free_cash_flow",
                "Free cash flow (operating cash flow − capital expenditures)",
                InputBasis.PERIOD,
            ),
        ),
        unit=MetricUnit.CURRENCY,
        unit_description=_USD,
        calculation_notes=(
            "Capital expenditures are stored as a positive outflow and subtracted. The "
            "subtraction happens in normalization, so the value links to both source facts.",
            "Quarterly values for Q2 and Q3 are derived from year-to-date filings by differencing.",
        ),
        limitations=(
            "Uses the narrow definition (PP&E only); capitalized software and acquisitions are "
            "not deducted, so values differ from some data vendors.",
        ),
        methodology_section="36-cash-flow",
    ),
    MetricDefinition(
        id="debt_ratio",
        display_name="Debt ratio",
        category=MetricCategory.LEVERAGE,
        description="Share of assets financed by liabilities of any kind.",
        formula="Total liabilities / Total assets",
        required_inputs=(
            MetricInput("total_liabilities", "Total liabilities", InputBasis.PERIOD_END),
            MetricInput("total_assets", "Total assets", InputBasis.PERIOD_END),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Uses total liabilities as reported. It is not derived from liabilities-and-equity "
            "minus equity, so companies that do not report total liabilities have no value.",
        ),
        limitations=(
            "Not meaningful when total assets are zero or negative.",
            "Here 'debt ratio' means liabilities / assets (a common textbook definition), "
            "unlike debt-to-equity, which uses interest-bearing debt only.",
        ),
        methodology_section="33-leverage",
    ),
    MetricDefinition(
        id="asset_turnover",
        display_name="Asset turnover",
        category=MetricCategory.EFFICIENCY,
        description="Revenue generated per unit of assets employed.",
        formula="Revenue / Average total assets",
        required_inputs=(
            _REVENUE,
            MetricInput("total_assets", "Total assets", InputBasis.AVERAGE_BALANCE),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=(
            "Average total assets = (opening balance + closing balance) / 2.",
            _RETURN_NOTES_QUARTERLY,
        ),
        limitations=(
            "Not meaningful when average total assets are zero or negative.",
            "Asset-light and asset-heavy industries differ structurally; compare within an "
            "industry.",
        ),
        methodology_section="34-efficiency",
    ),
    MetricDefinition(
        id="inventory_turnover",
        display_name="Inventory turnover",
        category=MetricCategory.EFFICIENCY,
        description="How many times average inventory is sold through in a year.",
        formula="Cost of revenue / Average inventory",
        required_inputs=(
            MetricInput("cost_of_revenue", "Cost of revenue", InputBasis.PERIOD),
            MetricInput("inventory", "Inventory", InputBasis.AVERAGE_BALANCE),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_TIMES,
        calculation_notes=(
            "Average inventory = (opening balance + closing balance) / 2.",
            _RETURN_NOTES_QUARTERLY,
        ),
        limitations=(
            "Not applicable to companies that do not report inventory (most service companies).",
            "Not meaningful when average inventory is zero or negative.",
            "LIFO and FIFO inventories are not comparable without the LIFO reserve, which is "
            "not used.",
        ),
        methodology_section="34-efficiency",
    ),
    MetricDefinition(
        id="operating_income_growth",
        display_name="Operating income growth",
        category=MetricCategory.GROWTH,
        description="Change in operating income relative to the comparable prior period.",
        formula="(Operating income_t − Operating income_t−1) / Operating income_t−1",
        required_inputs=(
            MetricInput("operating_income", "Operating income", InputBasis.PERIOD),
            MetricInput(
                "operating_income",
                "Operating income, comparable prior period",
                InputBasis.PRIOR_PERIOD,
            ),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=_GROWTH_NOTES,
        limitations=(
            "Not meaningful when prior-period operating income is zero or negative: a move "
            "from a loss to a profit has no meaningful percentage.",
        ),
        methodology_section="35-growth",
    ),
    MetricDefinition(
        id="net_income_growth",
        display_name="Net income growth",
        category=MetricCategory.GROWTH,
        description="Change in net income attributable to the parent relative to the "
        "comparable prior period.",
        formula="(Net income_t − Net income_t−1) / Net income_t−1",
        required_inputs=(
            _NET_INCOME,
            MetricInput(
                "net_income",
                "Net income attributable to parent, comparable prior period",
                InputBasis.PRIOR_PERIOD,
            ),
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=_GROWTH_NOTES,
        limitations=(
            "Not meaningful when prior-period net income is zero or negative.",
            "One-off items can dominate a single period.",
        ),
        methodology_section="35-growth",
    ),
    MetricDefinition(
        id="operating_cash_flow_margin",
        display_name="Operating cash flow margin",
        category=MetricCategory.CASH_FLOW,
        description="Share of revenue converted into operating cash flow.",
        formula="Operating cash flow / Revenue",
        required_inputs=(
            MetricInput(
                "operating_cash_flow", "Net cash from operating activities", InputBasis.PERIOD
            ),
            _REVENUE,
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=(
            "Operating cash flow includes discontinued operations, as reported in the cash flow "
            "statement total.",
        ),
        limitations=(_NEG_REVENUE, "Working-capital swings make single quarters volatile."),
        methodology_section="36-cash-flow",
    ),
    MetricDefinition(
        id="free_cash_flow_margin",
        display_name="Free cash flow margin",
        category=MetricCategory.CASH_FLOW,
        description="Share of revenue left as free cash flow.",
        formula="Free cash flow / Revenue",
        required_inputs=(
            MetricInput(
                "free_cash_flow",
                "Free cash flow (operating cash flow − capital expenditures)",
                InputBasis.PERIOD,
            ),
            _REVENUE,
        ),
        unit=MetricUnit.RATIO,
        unit_description=_FRACTION,
        calculation_notes=("Uses the narrow free cash flow definition (PP&E capex only).",),
        limitations=(_NEG_REVENUE,),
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
