"""Price checks (docs/MARKET_DATA.md §4).

* failed, row excluded and never stored: a price ≤ 0, high < low, open or close outside
  [low, high], a dividend or split ratio ≤ 0.
* warning, row stored with ``validation_status = 'warning'``: a close-to-close move above 50%
  with no split recorded that day.
* warning, reported only (nothing is filled in): more than 3 consecutive weekdays without a
  price; the latest price more than 3 weekdays before the run date.

Weekdays are a stand-in for an exchange calendar, which FinSight does not have: a one-day
market holiday is a gap of one weekday and is counted, not warned about.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.market_data.provider import PriceBar

LARGE_MOVE_THRESHOLD = Decimal("0.5")
MAX_QUIET_WEEKDAYS = 3
STALE_AFTER_WEEKDAYS = 3
DETAIL_LIMIT = 25


@dataclass(frozen=True)
class Finding:
    validation_type: str
    status: str  # passed | warning | failed
    message: str
    affected_records: int
    details: dict[str, Any] = field(default_factory=dict)
    subject_type: str = "market_price"


@dataclass
class ValidationOutcome:
    accepted: list[tuple[PriceBar, str]] = field(default_factory=list)  # (bar, valid|warning)
    excluded: list[tuple[PriceBar, list[str]]] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    weekdays_without_price: int = 0

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.status == "warning")

    @property
    def failures(self) -> int:
        return sum(1 for f in self.findings if f.status == "failed")


def weekdays_between(start: date, end: date) -> int:
    """Weekdays strictly after ``start`` and strictly before ``end``."""
    count = 0
    day = start + timedelta(days=1)
    while day < end:
        if day.weekday() < 5:
            count += 1
        day += timedelta(days=1)
    return count


def _hard_errors(bar: PriceBar) -> list[str]:
    errors: list[str] = []
    prices = {
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "adj_close": bar.adj_close,
    }
    non_positive = [name for name, value in prices.items() if value is not None and value <= 0]
    if non_positive:
        errors.append(f"price_not_positive: {', '.join(non_positive)}")
    if bar.high is not None and bar.low is not None and bar.high < bar.low:
        errors.append("high_below_low")
    for name, value in (("close", bar.close), ("open", bar.open)):
        if value is None or (bar.high is not None and bar.low is not None and bar.high < bar.low):
            continue
        if (bar.high is not None and value > bar.high) or (bar.low is not None and value < bar.low):
            errors.append(f"{name}_outside_range")
    if bar.dividend is not None and bar.dividend <= 0:
        errors.append("dividend_not_positive")
    if bar.split_ratio is not None and bar.split_ratio <= 0:
        errors.append("split_ratio_not_positive")
    return errors


def validate_bars(
    bars: list[PriceBar],
    *,
    as_of: date,
    previous: PriceBar | None = None,
    known_split_dates: frozenset[date] = frozenset(),
) -> ValidationOutcome:
    """Check bars sorted by date. ``previous`` is the last stored bar before the first one,
    from the same source, so the first move in a file is checked too."""
    outcome = ValidationOutcome()
    for bar in bars:
        errors = _hard_errors(bar)
        if errors:
            outcome.excluded.append((bar, errors))
        else:
            outcome.accepted.append((bar, "valid"))

    if outcome.excluded:
        reasons: dict[str, int] = {}
        for _, errors in outcome.excluded:
            for error in errors:
                key = error.split(":", 1)[0]
                reasons[key] = reasons.get(key, 0) + 1
        outcome.findings.append(
            Finding(
                "price_row_rejected",
                "failed",
                f"{len(outcome.excluded)} price row(s) failed a hard check and were not stored.",
                len(outcome.excluded),
                {
                    "reasons": reasons,
                    "rows": [
                        {"date": bar.price_date.isoformat(), "errors": errors}
                        for bar, errors in outcome.excluded[:DETAIL_LIMIT]
                    ],
                },
            )
        )

    moves: list[dict[str, str]] = []
    gaps: list[dict[str, Any]] = []
    prior = previous
    for index, (bar, _) in enumerate(outcome.accepted):
        if prior is not None:
            quiet = weekdays_between(prior.price_date, bar.price_date)
            outcome.weekdays_without_price += quiet
            if quiet > MAX_QUIET_WEEKDAYS:
                gaps.append(
                    {
                        "after": prior.price_date.isoformat(),
                        "before": bar.price_date.isoformat(),
                        "weekdays": quiet,
                    }
                )
            change = bar.close / prior.close - 1
            split_today = bar.split_ratio is not None or bar.price_date in known_split_dates
            if abs(change) > LARGE_MOVE_THRESHOLD and not split_today:
                outcome.accepted[index] = (bar, "warning")
                moves.append(
                    {
                        "date": bar.price_date.isoformat(),
                        "previous_date": prior.price_date.isoformat(),
                        "change": str(round(change, 6)),
                    }
                )
        prior = bar

    if moves:
        outcome.findings.append(
            Finding(
                "large_daily_move",
                "warning",
                f"{len(moves)} close-to-close move(s) above 50% with no split recorded that "
                "day. The prices were stored and flagged; check them against another source.",
                len(moves),
                {"moves": moves[:DETAIL_LIMIT]},
            )
        )
    if gaps:
        outcome.findings.append(
            Finding(
                "price_gap",
                "warning",
                f"{len(gaps)} stretch(es) of more than {MAX_QUIET_WEEKDAYS} weekdays without a "
                "price. Nothing was filled in.",
                len(gaps),
                {"gaps": gaps[:DETAIL_LIMIT]},
            )
        )
    if outcome.accepted:
        latest = outcome.accepted[-1][0].price_date
        behind = weekdays_between(latest, as_of + timedelta(days=1))
        if behind > STALE_AFTER_WEEKDAYS:
            outcome.findings.append(
                Finding(
                    "stale_latest_price",
                    "warning",
                    f"The latest price ({latest.isoformat()}) is {behind} weekdays older than "
                    f"the run date ({as_of.isoformat()}).",
                    1,
                    {"latest_price_date": latest.isoformat(), "weekdays_behind": behind},
                    subject_type="security",
                )
            )
    if not outcome.findings:
        outcome.findings.append(
            Finding(
                "price_checks",
                "passed",
                f"All {len(outcome.accepted)} price row(s) passed every check.",
                len(outcome.accepted),
            )
        )
    return outcome
