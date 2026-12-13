"""Company metric calculators checked against hand-computed values (FINANCIAL_METHODOLOGY §3).

The annual table uses the normalized values that the SYNTHETIC fixture company "Fixture
Devices Inc." produces for FY2024 (see tests/fixtures/sec/generate_fixtures.py). Expected
values were computed by hand as exact fractions; the table lists them to six decimals.
"""

from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from app.analytics.financial_data import CompanyFinancials, FactValue, PeriodKey, View
from app.analytics.financial_metrics import METRIC_DEFINITIONS
from app.analytics.financial_metrics.calculators import CALCULATORS, calculate
from app.analytics.results import MetricResult, MetricStatus
from app.reference.sec_mappings import METRICS

_ids = itertools.count(1)
M = Decimal(1_000_000)


def flow(
    metric: str,
    value: str | int | Decimal | None,
    fy: int,
    fp: str = "FY",
    *,
    frequency: str | None = None,
    end: date | None = None,
    currency: str = "USD",
    status: str = "valid",
) -> FactValue:
    frequency = frequency or ("annual" if fp == "FY" else "quarterly")
    return FactValue(
        id=next(_ids),
        metric=metric,
        frequency=frequency,
        fiscal_year=fy,
        fiscal_period=fp,
        period_start=date(fy - 1, 10, 1),
        period_end=end or date(fy, 9, 28),
        value=None if value is None else Decimal(str(value)),
        unit=currency,
        currency=currency,
        validation_status="invalid" if value is None else status,
        derivation="reported",
    )


def balance(
    metric: str, value: str | int | Decimal, fy: int, fp: str = "FY", *, currency: str = "USD"
) -> FactValue:
    return FactValue(
        id=next(_ids),
        metric=metric,
        frequency="point_in_time",
        fiscal_year=fy,
        fiscal_period=fp,
        period_start=None,
        period_end=date(fy, 9, 28),
        value=Decimal(str(value)),
        unit=currency,
        currency=currency,
        validation_status="valid",
        derivation="reported",
    )


def devices() -> CompanyFinancials:
    """Fixture Devices Inc. FY2023–FY2024, in millions of USD."""
    facts = [
        flow("revenue", Decimal("421.5") * M, 2024, status="warning"),  # restated by 10-K/A
        flow("revenue", 400 * M, 2023),
        flow("cost_of_revenue", 250 * M, 2024),
        flow("cost_of_revenue", 240 * M, 2023),
        flow("gross_profit", 170 * M, 2024),
        flow("gross_profit", 160 * M, 2023),
        flow("net_income", 30 * M, 2024),
        flow("net_income", -15 * M, 2023),
        flow("operating_cash_flow", 130 * M, 2024),
        flow("capital_expenditures", 22 * M, 2024),
        flow("free_cash_flow", 108 * M, 2024),
        balance("total_assets", 900 * M, 2023),
        balance("total_assets", 950 * M, 2024),
        balance("current_assets", 300 * M, 2024),
        balance("current_liabilities", 200 * M, 2024),
        balance("total_liabilities", 600 * M, 2024),
        balance("stockholders_equity", 330 * M, 2023),
        balance("stockholders_equity", 350 * M, 2024),
        balance("cash_and_equivalents", 80 * M, 2024),
        balance("long_term_debt", 110 * M, 2024),
        balance("short_term_debt", 15 * M, 2024),
        balance("receivables", 55 * M, 2023),
        balance("receivables", 60 * M, 2024),
        balance("inventory", 35 * M, 2023),
        balance("inventory", 45 * M, 2024),
    ]
    return CompanyFinancials("9990000001", facts)


FY2024 = PeriodKey(2024, "FY")


def run(
    data: CompanyFinancials, metric: str, period: PeriodKey = FY2024, view: View = "annual"
) -> MetricResult:
    return calculate(data, metric, period, view)


def assert_value(result: MetricResult, exact: Fraction, six_decimals: str) -> None:
    assert result.status is MetricStatus.OK, result
    assert result.value is not None
    assert result.value.quantize(Decimal("0.000001")) == Decimal(six_decimals)
    assert abs(Fraction(result.value) - exact) < Fraction(1, 10**20)


# --------------------------------------------------------------------------- registry


def test_display_formats() -> None:
    formats = {d.id: d.display_format.value for d in METRIC_DEFINITIONS.values()}
    assert formats["gross_margin"] == "percent"
    assert formats["current_ratio"] == formats["inventory_turnover"] == "multiple"
    assert formats["free_cash_flow"] == "currency"


def test_every_definition_has_a_calculator_and_known_inputs() -> None:
    assert set(CALCULATORS) == set(METRIC_DEFINITIONS)
    for definition in METRIC_DEFINITIONS.values():
        for item in definition.required_inputs:
            assert item.line_item in METRICS, (definition.id, item.line_item)


# --------------------------------------------------------------------------- annual table

