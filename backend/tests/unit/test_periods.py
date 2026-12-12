"""Fiscal period classification, including 52/53-week years."""

from __future__ import annotations

from datetime import date

import pytest

from app.transforms.periods import (
    FiscalYearEnd,
    classify_duration,
    classify_period,
    infer_fiscal_year_end,
)

DEC = FiscalYearEnd(12, 31)
SEP = FiscalYearEnd(9, 28)  # 52/53-week year ending on the last Saturday of September


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (date(2024, 1, 1), date(2024, 3, 31), "quarter"),
        (date(2024, 1, 1), date(2024, 6, 30), "half_year"),
        (date(2024, 1, 1), date(2024, 9, 30), "nine_months"),
        (date(2024, 1, 1), date(2024, 12, 31), "annual"),
        (date(2024, 1, 1), date(2024, 1, 31), None),
        (date(2024, 1, 1), date(2025, 6, 30), None),
    ],
)
def test_duration_classes(start: date, end: date, expected: str | None) -> None:
    assert classify_duration(start, end) == expected


def test_calendar_year_periods() -> None:
    annual, _ = classify_period(date(2024, 1, 1), date(2024, 12, 31), DEC)
    assert annual is not None
    assert (annual.frequency, annual.fiscal_year, annual.fiscal_period) == ("annual", 2024, "FY")
    q2, _ = classify_period(date(2024, 4, 1), date(2024, 6, 30), DEC)
    assert q2 is not None
    assert (q2.frequency, q2.fiscal_period) == ("quarterly", "Q2")
    ytd, _ = classify_period(date(2024, 1, 1), date(2024, 9, 30), DEC)
    assert ytd is not None
    assert (ytd.frequency, ytd.fiscal_period, ytd.duration_class) == (
        "year_to_date",
        "Q3",
        "nine_months",
    )
    instant, _ = classify_period(None, date(2024, 12, 31), DEC)
    assert instant is not None
    assert (instant.frequency, instant.fiscal_period) == ("point_in_time", "FY")


def test_53_week_year_ending_in_january_belongs_to_prior_fiscal_year() -> None:
    # 2021-01-02 is two days after the nominal 31 December year end, so it closes FY2020.
    fy2020, _ = classify_period(date(2020, 1, 1), date(2021, 1, 2), DEC)
    assert fy2020 is not None
    assert (fy2020.frequency, fy2020.fiscal_year) == ("annual", 2020)
    instant, _ = classify_period(None, date(2021, 1, 2), DEC)
    assert instant is not None
    assert instant.fiscal_year == 2020


def test_september_52_53_week_calendar() -> None:
    fy, _ = classify_period(date(2023, 10, 1), date(2024, 9, 28), SEP)
    assert fy is not None
    assert (fy.fiscal_year, fy.fiscal_period) == (2024, "FY")
    q1, _ = classify_period(date(2023, 10, 1), date(2023, 12, 30), SEP)
    assert q1 is not None
    assert (q1.fiscal_year, q1.fiscal_period, q1.frequency) == (2024, "Q1", "quarterly")
    ytd_q3, _ = classify_period(date(2023, 10, 1), date(2024, 6, 29), SEP)
    assert ytd_q3 is not None
    assert (ytd_q3.fiscal_period, ytd_q3.frequency) == ("Q3", "year_to_date")
    # A 53-week year ending a week after the nominal date stays in the same fiscal year.
    long_year, _ = classify_period(date(2022, 9, 25), date(2023, 9, 30), SEP)
    assert long_year is not None
    assert long_year.fiscal_year == 2023


@pytest.mark.parametrize(
    ("start", "end", "reason"),
    [
        (date(2024, 2, 1), date(2024, 7, 31), "period_end_not_aligned_with_fiscal_calendar"),
        (date(2024, 3, 1), date(2024, 3, 31), "unsupported_duration"),
        (date(2024, 4, 1), date(2024, 9, 30), "multi_quarter_duration_not_year_to_date"),
        (date(2024, 7, 1), date(2024, 6, 30), "start_after_end"),
    ],
)
def test_unclassifiable_periods_report_a_reason(start: date, end: date, reason: str) -> None:
    result, why = classify_period(start, end, DEC)
    assert result is None
    assert why == reason


def test_infer_fiscal_year_end_from_52_53_week_ends() -> None:
    ends = [date(2022, 9, 24), date(2023, 9, 30), date(2024, 9, 28)]
    fye = infer_fiscal_year_end(ends)
    assert fye == FiscalYearEnd(9, 30)
    assert infer_fiscal_year_end([]) is None


def test_fiscal_year_end_round_trip_and_leap_day() -> None:
    fye = FiscalYearEnd.parse("0229")
    assert fye.as_mmdd() == "0229"
    assert fye.nominal(2023) == date(2023, 2, 28)
    assert fye.nominal(2024) == date(2024, 2, 29)
