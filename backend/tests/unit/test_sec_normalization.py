"""Normalization rules: mapping priority, period handling, YTD derivation, amendments, checks."""

from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal

import pytest

from app.reference.sec_mappings import (
    CONCEPT_MAPPINGS,
    METRICS,
    active_mappings_for,
    excluded_concepts,
    unit_kind_of,
)
from app.transforms.sec_normalization import FactInput, Observation, normalize_company

_ids = itertools.count(1)
FY_START = date(2024, 1, 1)


def fact(
    concept: str,
    value: str | int,
    end: date,
    start: date | None = None,
    *,
    unit: str = "USD",
    accn: str = "0000000001-25-000001",
    form: str = "10-K",
    filed: date = date(2025, 2, 1),
    taxonomy: str = "us-gaap",
) -> FactInput:
    return FactInput(
        id=next(_ids),
        taxonomy=taxonomy,
        concept=concept,
        unit=unit,
        value=Decimal(str(value)),
        period_start=start,
        period_end=end,
        accession_number=accn,
        form=form,
        filed_date=filed,
        filing_id=hash(accn) % 1000,
    )


def find(result_obs: list[Observation], metric: str, period: str, frequency: str) -> Observation:
    matches = [
        o
        for o in result_obs
        if o.metric == metric and o.fiscal_period == period and o.frequency == frequency
    ]
    assert len(matches) == 1, matches
    return matches[0]


def revenue_series(concept: str = "Revenues") -> list[FactInput]:
    q1 = "0000000001-24-000001"
    q2 = "0000000001-24-000002"
    q3 = "0000000001-24-000003"
    fy = "0000000001-25-000001"
    return [
        fact(concept, 100, date(2024, 3, 31), FY_START, accn=q1, form="10-Q"),
        fact(concept, 210, date(2024, 6, 30), FY_START, accn=q2, form="10-Q"),
        fact(concept, 330, date(2024, 9, 30), FY_START, accn=q3, form="10-Q"),
        fact(concept, 460, date(2024, 12, 31), FY_START, accn=fy),
    ]


# --------------------------------------------------------------------------- registry


def test_every_metric_has_documented_mappings() -> None:
    for code, metric in METRICS.items():
        assert metric.description, code
        if metric.derivation is None:
            assert active_mappings_for(code), f"{code} has no active concept mapping"
    for mapping in CONCEPT_MAPPINGS:
        assert mapping.accounting_meaning.strip(), mapping.concept
        assert mapping.metric in METRICS
    priorities = [(m.metric, m.priority) for m in CONCEPT_MAPPINGS if m.status == "active"]
    assert len(priorities) == len(set(priorities)), "duplicate priority within a metric"


def test_excluded_concepts_carry_a_reason() -> None:
    excluded = excluded_concepts()
    assert ("us-gaap", "LongTermDebt") in excluded
    for mapping in CONCEPT_MAPPINGS:
        if mapping.status == "excluded":
            assert mapping.applicability_notes or mapping.accounting_meaning


@pytest.mark.parametrize(
    ("unit", "kind"),
    [
        ("USD", "currency"),
        ("EUR", "currency"),
        ("USD/shares", "currency_per_share"),
        ("shares", "shares"),
        ("pure", "pure"),
        ("Store", None),
    ],
)
def test_unit_kinds(unit: str, kind: str | None) -> None:
    assert unit_kind_of(unit) == kind


# --------------------------------------------------------------------------- reported values


def test_annual_and_instant_values_map_directly() -> None:
    facts = [
        fact("Revenues", 460, date(2024, 12, 31), FY_START),
        fact("Assets", 9000, date(2024, 12, 31)),
    ]
    result = normalize_company(facts, "1231")
    revenue = find(result.observations, "revenue", "FY", "annual")
    assert revenue.value == Decimal(460)
    assert revenue.derivation == "reported"
    assert revenue.concept == "us-gaap:Revenues"
    assets = find(result.observations, "total_assets", "FY", "point_in_time")
    assert assets.period_start is None
    assert assets.validation_status == "valid"


def test_higher_priority_concept_wins_for_the_same_period() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("RevenueFromContractWithCustomerExcludingAssessedTax", 450, end, FY_START),
        fact("Revenues", 460, end, FY_START),
    ]
    revenue = find(normalize_company(facts, "1231").observations, "revenue", "FY", "annual")
    assert revenue.value == Decimal(460)
    assert revenue.concept == "us-gaap:Revenues"


def test_phase_3_ratio_inputs_map_with_priority_and_exclusions() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("ShortTermInvestments", 30, end),
        fact("MarketableSecuritiesCurrent", 35, end),
        fact("AccountsReceivableNetCurrent", 40, end),
        fact("ReceivablesNetCurrent", 55, end),
        fact("InventoryNet", 25, end),
        fact("InventoryGross", 28, end),
    ]
    metrics = {o.metric: o for o in normalize_company(facts, "1231").observations}
    assert set(metrics) == {"short_term_investments", "receivables", "inventory"}
    assert metrics["short_term_investments"].concept == "us-gaap:ShortTermInvestments"
    assert metrics["short_term_investments"].value == Decimal(30)
    assert metrics["receivables"].value == Decimal(40)
    assert metrics["inventory"].value == Decimal(25)


