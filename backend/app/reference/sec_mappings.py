"""Standardized financial metrics and the SEC XBRL concepts mapped to them.

This module is the version-controlled mapping registry. Each mapping states the accounting
meaning it relies on. A concept is mapped only when its taxonomy definition matches the
standardized metric; concepts that merely *look* similar are listed as ``excluded`` with the
reason, so the data-quality report can tell "deliberately not mapped" from "unknown".

Rules (see docs/FINANCIAL_METHODOLOGY.md §2 and docs/SEC_INGESTION.md):

* For one company, metric and period, the highest-priority ``active`` concept that has a fact
  for that exact period wins. Alternative concepts are never summed or blended.
* A mapping only applies to facts whose unit matches ``unit_kind`` and whose period shape
  matches ``period_type``. Anything else stays a raw fact and is reported, not coerced.
* Changing a mapping (adding, removing, re-prioritising, changing an applicability rule) means
  bumping ``MAPPING_VERSION`` and ``NORMALIZATION_VERSION`` in the same change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

# Version of the concept-mapping table below.
MAPPING_VERSION = "2026.12.2"
# Version of the whole normalization procedure (mappings + period rules + selection policy).
# Recorded on every normalized fact; re-processing with a new version creates new rows.
NORMALIZATION_VERSION = "sec-norm-1.1.0"

Statement = Literal["income_statement", "balance_sheet", "cash_flow_statement"]
PeriodType = Literal["duration", "instant"]
UnitKind = Literal["currency", "currency_per_share", "shares", "pure"]
MappingStatus = Literal["active", "excluded"]

STATEMENTS: tuple[Statement, ...] = ("income_statement", "balance_sheet", "cash_flow_statement")

_CURRENCY = re.compile(r"^[A-Z]{3}$")
_CURRENCY_PER_SHARE = re.compile(r"^[A-Z]{3}/shares$")


def unit_kind_of(unit: str) -> UnitKind | None:
    """Classify an SEC unit string. Returns None for units FinSight does not interpret."""
    if _CURRENCY.match(unit):
        return "currency"
    if _CURRENCY_PER_SHARE.match(unit):
        return "currency_per_share"
    if unit == "shares":
        return "shares"
    if unit == "pure":
        return "pure"
    return None


def currency_of(unit: str) -> str | None:
    """ISO 4217 code carried by a currency or currency-per-share unit, else None."""
    if _CURRENCY.match(unit):
        return unit
    if _CURRENCY_PER_SHARE.match(unit):
        return unit.split("/", 1)[0]
    return None


@dataclass(frozen=True)
class MetricDefinition:
    code: str
    display_name: str
    statement: Statement
    period_type: PeriodType
    unit_kind: UnitKind
    # Additive flows can be differenced (Q2 = 6M YTD - Q1). Per-share amounts cannot.
    additive: bool
    description: str
    # How the metric is derived when no concept reports it directly (None: never derived).
    derivation: str | None = None


@dataclass(frozen=True)
class ConceptMapping:
    metric: str
    taxonomy: str
    concept: str
    priority: int
    status: MappingStatus
    accounting_meaning: str
    applicability_notes: str = ""
    mapping_version: str = MAPPING_VERSION


_METRICS: tuple[MetricDefinition, ...] = (
    # Income statement (durations)
    MetricDefinition(
        "revenue",
        "Revenue",
        "income_statement",
        "duration",
        "currency",
        True,
        "Total revenue recognized in the period.",
    ),
    MetricDefinition(
        "cost_of_revenue",
        "Cost of revenue",
        "income_statement",
        "duration",
        "currency",
        True,
        "Cost of goods and services sold that relate to revenue of the period.",
    ),
    MetricDefinition(
        "gross_profit",
        "Gross profit",
        "income_statement",
        "duration",
        "currency",
        True,
        "Revenue less cost of revenue.",
        derivation="revenue - cost_of_revenue, only when both are available for the same "
        "period, unit and frequency and gross profit is not reported directly",
    ),
    MetricDefinition(
        "operating_expenses",
        "Operating expenses",
        "income_statement",
        "duration",
        "currency",
        True,
        "Operating expenses as reported in the OperatingExpenses element. Whether it includes "
        "cost of revenue depends on the filer's presentation.",
    ),
    MetricDefinition(
        "operating_income",
        "Operating income",
        "income_statement",
        "duration",
        "currency",
        True,
        "Operating income or loss.",
    ),
    MetricDefinition(
        "pretax_income",
        "Pretax income",
        "income_statement",
        "duration",
        "currency",
        True,
        "Income or loss from continuing operations before income taxes.",
    ),
    MetricDefinition(
        "income_tax_expense",
        "Income tax expense",
        "income_statement",
        "duration",
        "currency",
        True,
        "Income tax expense (benefit) for the period.",
    ),
    MetricDefinition(
        "net_income",
        "Net income",
        "income_statement",
        "duration",
        "currency",
        True,
        "Net income or loss attributable to the parent (excludes non-controlling interests).",
    ),
    MetricDefinition(
        "eps_basic",
        "Basic EPS",
        "income_statement",
        "duration",
        "currency_per_share",
        False,
        "Basic earnings per share as reported. Never computed or differenced by FinSight.",
    ),
    MetricDefinition(
        "eps_diluted",
        "Diluted EPS",
        "income_statement",
        "duration",
        "currency_per_share",
        False,
        "Diluted earnings per share as reported. Never computed or differenced by FinSight.",
    ),
    # Balance sheet (instants)
    MetricDefinition(
        "cash_and_equivalents",
        "Cash and cash equivalents",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Cash and cash equivalents at carrying value, excluding restricted cash.",
    ),
    MetricDefinition(
        "short_term_investments",
        "Short-term investments",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Investments classified as current (marketable securities expected to be sold or to "
        "mature within one year). Used as an optional input of the quick ratio.",
    ),
    MetricDefinition(
        "receivables",
        "Accounts receivable, net",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Trade accounts receivable due within one year, net of the allowance for credit losses.",
    ),
    MetricDefinition(
        "inventory",
        "Inventory",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Inventory net of valuation reserves (LIFO reserve and obsolescence).",
    ),
    MetricDefinition(
        "current_assets",
        "Current assets",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Total current assets (classified balance sheets only).",
    ),
    MetricDefinition(
        "total_assets",
        "Total assets",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Total assets.",
    ),
    MetricDefinition(
        "current_liabilities",
        "Current liabilities",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Total current liabilities (classified balance sheets only).",
    ),
    MetricDefinition(
        "total_liabilities",
        "Total liabilities",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Total liabilities as reported. Not derived in normalization version 1.",
    ),
    MetricDefinition(
        "stockholders_equity",
        "Stockholders' equity",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Stockholders' equity attributable to the parent (excludes non-controlling interests).",
    ),
    MetricDefinition(
        "short_term_debt",
        "Short-term debt",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Debt due within one year, including current maturities of long-term debt, as "
        "reported in the DebtCurrent element.",
    ),
    MetricDefinition(
        "long_term_debt",
        "Long-term debt",
        "balance_sheet",
        "instant",
        "currency",
        False,
        "Long-term debt excluding current maturities.",
    ),
    # Cash flow statement (durations; year-to-date in most 10-Q filings)
    MetricDefinition(
        "operating_cash_flow",
        "Operating cash flow",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Net cash provided by (used in) operating activities, including discontinued operations.",
    ),
    MetricDefinition(
        "investing_cash_flow",
        "Investing cash flow",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Net cash provided by (used in) investing activities.",
    ),
    MetricDefinition(
        "financing_cash_flow",
        "Financing cash flow",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Net cash provided by (used in) financing activities.",
    ),
    MetricDefinition(
        "capital_expenditures",
        "Capital expenditures",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Cash paid to acquire property, plant and equipment, as reported (a positive number "
        "is an outflow).",
    ),
    MetricDefinition(
        "depreciation_and_amortization",
        "Depreciation and amortization",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Depreciation, depletion and amortization expense recognized in the period.",
    ),
    MetricDefinition(
        "free_cash_flow",
        "Free cash flow",
        "cash_flow_statement",
        "duration",
        "currency",
        True,
        "Operating cash flow less capital expenditures (narrow PP&E definition).",
        derivation="operating_cash_flow - capital_expenditures, only when both are available "
        "for the same period, unit and frequency",
    ),
)

_GAAP = "us-gaap"

_MAPPINGS: tuple[ConceptMapping, ...] = (
    # --- revenue ---
    ConceptMapping(
        "revenue",
        _GAAP,
        "Revenues",
        1,
        "active",
        "Total revenue recognized from all sources (goods, services, leases, interest, other).",
        "Preferred when present because it is the total; some filers also report contract "
        "revenue separately as a component.",
    ),
    ConceptMapping(
        "revenue",
        _GAAP,
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        2,
        "active",
        "Revenue from contracts with customers under ASC 606, excluding taxes collected for "
        "governments.",
        "Used as total revenue when Revenues is not reported for the period, which is how most "
        "filers present revenue after ASC 606 adoption (2018).",
    ),
    ConceptMapping(
        "revenue",
        _GAAP,
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        3,
        "active",
        "ASC 606 contract revenue including taxes assessed by governments (e.g. excise taxes).",
        "Gross-of-tax presentation; recorded concept tells the user which basis was used.",
    ),
    ConceptMapping(
        "revenue",
        _GAAP,
        "SalesRevenueNet",
        4,
        "active",
        "Net sales revenue (pre-ASC 606 element, deprecated from the 2018 taxonomy).",
        "Covers historical periods before ASC 606 adoption.",
    ),
    ConceptMapping(
        "revenue",
        _GAAP,
        "SalesRevenueGoodsNet",
        0,
        "excluded",
        "Revenue from goods only.",
        "A component of revenue, not the total; not mapped.",
    ),
    ConceptMapping(
        "revenue",
        _GAAP,
        "SalesRevenueServicesNet",
        0,
        "excluded",
        "Revenue from services only.",
        "A component of revenue, not the total; not mapped.",
    ),
    # --- cost of revenue ---
    ConceptMapping(
        "cost_of_revenue",
        _GAAP,
        "CostOfRevenue",
        1,
        "active",
        "Total costs related to goods produced and sold and services rendered.",
    ),
    ConceptMapping(
        "cost_of_revenue",
        _GAAP,
        "CostOfGoodsAndServicesSold",
        2,
        "active",
        "Cost of product sold and service rendered (ASC 606-era element for the total).",
    ),
    ConceptMapping(
        "cost_of_revenue",
        _GAAP,
        "CostOfGoodsSold",
        3,
        "active",
        "Cost of goods sold (pre-2018 element used by goods-only sellers).",
        "Only reached when neither total element is reported for the period.",
    ),
    ConceptMapping(
        "cost_of_revenue",
        _GAAP,
        "CostOfServices",
        0,
        "excluded",
        "Cost of services only.",
        "A component of cost of revenue for mixed goods/services filers; not mapped.",
    ),
    # --- gross profit ---
    ConceptMapping(
        "gross_profit",
        _GAAP,
        "GrossProfit",
        1,
        "active",
        "Aggregate revenue less cost of goods and services sold.",
    ),
    # --- operating expenses ---
    ConceptMapping(
        "operating_expenses",
        _GAAP,
        "OperatingExpenses",
        1,
        "active",
        "Generally recurring costs associated with normal operations, as presented by the filer.",
        "Some filers include cost of revenue in this element; FinSight does not adjust it.",
    ),
    ConceptMapping(
        "operating_expenses",
        _GAAP,
        "CostsAndExpenses",
        0,
        "excluded",
        "Total costs and expenses, including cost of revenue.",
        "Different scope from operating expenses; not mapped.",
    ),
    # --- operating income ---
    ConceptMapping(
        "operating_income",
        _GAAP,
        "OperatingIncomeLoss",
        1,
        "active",
        "Net result after deducting operating expenses from operating revenues.",
    ),
    # --- pretax income ---
    ConceptMapping(
        "pretax_income",
        _GAAP,
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        1,
        "active",
        "Income from continuing operations before income taxes, extraordinary items and "
        "non-controlling interest; includes equity-method income.",
    ),
    ConceptMapping(
        "pretax_income",
        _GAAP,
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        2,
        "active",
        "Income from continuing operations before income taxes, non-controlling interest and "
        "equity-method income.",
        "Used when the filer presents pretax income before equity-method results; the recorded "
        "concept shows which basis applies.",
    ),
    # --- income tax ---
    ConceptMapping(
        "income_tax_expense",
        _GAAP,
        "IncomeTaxExpenseBenefit",
        1,
        "active",
        "Current and deferred income tax expense (benefit) attributable to continuing operations.",
    ),
    # --- net income ---
    ConceptMapping(
        "net_income",
        _GAAP,
        "NetIncomeLoss",
        1,
        "active",
        "Net income or loss attributable to the parent.",
    ),
    ConceptMapping(
        "net_income",
        _GAAP,
        "ProfitLoss",
        0,
        "excluded",
        "Net income including the portion attributable to non-controlling interests.",
        "Different scope from net income attributable to the parent; not mapped.",
    ),
    ConceptMapping(
        "net_income",
        _GAAP,
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        0,
        "excluded",
        "Net income after preferred dividends and other adjustments, used for basic EPS.",
        "Different scope from net income; not mapped.",
    ),
    # --- EPS ---
    ConceptMapping(
        "eps_basic",
        _GAAP,
        "EarningsPerShareBasic",
        1,
        "active",
        "Net income per weighted-average basic share outstanding.",
    ),
    ConceptMapping(
        "eps_basic",
        _GAAP,
        "EarningsPerShareBasicAndDiluted",
        2,
        "active",
        "Single EPS figure reported when basic and diluted EPS are equal.",
        "Applies to both basic and diluted EPS by definition of the element.",
    ),
    ConceptMapping(
        "eps_diluted",
        _GAAP,
        "EarningsPerShareDiluted",
        1,
        "active",
        "Net income per weighted-average diluted share outstanding.",
    ),
    ConceptMapping(
        "eps_diluted",
        _GAAP,
        "EarningsPerShareBasicAndDiluted",
        2,
        "active",
        "Single EPS figure reported when basic and diluted EPS are equal.",
        "Applies to both basic and diluted EPS by definition of the element.",
    ),
    # --- cash ---
    ConceptMapping(
        "cash_and_equivalents",
        _GAAP,
        "CashAndCashEquivalentsAtCarryingValue",
        1,
        "active",
        "Cash and short-term, highly liquid investments readily convertible to cash.",
    ),
    ConceptMapping(
        "cash_and_equivalents",
        _GAAP,
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        0,
        "excluded",
        "Cash and equivalents including restricted cash (cash-flow statement total).",
        "Includes restricted cash; not mapped.",
    ),
    ConceptMapping(
        "cash_and_equivalents",
        _GAAP,
        "Cash",
        0,
        "excluded",
        "Cash only, without cash equivalents (common for banks).",
        "Narrower scope; not mapped.",
    ),
    # --- short-term investments ---
    ConceptMapping(
        "short_term_investments",
        _GAAP,
        "ShortTermInvestments",
        1,
        "active",
        "Investments, including marketable securities, classified as current assets.",
    ),
    ConceptMapping(
        "short_term_investments",
        _GAAP,
        "MarketableSecuritiesCurrent",
        2,
        "active",
        "Debt and equity securities classified as current assets.",
        "Used when ShortTermInvestments is not reported for the period.",
    ),
    # --- receivables ---
    ConceptMapping(
        "receivables",
        _GAAP,
        "AccountsReceivableNetCurrent",
        1,
        "active",
        "Amounts due from customers within one year, net of the allowance for credit losses.",
    ),
    ConceptMapping(
        "receivables",
        _GAAP,
        "ReceivablesNetCurrent",
        0,
        "excluded",
        "All current receivables, including non-trade receivables, net of allowances.",
        "Broader than trade receivables; mapping it would overstate the quick ratio "
        "numerator relative to filers that report trade receivables only.",
    ),
    # --- inventory ---
    ConceptMapping(
        "inventory",
        _GAAP,
        "InventoryNet",
        1,
        "active",
        "Inventory at the lower of cost and net realizable value, net of reserves.",
    ),
    ConceptMapping(
        "inventory",
        _GAAP,
        "InventoryGross",
        0,
        "excluded",
        "Inventory before valuation reserves.",
        "Gross of reserves; not comparable with the carrying amount; not mapped.",
    ),
    # --- assets / liabilities / equity ---
    ConceptMapping(
        "current_assets",
        _GAAP,
        "AssetsCurrent",
        1,
        "active",
        "Assets expected to be realized or consumed within one year or the operating cycle.",
        "Unclassified balance sheets (banks, insurers) do not report it; it is unavailable, "
        "not zero.",
    ),
    ConceptMapping(
        "total_assets",
        _GAAP,
        "Assets",
        1,
        "active",
        "Total assets recognized on the balance sheet.",
    ),
    ConceptMapping(
        "current_liabilities",
        _GAAP,
        "LiabilitiesCurrent",
        1,
        "active",
        "Obligations due within one year or the operating cycle.",
    ),
    ConceptMapping(
        "total_liabilities",
        _GAAP,
        "Liabilities",
        1,
        "active",
        "Total liabilities recognized on the balance sheet.",
        "Not derived from LiabilitiesAndStockholdersEquity in version 1: temporary (mezzanine) "
        "equity and non-controlling interests make the subtraction unreliable.",
    ),
    ConceptMapping(
        "stockholders_equity",
        _GAAP,
        "StockholdersEquity",
        1,
        "active",
        "Total equity attributable to the parent.",
    ),
    ConceptMapping(
        "stockholders_equity",
        _GAAP,
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        0,
        "excluded",
        "Total equity including non-controlling interests.",
        "Different scope from parent equity; not mapped.",
    ),
    # --- debt ---
    ConceptMapping(
        "short_term_debt",
        _GAAP,
        "DebtCurrent",
        1,
        "active",
        "Short-term borrowings plus current maturities of long-term debt and finance leases.",
    ),
    ConceptMapping(
        "short_term_debt",
        _GAAP,
        "ShortTermBorrowings",
        0,
        "excluded",
        "Short-term borrowings only, excluding current maturities of long-term debt.",
        "A component of short-term debt; summing components risks double counting.",
    ),
    ConceptMapping(
        "short_term_debt",
        _GAAP,
        "LongTermDebtCurrent",
        0,
        "excluded",
        "Current maturities of long-term debt only.",
        "A component of short-term debt; not mapped.",
    ),
    ConceptMapping(
        "long_term_debt",
        _GAAP,
        "LongTermDebtNoncurrent",
        1,
        "active",
        "Long-term debt excluding amounts due within one year.",
    ),
    ConceptMapping(
        "long_term_debt",
        _GAAP,
        "LongTermDebt",
        0,
        "excluded",
        "Long-term debt including current maturities.",
        "Includes the current portion; not mapped to the non-current metric.",
    ),
    # --- cash flows ---
    ConceptMapping(
        "operating_cash_flow",
        _GAAP,
        "NetCashProvidedByUsedInOperatingActivities",
        1,
        "active",
        "Net cash from operating activities, including discontinued operations.",
    ),
    ConceptMapping(
        "operating_cash_flow",
        _GAAP,
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        0,
        "excluded",
        "Operating cash flow from continuing operations only.",
        "Excludes discontinued operations; not mapped.",
    ),
    ConceptMapping(
        "investing_cash_flow",
        _GAAP,
        "NetCashProvidedByUsedInInvestingActivities",
        1,
        "active",
        "Net cash from investing activities, including discontinued operations.",
    ),
    ConceptMapping(
        "financing_cash_flow",
        _GAAP,
        "NetCashProvidedByUsedInFinancingActivities",
        1,
        "active",
        "Net cash from financing activities, including discontinued operations.",
    ),
    ConceptMapping(
        "capital_expenditures",
        _GAAP,
        "PaymentsToAcquirePropertyPlantAndEquipment",
        1,
        "active",
        "Cash outflow to acquire long-lived physical assets used in operations.",
    ),
    ConceptMapping(
        "capital_expenditures",
        _GAAP,
        "PaymentsToAcquireProductiveAssets",
        0,
        "excluded",
        "Cash outflow for PP&E and intangible assets combined.",
        "Broader scope than PP&E capital expenditures; not mapped.",
    ),
    ConceptMapping(
        "depreciation_and_amortization",
        _GAAP,
        "DepreciationDepletionAndAmortization",
        1,
        "active",
        "Depreciation, depletion and amortization expense recognized in the period.",
        "Depletion is non-zero only for natural-resource filers.",
    ),
    ConceptMapping(
        "depreciation_and_amortization",
        _GAAP,
        "DepreciationAndAmortization",
        2,
        "active",
        "Depreciation and amortization expense recognized in the period.",
    ),
    ConceptMapping(
        "depreciation_and_amortization",
        _GAAP,
        "Depreciation",
        0,
        "excluded",
        "Depreciation only, without amortization.",
        "Narrower scope; not mapped.",
    ),
)

METRICS: MappingProxyType[str, MetricDefinition] = MappingProxyType(
    {metric.code: metric for metric in _METRICS}
)
CONCEPT_MAPPINGS: tuple[ConceptMapping, ...] = _MAPPINGS


def active_mappings_for(metric: str) -> list[ConceptMapping]:
    """Active mappings for one metric, highest priority (lowest number) first."""
    return sorted(
        (m for m in _MAPPINGS if m.metric == metric and m.status == "active"),
        key=lambda m: m.priority,
    )


def mapped_concepts() -> frozenset[tuple[str, str]]:
    """(taxonomy, concept) pairs with at least one active mapping."""
    return frozenset((m.taxonomy, m.concept) for m in _MAPPINGS if m.status == "active")


def excluded_concepts() -> MappingProxyType[tuple[str, str], str]:
    """(taxonomy, concept) pairs deliberately not mapped, with the reason."""
    active = mapped_concepts()
    return MappingProxyType(
        {
            (m.taxonomy, m.concept): m.applicability_notes or m.accounting_meaning
            for m in _MAPPINGS
            if m.status == "excluded" and (m.taxonomy, m.concept) not in active
        }
    )


def metrics_for_concept(taxonomy: str, concept: str) -> list[ConceptMapping]:
    return [
        m
        for m in _MAPPINGS
        if m.taxonomy == taxonomy and m.concept == concept and m.status == "active"
    ]
