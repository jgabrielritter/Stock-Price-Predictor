"""Rate checks with SYNTHETIC values."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.reference_rates.provider import RateObservation
from app.reference_rates.validation import StoredRate, validate_rates

AS_OF = date(2024, 1, 12)


def obs(day: int, value: str | None, month: int = 1) -> RateObservation:
    return RateObservation(date(2024, month, day), Decimal(value) if value is not None else None)


def types(outcome: object) -> dict[str, str]:
    findings = getattr(outcome, "findings", [])
    return {f.validation_type: f.status for f in findings}


def test_clean_series_passes_with_one_passed_finding() -> None:
    outcome = validate_rates([obs(10, "5.24"), obs(11, "5.25"), obs(12, "5.20")], as_of=AS_OF)
    assert [status for _, status in outcome.accepted] == ["valid"] * 3
    assert types(outcome) == {"rate_checks": "passed"}


def test_implausible_and_future_values_are_excluded() -> None:
    outcome = validate_rates(
        [obs(10, "5.24"), obs(11, "524"), obs(11, "-5.01"), obs(15, "5.2")], as_of=AS_OF
    )
    assert [r.obs_date.day for r, _ in outcome.accepted] == [10]
    assert [reason for _, reason in outcome.excluded] == [
        "value_implausible",
        "value_implausible",
        "date_in_future",
    ]
    assert types(outcome)["rate_row_rejected"] == "failed"
    assert outcome.failures == 1


def test_range_bounds_are_inclusive() -> None:
    outcome = validate_rates([obs(10, "-5"), obs(11, "30")], as_of=AS_OF)
    assert len(outcome.accepted) == 2
    assert outcome.excluded == []


def test_missing_values_are_counted_not_stored_and_not_a_warning() -> None:
    outcome = validate_rates([obs(10, "5.24"), obs(11, None), obs(12, "5.25")], as_of=AS_OF)
    assert outcome.missing == [date(2024, 1, 11)]
    assert len(outcome.accepted) == 2
    assert outcome.warnings == 0
    assert outcome.weekdays_without_value == 1


def test_change_above_one_point_is_stored_and_flagged() -> None:
    outcome = validate_rates([obs(11, "6.26"), obs(12, "5.25")], as_of=AS_OF,
                             previous=StoredRate(date(2024, 1, 10), Decimal("5.25")))  # fmt: skip
    assert [status for _, status in outcome.accepted] == ["warning", "warning"]
    assert types(outcome)["rate_large_change"] == "warning"


def test_change_of_exactly_one_point_is_not_flagged() -> None:
    outcome = validate_rates([obs(11, "5.00"), obs(12, "6.00")], as_of=AS_OF)
    assert [status for _, status in outcome.accepted] == ["valid", "valid"]


def test_long_gap_and_stale_latest_are_warnings_and_nothing_is_filled() -> None:
    outcome = validate_rates([obs(2, "5.24"), obs(12, "5.25")], as_of=date(2024, 1, 31))
    assert types(outcome) == {"rate_gap": "warning", "stale_latest_rate": "warning"}
    assert len(outcome.accepted) == 2