ANNUAL_TABLE = [
    # metric, exact fraction, six decimals, hand computation
    ("gross_margin", Fraction(340, 843), "0.403321"),  # 170 / 421.5
    ("net_profit_margin", Fraction(20, 281), "0.071174"),  # 30 / 421.5
    ("return_on_assets", Fraction(6, 185), "0.032432"),  # 30 / ((900 + 950) / 2)
    ("return_on_equity", Fraction(3, 34), "0.088235"),  # 30 / ((330 + 350) / 2)
    ("current_ratio", Fraction(3, 2), "1.500000"),  # 300 / 200
    ("quick_ratio", Fraction(7, 10), "0.700000"),  # (80 + 60) / 200, no ST investments
    ("debt_to_equity", Fraction(5, 14), "0.357143"),  # (15 + 110) / 350
    ("debt_ratio", Fraction(12, 19), "0.631579"),  # 600 / 950
    ("asset_turnover", Fraction(843, 1850), "0.455676"),  # 421.5 / 925
    ("inventory_turnover", Fraction(25, 4), "6.250000"),  # 250 / ((35 + 45) / 2)
    ("revenue_growth", Fraction(43, 800), "0.053750"),  # (421.5 - 400) / 400
    ("operating_cash_flow_margin", Fraction(260, 843), "0.308422"),  # 130 / 421.5
    ("free_cash_flow_margin", Fraction(72, 281), "0.256228"),  # 108 / 421.5
    ("free_cash_flow", Fraction(108_000_000), "108000000.000000"),
]


@pytest.mark.parametrize(("metric", "exact", "six"), ANNUAL_TABLE)
def test_annual_values_match_hand_computation(metric: str, exact: Fraction, six: str) -> None:
    assert_value(run(devices(), metric), exact, six)


def test_annual_statuses_without_values() -> None:
    data = devices()
    operating = run(data, "operating_margin")
    assert operating.status is MetricStatus.UNAVAILABLE
    assert operating.reason == "missing_input:operating_income"
    growth = run(data, "net_income_growth")
    assert growth.status is MetricStatus.NOT_MEANINGFUL  # FY2023 was a loss
    assert growth.reason == "non_positive_prior_period"
    first_year_roa = run(data, "return_on_assets", PeriodKey(2023, "FY"))
    # FY2022 total assets (the opening balance) are not in the data.
    assert (first_year_roa.status, first_year_roa.reason) == (
        MetricStatus.UNAVAILABLE,
        "missing_input:total_assets",
    )


def test_inputs_are_listed_with_roles_and_fact_ids() -> None:
    result = run(devices(), "return_on_equity")
    roles = {(i.line_item, i.role): i for i in result.inputs}
    assert roles[("net_income", "period")].value == 30 * M
    assert roles[("stockholders_equity", "period_end")].value == 350 * M
    opening = roles[("stockholders_equity", "opening_balance")]
    assert (opening.value, opening.fiscal_year) == (330 * M, 2023)
    assert all(i.fact_ids and i.status == "used" for i in result.inputs)


def test_optional_input_is_shown_as_not_reported() -> None:
    result = run(devices(), "quick_ratio")
    investments = next(i for i in result.inputs if i.line_item == "short_term_investments")
    assert investments.status == "not_reported"
    assert investments.value is None


def test_values_are_unrounded_decimals() -> None:
    value = run(devices(), "return_on_equity").value
    assert isinstance(value, Decimal)
    assert len(value.as_tuple().digits) >= 20


# --------------------------------------------------------------------------- statuses


def company(*facts: FactValue) -> CompanyFinancials:
    return CompanyFinancials("9990000009", facts)


def test_negative_equity_makes_roe_and_debt_to_equity_not_meaningful() -> None:
    data = company(
        flow("net_income", -50, 2024),
        balance("stockholders_equity", -100, 2023),
        balance("stockholders_equity", -100, 2024),
        balance("long_term_debt", 300, 2024),
    )
    assert run(data, "return_on_equity").reason == "non_positive_average_equity"
    assert run(data, "debt_to_equity").reason == "non_positive_equity"


def test_zero_denominator_is_not_meaningful() -> None:
    data = company(flow("revenue", 0, 2024), flow("net_income", 5, 2024))
    result = run(data, "net_profit_margin")
    assert (result.status, result.reason) == (MetricStatus.NOT_MEANINGFUL, "zero_denominator")


def test_negative_revenue_margin_is_not_meaningful() -> None:
    data = company(flow("revenue", -10, 2024), flow("net_income", 5, 2024))
    assert run(data, "net_profit_margin").reason == "non_positive_revenue"


def test_invalid_input_makes_result_unavailable() -> None:
    data = company(flow("revenue", None, 2024), flow("net_income", 5, 2024))
    result = run(data, "net_profit_margin")
    assert (result.status, result.reason) == (MetricStatus.UNAVAILABLE, "invalid_input:revenue")


def test_value_only_in_another_currency_is_a_currency_mismatch() -> None:
    data = company(
        flow("revenue", 100, 2023),
        flow("net_income", 10, 2023),
        flow("net_income", 10, 2024),
        flow("revenue", 90, 2024, currency="EUR"),
    )
    assert data.reporting_currency == "USD"
    result = run(data, "net_profit_margin")
    assert (result.status, result.reason) == (MetricStatus.UNAVAILABLE, "currency_mismatch")
    assert run(data, "net_profit_margin", PeriodKey(2023, "FY")).status is MetricStatus.OK


