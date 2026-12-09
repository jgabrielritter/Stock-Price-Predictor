"""The result contract every FinSight metric calculator returns (FINANCIAL_METHODOLOGY.md §1).

A metric that cannot be computed returns a status and reason instead of a number. It never
returns 0 as a stand-in for missing data.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MetricStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_MEANINGFUL = "not_meaningful"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class MetricResult:
    metric_id: str
    status: MetricStatus
    value: float | None = None
    reason: str | None = None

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