def test_marketable_securities_used_when_short_term_investments_absent() -> None:
    facts = [fact("MarketableSecuritiesCurrent", 35, date(2024, 12, 31))]
    observation = find(
        normalize_company(facts, "1231").observations,
        "short_term_investments",
        "FY",
        "point_in_time",
    )
    assert observation.concept == "us-gaap:MarketableSecuritiesCurrent"
    assert observation.value == Decimal(35)


def test_unmapped_and_excluded_concepts_are_not_normalized() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("AccountsPayableCurrent", 5, end),
        fact("LongTermDebt", 70, end),
        fact("LongTermDebtNoncurrent", 60, end),
    ]
    result = normalize_company(facts, "1231")
    metrics = {o.metric: o for o in result.observations}
    assert set(metrics) == {"long_term_debt"}
    assert metrics["long_term_debt"].value == Decimal(60)


def test_wrong_shape_facts_are_reported_not_normalized() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("Revenues", 460, end),  # instant fact for a duration metric
        fact("Assets", 10, end, FY_START),  # duration fact for an instant metric
        fact("Revenues", 1, end, FY_START, unit="shares"),
    ]
    result = normalize_company(facts, "1231")
    assert result.observations == []
    codes = {i.code for i in result.issues}
    assert "fact_not_normalized_instant_fact_for_duration_metric" in codes
    assert "fact_not_normalized_duration_fact_for_instant_metric" in codes
    assert "fact_not_normalized_unit_kind_mismatch" in codes
    assert result.facts_skipped == 3


def test_unaligned_period_is_skipped_with_reason() -> None:
    facts = [fact("Revenues", 5, date(2024, 8, 15), date(2024, 5, 16))]
    result = normalize_company(facts, "1231")
    assert result.observations == []
    assert any("not_aligned" in i.code for i in result.issues)


def test_fiscal_year_end_is_inferred_when_submissions_lack_it() -> None:
    facts = [fact("Revenues", 460, date(2024, 6, 30), date(2023, 7, 1))]
    result = normalize_company(facts, None)
    assert result.fiscal_year_end == "0630"
    assert result.fiscal_year_end_source == "inferred_from_annual_facts"


def test_unknown_fiscal_year_end_fails_loudly() -> None:
    result = normalize_company([fact("Assets", 1, date(2024, 12, 31))], None)
    assert result.observations == []
    assert result.issues[0].code == "fiscal_year_end_unknown"
    assert result.issues[0].severity == "failed"


# --------------------------------------------------------------------------- quarters


def test_quarters_derived_from_year_to_date_values() -> None:
    result = normalize_company(revenue_series(), "1231")
    obs = result.observations
    q1 = find(obs, "revenue", "Q1", "quarterly")
    q2 = find(obs, "revenue", "Q2", "quarterly")
    q3 = find(obs, "revenue", "Q3", "quarterly")
    q4 = find(obs, "revenue", "Q4", "quarterly")
    assert q1.derivation == "reported"
    assert (q2.value, q2.derivation) == (Decimal(110), "quarter_from_ytd_difference")
    assert (q3.value, q3.period_start) == (Decimal(120), date(2024, 7, 1))
    assert (q4.value, q4.derivation) == (Decimal(130), "q4_from_annual_minus_ytd")
    assert q4.period_start == date(2024, 10, 1)
    assert {role for _, role in q4.sources} == {"minuend", "subtrahend"}
    assert q4.derivation_details["inputs_from_different_filings"] is True
    assert find(obs, "revenue", "Q2", "year_to_date").value == Decimal(210)


def test_reported_discrete_quarter_beats_derivation() -> None:
    facts = [
        *revenue_series(),
        fact(
            "Revenues",
            111,
            date(2024, 6, 30),
            date(2024, 4, 1),
            accn="0000000001-24-000002",
            form="10-Q",
        ),
    ]
    q2 = find(normalize_company(facts, "1231").observations, "revenue", "Q2", "quarterly")
    assert (q2.value, q2.derivation) == (Decimal(111), "reported")


def test_eps_is_never_differenced() -> None:
    facts = [
        fact("EarningsPerShareDiluted", "1.00", date(2024, 9, 30), FY_START, unit="USD/shares"),
        fact("EarningsPerShareDiluted", "1.40", date(2024, 12, 31), FY_START, unit="USD/shares"),
    ]
    obs = normalize_company(facts, "1231").observations
    assert not [
        o
        for o in obs
        if o.metric == "eps_diluted" and o.fiscal_period == "Q4" and o.frequency == "quarterly"
    ]


def test_differencing_requires_the_same_concept() -> None:
    facts = [
        fact("Revenues", 330, date(2024, 9, 30), FY_START, form="10-Q"),
        fact("SalesRevenueNet", 460, date(2024, 12, 31), FY_START),
    ]
    result = normalize_company(facts, "1231")
    assert not [
        o for o in result.observations if o.fiscal_period == "Q4" and o.frequency == "quarterly"
    ]
    assert "ytd_difference_incompatible_concepts" in {i.code for i in result.issues}