def test_not_applicable_is_decided_per_company() -> None:
    bank = company(
        flow("revenue", 100, 2024),
        flow("net_income", 10, 2024),
        balance("total_assets", 1000, 2024),
        balance("cash_and_equivalents", 50, 2024),
    )
    for metric, reason in (
        ("gross_margin", "cost_of_revenue_not_reported"),
        ("current_ratio", "unclassified_balance_sheet"),
        ("quick_ratio", "unclassified_balance_sheet"),
        ("inventory_turnover", "inventory_not_reported"),
    ):
        result = run(bank, metric)
        assert (result.status, result.reason) == (MetricStatus.NOT_APPLICABLE, reason), metric
    # Devices reports inventory, so a year without it is unavailable, not "not applicable".
    gap = run(devices(), "inventory_turnover", PeriodKey(2023, "FY"))
    assert gap.status is MetricStatus.UNAVAILABLE


def test_debt_to_equity_needs_at_least_one_debt_component() -> None:
    data = company(balance("stockholders_equity", 100, 2024))
    result = run(data, "debt_to_equity")
    assert (result.status, result.reason) == (
        MetricStatus.UNAVAILABLE,
        "missing_input:total_debt",
    )
    only_short = company(
        balance("stockholders_equity", 100, 2024), balance("short_term_debt", 25, 2024)
    )
    assert run(only_short, "debt_to_equity").value == Decimal("0.25")


# --------------------------------------------------------------------------- quarterly / TTM


def quarterly_company() -> CompanyFinancials:
    """Eight quarters FY2023–FY2024 with revenue 100..107 and net income 10..17."""
    facts: list[FactValue] = []
    for year in (2023, 2024):
        for index, quarter in enumerate(("Q1", "Q2", "Q3", "Q4")):
            n = (year - 2023) * 4 + index
            facts.append(flow("revenue", 100 + n, year, quarter))
            facts.append(flow("net_income", 10 + n, year, quarter))
            fiscal_period = "FY" if quarter == "Q4" else quarter
            facts.append(balance("total_assets", 1000 + 10 * n, year, fiscal_period))
    return company(*facts)


def test_ttm_sums_the_four_quarters_ending_at_the_period() -> None:
    data = quarterly_company()
    revenue = data.flow("revenue", PeriodKey(2024, "Q2"), "ttm")
    # Q3 FY2023 + Q4 FY2023 + Q1 FY2024 + Q2 FY2024 = 102 + 103 + 104 + 105
    assert revenue.value == Decimal(414)
    assert len(revenue.fact_ids) == 4
    assert data.flow("revenue", PeriodKey(2023, "Q3"), "ttm").status == "missing"


def test_quarterly_margin_uses_the_quarter_itself() -> None:
    result = run(quarterly_company(), "net_profit_margin", PeriodKey(2024, "Q2"), "quarterly")
    assert result.value == Decimal(15) / Decimal(105)


def test_quarterly_return_uses_ttm_flow_and_year_apart_average() -> None:
    result = run(quarterly_company(), "return_on_assets", PeriodKey(2024, "Q2"), "quarterly")
    # TTM net income = 12 + 13 + 14 + 15 = 54; assets Q2 FY2023 = 1010, Q2 FY2024 = 1050
    assert_value(result, Fraction(54, 1030), "0.052427")


def test_fourth_quarter_balance_is_the_fiscal_year_end_balance() -> None:
    data = quarterly_company()
    assert data.balance("total_assets", PeriodKey(2024, "Q4")).value == Decimal(1070)


def test_quarterly_growth_compares_with_the_same_quarter_a_year_earlier() -> None:
    result = run(quarterly_company(), "revenue_growth", PeriodKey(2024, "Q1"), "quarterly")
    assert_value(result, Fraction(4, 100), "0.040000")  # (104 - 100) / 100
    ttm = run(quarterly_company(), "revenue_growth", PeriodKey(2024, "Q4"), "ttm")
    # TTM Q4 FY2024 = 104 + 105 + 106 + 107 = 422; a year earlier 100 + 101 + 102 + 103 = 406
    assert_value(ttm, Fraction(16, 406), "0.039409")


def test_eps_has_no_trailing_twelve_month_sum() -> None:
    data = company(flow("eps_diluted", "1.5", 2024, "Q1"))
    assert data.flow("eps_diluted", PeriodKey(2024, "Q1"), "ttm").status == "not_additive"


def test_periods_per_view() -> None:
    data = quarterly_company()
    assert [p.label for p in data.periods("annual")] == ["FY2023", "FY2024"]
    assert len(data.periods("quarterly")) == 8
    assert [p.label for p in data.periods("ttm")] == [
        "Q4 FY2023",
        "Q1 FY2024",
        "Q2 FY2024",
        "Q3 FY2024",
        "Q4 FY2024",
    ]
