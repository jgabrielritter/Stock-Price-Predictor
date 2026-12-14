"""Rate checks (docs/MARKET_DATA.md, "Reference rates").

* failed, observation excluded and never stored: a value outside -5 % to 30 % per year, or a
  date after the run date.
* warning, stored with ``validation_status = 'warning'``: a change of more than 1 percentage
  point from the previous observation.
* warning, reported only (nothing is filled in): more than 5 consecutive weekdays without a
  value; the latest value more than 5 weekdays before the run date.
* Dates the source lists without a value are counted and not stored. Bill rates are not
  published on federal holidays, so single missing days are normal and not warned about.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.market_data.validation import DETAIL_LIMIT, Finding, weekdays_between
from app.models.reference_rate import RATE_MAX_PERCENT, RATE_MIN_PERCENT
from app.reference_rates.provider import RateObservation

LARGE_CHANGE_POINTS = Decimal("1")
MAX_QUIET_WEEKDAYS = 5
STALE_AFTER_WEEKDAYS = 5
SUBJECT = "reference_rate"


@dataclass(frozen=True)
class StoredRate:
    obs_date: date
    value_percent: Decimal


@dataclass
class RateValidationOutcome:
    accepted: list[tuple[StoredRate, str]] = field(default_factory=list)  # (rate, valid|warning)
    excluded: list[tuple[RateObservation, str]] = field(default_factory=list)
    missing: list[date] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    weekdays_without_value: int = 0

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.status == "warning")

    @property
    def failures(self) -> int:
        return sum(1 for f in self.findings if f.status == "failed")


def validate_rates(
    observations: list[RateObservation], *, as_of: date, previous: StoredRate | None = None
) -> RateValidationOutcome:
    """Check observations sorted by date. ``previous`` is the last stored value before the first
    one, from the same source and series, so the first change in a file is checked too."""
    outcome = RateValidationOutcome()
    for observation in observations:
        value = observation.value_percent
        if value is None:
            outcome.missing.append(observation.obs_date)
        elif observation.obs_date > as_of:
            outcome.excluded.append((observation, "date_in_future"))
        elif not RATE_MIN_PERCENT <= value <= RATE_MAX_PERCENT:
            outcome.excluded.append((observation, "value_implausible"))
        else:
            outcome.accepted.append((StoredRate(observation.obs_date, value), "valid"))

    if outcome.excluded:
        reasons: dict[str, int] = {}
        for _, reason in outcome.excluded:
            reasons[reason] = reasons.get(reason, 0) + 1
        outcome.findings.append(
            Finding(
                "rate_row_rejected",
                "failed",
                f"{len(outcome.excluded)} rate observation(s) failed a hard check (a value "
                f"outside {RATE_MIN_PERCENT}% to {RATE_MAX_PERCENT}% or a future date) and "
                "were not stored.",
                len(outcome.excluded),
                {
                    "reasons": reasons,
                    "rows": [
                        {
                            "date": o.obs_date.isoformat(),
                            "value_percent": str(o.value_percent),
                            "error": reason,
                        }
                        for o, reason in outcome.excluded[:DETAIL_LIMIT]
                    ],
                },
                subject_type=SUBJECT,
            )
        )

    changes: list[dict[str, str]] = []
    gaps: list[dict[str, Any]] = []
    prior = previous
    for index, (rate, _) in enumerate(outcome.accepted):
        if prior is not None:
            quiet = weekdays_between(prior.obs_date, rate.obs_date)
            outcome.weekdays_without_value += quiet
            if quiet > MAX_QUIET_WEEKDAYS:
                gaps.append(
                    {
                        "after": prior.obs_date.isoformat(),
                        "before": rate.obs_date.isoformat(),
                        "weekdays": quiet,
                    }
                )
            change = rate.value_percent - prior.value_percent
            if abs(change) > LARGE_CHANGE_POINTS:
                outcome.accepted[index] = (rate, "warning")
                changes.append(
                    {
                        "date": rate.obs_date.isoformat(),
                        "previous_date": prior.obs_date.isoformat(),
                        "change_points": str(change),
                    }
                )
        prior = rate

    if changes:
        outcome.findings.append(
            Finding(
                "rate_large_change",
                "warning",
                f"{len(changes)} change(s) of more than {LARGE_CHANGE_POINTS} percentage point "
                "from the previous observation. The values were stored and flagged; check "
                "them against the publisher.",
                len(changes),
                {"changes": changes[:DETAIL_LIMIT]},
                subject_type=SUBJECT,
            )
        )
    if gaps:
        outcome.findings.append(
            Finding(
                "rate_gap",
                "warning",
                f"{len(gaps)} stretch(es) of more than {MAX_QUIET_WEEKDAYS} weekdays without a "
                "value. Nothing was filled in.",
                len(gaps),
                {"gaps": gaps[:DETAIL_LIMIT]},
                subject_type=SUBJECT,
            )
        )
    if outcome.accepted:
        latest = outcome.accepted[-1][0].obs_date
        behind = weekdays_between(latest, as_of + timedelta(days=1))
        if behind > STALE_AFTER_WEEKDAYS:
            outcome.findings.append(
                Finding(
                    "stale_latest_rate",
                    "warning",
                    f"The latest value ({latest.isoformat()}) is {behind} weekdays older than "
                    f"the run date ({as_of.isoformat()}).",
                    1,
                    {"latest_date": latest.isoformat(), "weekdays_behind": behind},
                    subject_type=SUBJECT,
                )
            )
    if not outcome.findings:
        outcome.findings.append(
            Finding(
                "rate_checks",
                "passed",
                f"All {len(outcome.accepted)} rate observation(s) passed every check.",
                len(outcome.accepted),
                subject_type=SUBJECT,
            )
        )
    return outcome