# --------------------------------------------------------------------------- amendments


def test_amendment_restatement_keeps_first_reported_value() -> None:
    end = date(2024, 12, 31)
    original = fact("Revenues", 460, end, FY_START, accn="0000000001-25-000001")
    amended = fact(
        "Revenues",
        465,
        end,
        FY_START,
        accn="0000000001-25-000009",
        form="10-K/A",
        filed=date(2025, 5, 1),
    )
    revenue = find(
        normalize_company([original, amended], "1231").observations, "revenue", "FY", "annual"
    )
    assert revenue.value == Decimal(465)
    assert revenue.selected_fact_id == amended.id
    assert revenue.first_reported_value == Decimal(460)
    assert revenue.first_reported_fact_id == original.id
    assert revenue.is_restated
    assert revenue.restatement_type == "amended_filing"
    assert revenue.validation_status == "warning"
    assert (original.id, "alternative") in revenue.sources


def test_same_value_in_later_filing_is_not_a_restatement() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("Revenues", 460, end, FY_START, accn="0000000001-25-000001"),
        fact("Revenues", 460, end, FY_START, accn="0000000001-26-000001", filed=date(2026, 2, 1)),
    ]
    revenue = find(normalize_company(facts, "1231").observations, "revenue", "FY", "annual")
    assert not revenue.is_restated
    assert revenue.observation_count == 2
    assert revenue.distinct_value_count == 1
    assert revenue.validation_status == "valid"


def test_conflicting_values_in_one_filing_are_invalid_and_hidden() -> None:
    end = date(2024, 12, 31)
    facts = [fact("Revenues", 460, end, FY_START), fact("Revenues", 470, end, FY_START)]
    revenue = find(normalize_company(facts, "1231").observations, "revenue", "FY", "annual")
    assert revenue.value is None
    assert revenue.validation_status == "invalid"
    assert not revenue.is_restated
    assert revenue.validation_messages[0]["code"] == "conflicting_values_in_same_filing"


def test_restated_input_propagates_to_derived_quarter() -> None:
    facts = [
        *revenue_series(),
        fact(
            "Revenues",
            470,
            date(2024, 12, 31),
            FY_START,
            accn="0000000001-25-000009",
            form="10-K/A",
            filed=date(2025, 6, 1),
        ),
    ]
    q4 = find(normalize_company(facts, "1231").observations, "revenue", "Q4", "quarterly")
    assert q4.value == Decimal(140)
    assert q4.is_restated
    assert q4.restatement_type == "derived_from_restated_input"


# --------------------------------------------------------------------------- components, checks


def test_component_derivations() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("Revenues", 460, end, FY_START),
        fact("CostOfRevenue", 300, end, FY_START),
        fact("NetCashProvidedByUsedInOperatingActivities", 90, end, FY_START),
        fact("PaymentsToAcquirePropertyPlantAndEquipment", 25, end, FY_START),
    ]
    obs = normalize_company(facts, "1231").observations
    gross = find(obs, "gross_profit", "FY", "annual")
    assert (gross.value, gross.derivation) == (Decimal(160), "gross_profit_from_revenue_minus_cost")
    fcf = find(obs, "free_cash_flow", "FY", "annual")
    assert fcf.value == Decimal(65)
    assert {role for _, role in fcf.sources} == {"component"}


def test_reported_gross_profit_is_preferred_and_checked() -> None:
    end = date(2024, 12, 31)
    facts = [
        fact("Revenues", 1000, end, FY_START),
        fact("CostOfRevenue", 600, end, FY_START),
        fact("GrossProfit", 450, end, FY_START),
    ]
    result = normalize_company(facts, "1231")
    gross = find(result.observations, "gross_profit", "FY", "annual")
    assert gross.derivation == "reported"
    assert gross.value == Decimal(450)
    assert gross.validation_status == "warning"
    assert "gross_profit_inconsistent" in {i.code for i in result.issues}


def test_subset_exceeding_total_is_a_warning() -> None:
    end = date(2024, 12, 31)
    facts = [fact("AssetsCurrent", 500, end), fact("Assets", 400, end)]
    result = normalize_company(facts, "1231")
    current = find(result.observations, "current_assets", "FY", "point_in_time")
    assert current.validation_status == "warning"
    assert current.value == Decimal(500)  # flagged, never altered
    assert "subset_exceeds_total" in {i.code for i in result.issues}


def test_currencies_are_kept_apart_and_flagged() -> None:
    end = date(2024, 12, 31)
    facts = [fact("Revenues", 460, end, FY_START), fact("Revenues", 420, end, FY_START, unit="EUR")]
    result = normalize_company(facts, "1231")
    revenues = [o for o in result.observations if o.metric == "revenue"]
    assert {(o.currency, o.value) for o in revenues} == {
        ("USD", Decimal(460)),
        ("EUR", Decimal(420)),
    }
    assert "mixed_currency" in {i.code for i in result.issues}
