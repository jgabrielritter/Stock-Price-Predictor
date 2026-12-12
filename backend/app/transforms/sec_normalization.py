"""Normalize raw SEC XBRL facts into standardized financial observations. Pure, no I/O.

Procedure (normalization version ``NORMALIZATION_VERSION``; docs/FINANCIAL_METHODOLOGY.md §2):

1. **Reported values.** For each metric, facts of its active concepts are filtered by unit kind
   and period shape, and classified into fiscal periods. For each exact period (start, end,
   unit) the highest-priority concept with a fact wins. Among that concept's facts (one per
   filing that reported the period) the **latest filed** is selected; the earliest is kept as
   the first-reported value and the observation is flagged restated when they differ.
2. **Discrete quarters from year-to-date values** (additive duration metrics only, never EPS or
   balances): Q2 = 6M YTD - Q1, Q3 = 9M - 6M, Q4 = FY - 9M. Both inputs must be reported values
   of the same concept, unit and fiscal year with identical start dates, and the derived span
   must be a valid quarter.
3. **Component derivations:** gross profit = revenue - cost of revenue and free cash flow =
   operating cash flow - capital expenditures, only for identical periods and units, and only
   where the target is not reported.
4. **Consistency checks** that hold for all filers (a subset never exceeds its total) and a
   gross-profit cross-check, recorded as warnings, never as rejections.

Nothing is filled with zero. A metric with no qualifying fact simply has no observation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from app.reference.sec_mappings import (
    METRICS,
    NORMALIZATION_VERSION,
    ConceptMapping,
    MetricDefinition,
    active_mappings_for,
    currency_of,
    unit_kind_of,
)
from app.transforms.periods import (
    FiscalYearEnd,
    PeriodClassification,
    classify_duration,
    classify_period,
    infer_fiscal_year_end,
)

ValidationStatus = Literal["valid", "warning", "invalid"]
SourceRole = Literal["selected", "alternative", "minuend", "subtrahend", "component"]
IssueSeverity = Literal["warning", "failed"]

GROSS_PROFIT_TOLERANCE = Decimal("0.005")
SELECTION_POLICY = (
    "latest_filed: among filings reporting the same concept, unit and period, the most recently "
    "filed value is displayed (ties: amendment first, then highest accession number); the "
    "earliest filed value is kept as first reported."
)


@dataclass(frozen=True)
class FactInput:
    """A stored raw fact, as the normalizer needs it."""

    id: int
    taxonomy: str
    concept: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    accession_number: str
    form: str
    filed_date: date
    filing_id: int

    @property
    def is_amendment(self) -> bool:
        return self.form.endswith("/A")


@dataclass
class Observation:
    metric: str
    statement: str
    period_type: str
    frequency: str
    fiscal_year: int
    fiscal_period: str
    period_start: date | None
    period_end: date
    unit: str
    currency: str | None
    value: Decimal | None
    derivation: str
    concept: str | None  # "taxonomy:concept" for reported values
    selected_fact_id: int | None
    selected_filing_id: int | None
    selected_accession: str | None
    selected_filed_date: date | None
    first_reported_fact_id: int | None
    first_reported_value: Decimal | None
    first_reported_accession: str | None
    is_restated: bool
    restatement_type: str
    observation_count: int
    distinct_value_count: int
    validation_status: ValidationStatus = "valid"
    validation_messages: list[dict[str, str]] = field(default_factory=list)
    sources: list[tuple[int, SourceRole]] = field(default_factory=list)
    derivation_details: dict[str, Any] = field(default_factory=dict)

    def flag(self, code: str, message: str, *, invalid: bool = False) -> None:
        self.validation_messages.append({"code": code, "message": message})
        if invalid:
            self.validation_status = "invalid"
        elif self.validation_status == "valid":
            self.validation_status = "warning"

    @property
    def key(self) -> tuple[str, str, date | None, date, str]:
        return (self.metric, self.frequency, self.period_start, self.period_end, self.unit)


@dataclass(frozen=True)
class Issue:
    code: str
    severity: IssueSeverity
    message: str
    metric: str | None = None
    fact_id: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizationResult:
    normalization_version: str
    fiscal_year_end: str | None
    fiscal_year_end_source: str
    observations: list[Observation]
    issues: list[Issue]
    facts_considered: int
    facts_skipped: int


def normalize_company(
    facts: Sequence[FactInput], fiscal_year_end: str | None
) -> NormalizationResult:
    issues: list[Issue] = []
    fye, fye_source = _resolve_fiscal_year_end(facts, fiscal_year_end)
    if fye is None:
        issues.append(
            Issue(
                "fiscal_year_end_unknown",
                "failed",
                "The company's fiscal year end is not in its submissions and could not be "
                "inferred from annual facts, so no fact could be assigned to a fiscal period.",
            )
        )
        return NormalizationResult(NORMALIZATION_VERSION, None, "unknown", [], issues, 0, 0)

    by_concept: dict[tuple[str, str], list[FactInput]] = defaultdict(list)
    for fact in facts:
        by_concept[(fact.taxonomy, fact.concept)].append(fact)

    observations: list[Observation] = []
    considered = skipped = 0
    for metric in METRICS.values():
        obs, n_considered, n_skipped = _reported_observations(metric, by_concept, fye, issues)
        observations.extend(obs)
        considered += n_considered
        skipped += n_skipped

    observations.extend(_derive_quarters(observations, issues))
    observations.extend(_derive_components(observations))
    _consistency_checks(observations, issues)
    _mixed_currency_check(observations, issues)
    observations.sort(key=lambda o: (o.metric, o.period_end, o.frequency, o.unit))
    return NormalizationResult(
        normalization_version=NORMALIZATION_VERSION,
        fiscal_year_end=fye.as_mmdd(),
        fiscal_year_end_source=fye_source,
        observations=observations,
        issues=issues,
        facts_considered=considered,
        facts_skipped=skipped,
    )


def _resolve_fiscal_year_end(
    facts: Sequence[FactInput], declared: str | None
) -> tuple[FiscalYearEnd | None, str]:
    if declared:
        return FiscalYearEnd.parse(declared), "submissions"
    annual_ends = [
        f.period_end
        for f in facts
        if f.period_start is not None
        and f.form.startswith("10-K")
        and classify_duration(f.period_start, f.period_end) == "annual"
    ]
    inferred = infer_fiscal_year_end(annual_ends)
    return inferred, "inferred_from_annual_facts" if inferred else "unknown"


# --------------------------------------------------------------------------- step 1


def _reported_observations(
    metric: MetricDefinition,
    by_concept: dict[tuple[str, str], list[FactInput]],
    fye: FiscalYearEnd,
    issues: list[Issue],
) -> tuple[list[Observation], int, int]:
    mappings = active_mappings_for(metric.code)
    # period key -> priority -> (mapping, classification, facts)
    periods: dict[
        tuple[date | None, date, str],
        dict[int, tuple[ConceptMapping, PeriodClassification, list[FactInput]]],
    ] = defaultdict(dict)
    considered = skipped = 0
    rejections: dict[str, list[FactInput]] = defaultdict(list)

    for mapping in mappings:
        for fact in by_concept.get((mapping.taxonomy, mapping.concept), []):
            considered += 1
            reason = _shape_mismatch(metric, fact)
            classification = None
            if reason is None:
                classification, reason = classify_period(fact.period_start, fact.period_end, fye)
            if classification is None:
                skipped += 1
                rejections[reason or "unclassified"].append(fact)
                continue
            key = (fact.period_start, fact.period_end, fact.unit)
            bucket = periods[key].setdefault(mapping.priority, (mapping, classification, []))
            bucket[2].append(fact)

    for reason, rejected in rejections.items():
        issues.append(
            Issue(
                f"fact_not_normalized_{reason}"[:64],
                "warning",
                f"{len(rejected)} fact(s) of a {metric.code} concept were kept as raw facts but "
                f"not normalized: {reason.replace('_', ' ')}.",
                metric=metric.code,
                details={
                    "reason": reason,
                    "count": len(rejected),
                    "examples": [_fact_ref(f) for f in rejected[:5]],
                },
            )
        )

    observations: list[Observation] = []
    for (start, end, unit), by_priority in periods.items():
        mapping, classification, candidates = by_priority[min(by_priority)]
        observations.append(_select(metric, mapping, classification, start, end, unit, candidates))
    return observations, considered, skipped


def _shape_mismatch(metric: MetricDefinition, fact: FactInput) -> str | None:
    kind = unit_kind_of(fact.unit)
    if kind != metric.unit_kind:
        return "unit_kind_mismatch"
    if metric.period_type == "instant" and fact.period_start is not None:
        return "duration_fact_for_instant_metric"
    if metric.period_type == "duration" and fact.period_start is None:
        return "instant_fact_for_duration_metric"
    return None


def _selection_order(fact: FactInput) -> tuple[date, bool, str]:
    return (fact.filed_date, fact.is_amendment, fact.accession_number)


def _select(
    metric: MetricDefinition,
    mapping: ConceptMapping,
    classification: PeriodClassification,
    start: date | None,
    end: date,
    unit: str,
    candidates: list[FactInput],
) -> Observation:
    ordered = sorted(candidates, key=_selection_order)
    selected = ordered[-1]
    first = ordered[0]
    distinct = {c.value for c in candidates}
    # A restatement is a later filing reporting a different value; two values inside one
    # filing are a conflict, handled below.
    is_restated = (
        selected.value != first.value and selected.accession_number != first.accession_number
    )
    if not is_restated:
        restatement_type = "none"
    elif selected.is_amendment:
        restatement_type = "amended_filing"
    else:
        restatement_type = "later_filing"

    obs = Observation(
        metric=metric.code,
        statement=metric.statement,
        period_type=metric.period_type,
        frequency=classification.frequency,
        fiscal_year=classification.fiscal_year,
        fiscal_period=classification.fiscal_period,
        period_start=start,
        period_end=end,
        unit=unit,
        currency=currency_of(unit),
        value=selected.value,
        derivation="reported",
        concept=f"{mapping.taxonomy}:{mapping.concept}",
        selected_fact_id=selected.id,
        selected_filing_id=selected.filing_id,
        selected_accession=selected.accession_number,
        selected_filed_date=selected.filed_date,
        first_reported_fact_id=first.id,
        first_reported_value=first.value,
        first_reported_accession=first.accession_number,
        is_restated=is_restated,
        restatement_type=restatement_type,
        observation_count=len(candidates),
        distinct_value_count=len(distinct),
        sources=_reported_sources(selected, ordered[:-1]),
        derivation_details={"selection_policy": "latest_filed"},
    )
    same_filing = [c for c in candidates if c.accession_number == selected.accession_number]
    if len({c.value for c in same_filing}) > 1:
        obs.value = None
        obs.flag(
            "conflicting_values_in_same_filing",
            f"Filing {selected.accession_number} reports {len(same_filing)} different values "
            "for this period; no value is displayed until the conflict is reviewed.",
            invalid=True,
        )
    if is_restated:
        obs.flag(
            "restated",
            f"First reported as {first.value} in {first.accession_number}; the displayed value "
            f"{selected.value} comes from the later filing {selected.accession_number}"
            + (" (an amendment)." if selected.is_amendment else "."),
        )
    return obs


def _reported_sources(
    selected: FactInput, others: Sequence[FactInput]
) -> list[tuple[int, SourceRole]]:
    sources: list[tuple[int, SourceRole]] = [(selected.id, "selected")]
    sources.extend((other.id, "alternative") for other in others)
    return sources


# --------------------------------------------------------------------------- step 2

_YTD_STEPS: dict[str, tuple[tuple[str, str], tuple[str, str], str]] = {
    # target quarter: (minuend (frequency, period), subtrahend (frequency, period), derivation)
    "Q2": (("year_to_date", "Q2"), ("quarterly", "Q1"), "quarter_from_ytd_difference"),
    "Q3": (("year_to_date", "Q3"), ("year_to_date", "Q2"), "quarter_from_ytd_difference"),
    "Q4": (("annual", "FY"), ("year_to_date", "Q3"), "q4_from_annual_minus_ytd"),
}


def _derive_quarters(observations: list[Observation], issues: list[Issue]) -> list[Observation]:
    index: dict[tuple[str, str, int, str, str], Observation] = {}
    for obs in observations:
        if obs.derivation == "reported":
            index[(obs.metric, obs.unit, obs.fiscal_year, obs.frequency, obs.fiscal_period)] = obs

    derived: list[Observation] = []
    for metric in METRICS.values():
        if metric.period_type != "duration" or not metric.additive:
            continue
        keys = {(k[1], k[2]) for k in index if k[0] == metric.code}
        for unit, fiscal_year in sorted(keys):
            for target, (minuend_key, subtrahend_key, derivation) in _YTD_STEPS.items():
                if (metric.code, unit, fiscal_year, "quarterly", target) in index:
                    continue  # a reported discrete quarter always wins
                minuend = index.get((metric.code, unit, fiscal_year, *minuend_key))
                subtrahend = index.get((metric.code, unit, fiscal_year, *subtrahend_key))
                if minuend is None or subtrahend is None:
                    continue
                quarter = _difference(metric, target, derivation, minuend, subtrahend, issues)
                if quarter is not None:
                    derived.append(quarter)
    return derived


def _difference(
    metric: MetricDefinition,
    target: str,
    derivation: str,
    minuend: Observation,
    subtrahend: Observation,
    issues: list[Issue],
) -> Observation | None:
    context = {
        "metric": metric.code,
        "fiscal_year": minuend.fiscal_year,
        "fiscal_period": target,
        "minuend": _obs_ref(minuend),
        "subtrahend": _obs_ref(subtrahend),
    }
    if minuend.value is None or subtrahend.value is None:
        return None
    if minuend.concept != subtrahend.concept:
        issues.append(
            Issue(
                "ytd_difference_incompatible_concepts",
                "warning",
                f"{metric.code} {target} FY{minuend.fiscal_year} was not derived: the inputs use "
                f"different concepts ({minuend.concept} vs {subtrahend.concept}).",
                metric=metric.code,
                details=context,
            )
        )
        return None
    if minuend.period_start != subtrahend.period_start:
        issues.append(
            Issue(
                "ytd_difference_start_mismatch",
                "warning",
                f"{metric.code} {target} FY{minuend.fiscal_year} was not derived: the cumulative "
                "periods do not start on the same date.",
                metric=metric.code,
                details=context,
            )
        )
        return None
    start = subtrahend.period_end + timedelta(days=1)
    if classify_duration(start, minuend.period_end) != "quarter":
        issues.append(
            Issue(
                "ytd_difference_invalid_span",
                "failed",
                f"{metric.code} {target} FY{minuend.fiscal_year} was not derived: the difference "
                f"would cover {start} to {minuend.period_end}, which is not a fiscal quarter.",
                metric=metric.code,
                details=context,
            )
        )
        return None
    if minuend.selected_fact_id is None or subtrahend.selected_fact_id is None:
        return None  # pragma: no cover - reported observations always have a selected fact
    obs = Observation(
        metric=metric.code,
        statement=metric.statement,
        period_type="duration",
        frequency="quarterly",
        fiscal_year=minuend.fiscal_year,
        fiscal_period=target,
        period_start=start,
        period_end=minuend.period_end,
        unit=minuend.unit,
        currency=minuend.currency,
        value=minuend.value - subtrahend.value,
        derivation=derivation,
        concept=minuend.concept,
        selected_fact_id=None,
        selected_filing_id=minuend.selected_filing_id,
        selected_accession=minuend.selected_accession,
        selected_filed_date=minuend.selected_filed_date,
        first_reported_fact_id=None,
        first_reported_value=None,
        first_reported_accession=None,
        is_restated=minuend.is_restated or subtrahend.is_restated,
        restatement_type="derived_from_restated_input"
        if (minuend.is_restated or subtrahend.is_restated)
        else "none",
        observation_count=2,
        distinct_value_count=1,
        sources=[
            (minuend.selected_fact_id, "minuend"),
            (subtrahend.selected_fact_id, "subtrahend"),
        ],
        derivation_details={
            "formula": f"{minuend.frequency} {minuend.fiscal_period} - "
            f"{subtrahend.frequency} {subtrahend.fiscal_period}",
            **context,
        },
    )
    if minuend.is_restated or subtrahend.is_restated:
        obs.flag(
            "derived_from_restated_input",
            "At least one input of this derived quarter was restated; the derivation uses the "
            "latest filed value of each input.",
        )
    if minuend.selected_accession != subtrahend.selected_accession:
        obs.derivation_details["inputs_from_different_filings"] = True
    return obs


# --------------------------------------------------------------------------- step 3

_COMPONENT_RULES: tuple[tuple[str, str, str, str], ...] = (
    ("gross_profit", "revenue", "cost_of_revenue", "gross_profit_from_revenue_minus_cost"),
    (
        "free_cash_flow",
        "operating_cash_flow",
        "capital_expenditures",
        "free_cash_flow_from_ocf_minus_capex",
    ),
)


def _derive_components(observations: list[Observation]) -> list[Observation]:
    existing = {obs.key: obs for obs in observations}
    derived: list[Observation] = []
    for target, plus, minus, derivation in _COMPONENT_RULES:
        metric = METRICS[target]
        for key, left in list(existing.items()):
            if key[0] != plus or left.value is None:
                continue
            right = existing.get((minus, *key[1:]))
            if right is None or right.value is None:
                continue
            if (target, *key[1:]) in existing:
                continue
            sources: list[tuple[int, SourceRole]] = []
            for fact_id, role in left.sources + right.sources:
                if role != "alternative" and (fact_id, "component") not in sources:
                    sources.append((fact_id, "component"))
            obs = Observation(
                metric=target,
                statement=metric.statement,
                period_type="duration",
                frequency=left.frequency,
                fiscal_year=left.fiscal_year,
                fiscal_period=left.fiscal_period,
                period_start=left.period_start,
                period_end=left.period_end,
                unit=left.unit,
                currency=left.currency,
                value=left.value - right.value,
                derivation=derivation,
                concept=None,
                selected_fact_id=None,
                selected_filing_id=left.selected_filing_id,
                selected_accession=left.selected_accession,
                selected_filed_date=left.selected_filed_date,
                first_reported_fact_id=None,
                first_reported_value=None,
                first_reported_accession=None,
                is_restated=left.is_restated or right.is_restated,
                restatement_type="derived_from_restated_input"
                if (left.is_restated or right.is_restated)
                else "none",
                observation_count=2,
                distinct_value_count=1,
                sources=sources,
                derivation_details={
                    "formula": f"{plus} - {minus}",
                    "inputs": [_obs_ref(left), _obs_ref(right)],
                },
            )
            for parent in (left, right):
                if parent.validation_status != "valid":
                    obs.flag(
                        "derived_from_input_with_warning",
                        f"Input {parent.metric} ({parent.derivation}) carries validation warnings.",
                    )
                    break
            existing[obs.key] = obs
            derived.append(obs)
    return derived


# --------------------------------------------------------------------------- step 4

_SUBSET_RULES = (("current_assets", "total_assets"), ("current_liabilities", "total_liabilities"))


def _consistency_checks(observations: list[Observation], issues: list[Issue]) -> None:
    index = {obs.key: obs for obs in observations}
    for subset, total in _SUBSET_RULES:
        for key, part in index.items():
            if key[0] != subset or part.value is None:
                continue
            whole = index.get((total, *key[1:]))
            if whole is None or whole.value is None:
                continue
            if part.value > whole.value and whole.value >= 0:
                part.flag(
                    "subset_exceeds_total",
                    f"{subset} ({part.value}) exceeds {total} ({whole.value}) for the same date.",
                )
                issues.append(
                    Issue(
                        "subset_exceeds_total",
                        "warning",
                        f"{subset} exceeds {total} at {part.period_end}.",
                        metric=subset,
                        details={"subset": _obs_ref(part), "total": _obs_ref(whole)},
                    )
                )
    for key, gross in index.items():
        if key[0] != "gross_profit" or gross.derivation != "reported" or gross.value is None:
            continue
        revenue = index.get(("revenue", *key[1:]))
        cost = index.get(("cost_of_revenue", *key[1:]))
        if revenue is None or cost is None or revenue.value is None or cost.value is None:
            continue
        expected = revenue.value - cost.value
        if revenue.value == 0:
            continue
        if abs(gross.value - expected) > abs(revenue.value) * GROSS_PROFIT_TOLERANCE:
            gross.flag(
                "gross_profit_inconsistent",
                f"Reported gross profit {gross.value} differs from revenue - cost of revenue "
                f"({expected}) by more than 0.5% of revenue. Concepts may differ in scope.",
            )
            issues.append(
                Issue(
                    "gross_profit_inconsistent",
                    "warning",
                    f"Reported gross profit differs from revenue - cost of revenue for "
                    f"{gross.frequency} period ending {gross.period_end}.",
                    metric="gross_profit",
                    details={"gross_profit": _obs_ref(gross), "expected": str(expected)},
                )
            )


def _mixed_currency_check(observations: Iterable[Observation], issues: list[Issue]) -> None:
    currencies: dict[str, set[str]] = defaultdict(set)
    for obs in observations:
        if obs.currency:
            currencies[obs.metric].add(obs.currency)
    for metric, found in sorted(currencies.items()):
        if len(found) > 1:
            issues.append(
                Issue(
                    "mixed_currency",
                    "warning",
                    f"{metric} is reported in more than one currency ({', '.join(sorted(found))}). "
                    "Values are kept in their reported currency and are not converted or "
                    "compared across currencies.",
                    metric=metric,
                    details={"currencies": sorted(found)},
                )
            )


# --------------------------------------------------------------------------- helpers


def _fact_ref(fact: FactInput) -> dict[str, Any]:
    return {
        "fact_id": fact.id,
        "concept": f"{fact.taxonomy}:{fact.concept}",
        "unit": fact.unit,
        "start": fact.period_start.isoformat() if fact.period_start else None,
        "end": fact.period_end.isoformat(),
        "accession_number": fact.accession_number,
    }


def _obs_ref(obs: Observation) -> dict[str, Any]:
    return {
        "metric": obs.metric,
        "frequency": obs.frequency,
        "fiscal_period": obs.fiscal_period,
        "start": obs.period_start.isoformat() if obs.period_start else None,
        "end": obs.period_end.isoformat(),
        "value": str(obs.value) if obs.value is not None else None,
        "derivation": obs.derivation,
        "accession_number": obs.selected_accession,
    }
