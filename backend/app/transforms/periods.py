"""Fiscal period classification for SEC XBRL facts. Pure functions, no I/O.

Conventions (docs/FINANCIAL_METHODOLOGY.md §2.2):

* A fact's period comes from its own ``start``/``end`` dates, never from the filing's
  ``fy``/``fp`` labels (a 10-K for FY2024 also reports FY2023 and FY2022).
* The fiscal year is labelled by the year of the nominal fiscal-year-end date (company
  ``fiscalYearEnd`` MMDD) nearest to the period end. 52/53-week years end within a few days
  of that nominal date, so a year ending 2021-01-02 for a December filer is fiscal 2020.
* Quarter numbers count 3-month steps from the previous fiscal-year end.
"""

from __future__ import annotations

import calendar
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

DurationClass = Literal["quarter", "half_year", "nine_months", "annual"]
Frequency = Literal["annual", "quarterly", "year_to_date", "point_in_time"]

# Inclusive ranges of (end - start) in days.
DURATION_CLASSES: tuple[tuple[DurationClass, int, int], ...] = (
    ("quarter", 80, 100),
    ("half_year", 170, 200),
    ("nine_months", 260, 290),
    ("annual", 350, 380),
)
# Number of fiscal quarters each duration class covers.
QUARTERS_COVERED: dict[DurationClass, int] = {
    "quarter": 1,
    "half_year": 2,
    "nine_months": 3,
    "annual": 4,
}
# How far a 52/53-week period end may sit from the nominal date.
YEAR_END_TOLERANCE_DAYS = 10
QUARTER_TOLERANCE_DAYS = 16
DAYS_PER_QUARTER = 365.25 / 4


def duration_days(start: date, end: date) -> int:
    return (end - start).days


def classify_duration(start: date, end: date) -> DurationClass | None:
    days = duration_days(start, end)
    for name, low, high in DURATION_CLASSES:
        if low <= days <= high:
            return name
    return None


def _nominal_year_end(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class FiscalYearEnd:
    month: int
    day: int

    @classmethod
    def parse(cls, mmdd: str) -> FiscalYearEnd:
        return cls(int(mmdd[:2]), int(mmdd[2:]))

    def nominal(self, year: int) -> date:
        return _nominal_year_end(year, self.month, self.day)

    def as_mmdd(self) -> str:
        return f"{self.month:02d}{self.day:02d}"


@dataclass(frozen=True)
class FiscalPosition:
    fiscal_year: int
    quarter: int  # 1-4; 4 means the period ends at the fiscal-year end
    year_start: date  # day after the previous nominal fiscal-year end


def fiscal_position(end: date, fye: FiscalYearEnd) -> FiscalPosition | None:
    """Fiscal year and quarter whose end the given date falls on, or None if unaligned."""
    fiscal_year = None
    for year in (end.year - 1, end.year, end.year + 1):
        if fye.nominal(year) >= end - timedelta(days=YEAR_END_TOLERANCE_DAYS):
            fiscal_year = year
            break
    if fiscal_year is None:  # pragma: no cover - the loop always finds a candidate
        return None
    previous_end = fye.nominal(fiscal_year - 1)
    elapsed = (end - previous_end).days
    quarter = round(elapsed / DAYS_PER_QUARTER)
    if quarter not in (1, 2, 3, 4):
        return None
    if abs(elapsed - quarter * DAYS_PER_QUARTER) > QUARTER_TOLERANCE_DAYS:
        return None
    return FiscalPosition(
        fiscal_year=fiscal_year, quarter=quarter, year_start=previous_end + timedelta(days=1)
    )


@dataclass(frozen=True)
class PeriodClassification:
    frequency: Frequency
    fiscal_year: int
    fiscal_period: str  # FY, Q1, Q2, Q3, Q4
    duration_class: DurationClass | None


def classify_period(
    start: date | None, end: date, fye: FiscalYearEnd
) -> tuple[PeriodClassification | None, str]:
    """Classify a fact's period. Returns (classification, reason-if-None)."""
    position = fiscal_position(end, fye)
    if position is None:
        return None, "period_end_not_aligned_with_fiscal_calendar"
    if start is None:
        label = "FY" if position.quarter == 4 else f"Q{position.quarter}"
        return (
            PeriodClassification("point_in_time", position.fiscal_year, label, None),
            "",
        )
    if start > end:
        return None, "start_after_end"
    duration = classify_duration(start, end)
    if duration is None:
        return None, "unsupported_duration"
    covered = QUARTERS_COVERED[duration]
    if duration == "quarter":
        return (
            PeriodClassification(
                "quarterly", position.fiscal_year, f"Q{position.quarter}", duration
            ),
            "",
        )
    # Multi-quarter durations must start at the fiscal-year start (year-to-date or annual).
    if abs((start - position.year_start).days) > YEAR_END_TOLERANCE_DAYS:
        return None, "multi_quarter_duration_not_year_to_date"
    if covered != position.quarter:
        return None, "duration_inconsistent_with_fiscal_quarter"
    if duration == "annual":
        return PeriodClassification("annual", position.fiscal_year, "FY", duration), ""
    return (
        PeriodClassification(
            "year_to_date", position.fiscal_year, f"Q{position.quarter}", duration
        ),
        "",
    )


def infer_fiscal_year_end(annual_period_ends: Iterable[date]) -> FiscalYearEnd | None:
    """Most common month-day among annual period ends (used when submissions lack it).

    52/53-week ends cluster around one nominal date; the most frequent month wins and its
    latest day is used, which keeps the nominal date within tolerance of every end.
    """
    ends = list(annual_period_ends)
    if not ends:
        return None
    month, _ = Counter(e.month for e in ends).most_common(1)[0]
    day = max(e.day for e in ends if e.month == month)
    return FiscalYearEnd(month, day)
