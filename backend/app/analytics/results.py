"""The result contract every FinSight metric calculator returns (FINANCIAL_METHODOLOGY.md §1).

A metric that cannot be computed returns a status and reason instead of a number. It never
returns 0 as a stand-in for missing data. Values are exact decimals: nothing is rounded
before display. Every result lists the inputs it used (or found missing), so the value can be
traced to the normalized facts and, from there, to the SEC filings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal


class MetricStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_MEANINGFUL = "not_meaningful"
    NOT_APPLICABLE = "not_applicable"


# How an input relates to the period being calculated.
InputRole = Literal["period", "period_end", "opening_balance", "prior_period"]
# used: part of the calculation. missing / invalid / other_currency: why the result is
# unavailable. not_reported: an optional input the company does not report, left out of the
# formula and shown so the assumption is visible. not_additive: no trailing-twelve-month sum.
InputStatus = Literal[
    "used", "missing", "invalid", "other_currency", "not_reported", "not_additive"
]


@dataclass(frozen=True)
class MetricInputValue:
    line_item: str
    role: InputRole
    status: InputStatus
    fiscal_year: int
    fiscal_period: str
    period_end: date | None = None
    value: Decimal | None = None
    fact_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class MetricResult:
    metric_id: str
    status: MetricStatus
    value: Decimal | None = None
    reason: str | None = None
    inputs: tuple[MetricInputValue, ...] = ()

    def __post_init__(self) -> None:
        if self.status is MetricStatus.OK:
            if self.value is None:
                raise ValueError("an 'ok' metric result requires a value")
            if self.reason is not None:
                raise ValueError("an 'ok' metric result must not carry a reason")
        else:
            if self.value is not None:
                raise ValueError(f"a '{self.status}' metric result must not carry a value")
            if not self.reason:
                raise ValueError(f"a '{self.status}' metric result requires a reason")
