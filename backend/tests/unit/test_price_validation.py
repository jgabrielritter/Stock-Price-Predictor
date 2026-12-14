"""Price checks. All prices are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.market_data.provider import PriceBar
from app.market_data.validation import ValidationOutcome, validate_bars, weekdays_between

D = Decimal


def _d(value: str | None) -> Decimal | None:
    return None if value is None else D(value)


def bar(
    day: date,
    close: str,
    *,
    open: str | None = None,
    high: str | None = None,
    low: str | None = None,
    dividend: str | None = None,
    split_ratio: str | None = None,
) -> PriceBar:
    return PriceBar(
        price_date=day,
        close=D(close),
        open=_d(open),
        high=_d(high),
        low=_d(low),
        dividend=_d(dividend),
        split_ratio=_d(split_ratio),
    )


def types(outcome: ValidationOutcome) -> dict[str, str]:
    return {f.validation_type: f.status for f in outcome.findings}


def test_weekdays_between_excludes_both_ends_and_weekends() -> None:
    assert weekdays_between(date(2024, 1, 5), date(2024, 1, 8)) == 0  # Fri -> Mon
    assert weekdays_between(date(2024, 1, 1), date(2024, 1, 5)) == 3


def test_clean_rows_pass() -> None:
    outcome = validate_bars(
        [bar(date(2024, 1, 2), "10", high="11", low="9", open="10")],
        as_of=date(2024, 1, 3),
    )
    assert [status for _, status in outcome.accepted] == ["valid"]
    assert types(outcome) == {"price_checks": "passed"}


def test_hard_failures_are_excluded_with_reasons() -> None:
    outcome = validate_bars(
        [
            bar(date(2024, 1, 2), "0"),
            bar(date(2024, 1, 3), "10", high="9", low="11"),
            bar(date(2024, 1, 4), "12", high="11", low="9"),
            bar(date(2024, 1, 5), "10", high="11", low="9", open="8"),
            bar(date(2024, 1, 8), "10", dividend="-1"),
            bar(date(2024, 1, 9), "10", high="11", low="9"),
        ],
        as_of=date(2024, 1, 9),
    )
    assert [b.price_date for b, _ in outcome.accepted] == [date(2024, 1, 9)]
    reasons = {b.price_date.day: errors for b, errors in outcome.excluded}
    assert reasons == {
        2: ["price_not_positive: close"],
        3: ["high_below_low"],
        4: ["close_outside_range"],
        5: ["open_outside_range"],
        8: ["dividend_not_positive"],
    }
    assert types(outcome)["price_row_rejected"] == "failed"
    assert outcome.failures == 1


def test_large_move_without_split_is_a_warning() -> None:
    outcome = validate_bars(
        [bar(date(2024, 1, 2), "10"), bar(date(2024, 1, 3), "15.01")], as_of=date(2024, 1, 3)
    )
    assert [s for _, s in outcome.accepted] == ["valid", "warning"]
    assert types(outcome) == {"large_daily_move": "warning"}
    # Exactly 50% is not above the threshold.
    outcome = validate_bars(
        [bar(date(2024, 1, 2), "10"), bar(date(2024, 1, 3), "5")], as_of=date(2024, 1, 3)
    )
    assert types(outcome) == {"price_checks": "passed"}


def test_split_on_the_day_explains_the_move() -> None:
    in_file = validate_bars(
        [bar(date(2024, 1, 2), "100"), bar(date(2024, 1, 3), "50", split_ratio="2")],
        as_of=date(2024, 1, 3),
    )
    assert "large_daily_move" not in types(in_file)
    stored = validate_bars(
        [bar(date(2024, 1, 3), "50")],
        as_of=date(2024, 1, 3),
        previous=bar(date(2024, 1, 2), "100"),
        known_split_dates=frozenset({date(2024, 1, 3)}),
    )
    assert "large_daily_move" not in types(stored)


def test_first_row_is_compared_with_the_previous_stored_price() -> None:
    outcome = validate_bars(
        [bar(date(2024, 1, 3), "30")], as_of=date(2024, 1, 3), previous=bar(date(2024, 1, 2), "10")
    )
    assert types(outcome) == {"large_daily_move": "warning"}


def test_gaps_and_staleness() -> None:
    outcome = validate_bars(
        [
            bar(date(2024, 1, 2), "10"),
            bar(date(2024, 1, 4), "10"),  # 1 weekday missing: a holiday-sized gap, counted only
            bar(date(2024, 1, 11), "10"),  # 4 weekdays missing: warned
        ],
        as_of=date(2024, 1, 19),
    )
    found = types(outcome)
    assert found == {"price_gap": "warning", "stale_latest_price": "warning"}
    assert outcome.weekdays_without_price == 5
    stale = next(f for f in outcome.findings if f.validation_type == "stale_latest_price")
    assert stale.details["weekdays_behind"] == 6
    assert stale.subject_type == "security"


def test_three_weekdays_behind_is_not_stale() -> None:
    outcome = validate_bars([bar(date(2024, 1, 5), "10")], as_of=date(2024, 1, 10))
    assert types(outcome) == {"price_checks": "passed"}
