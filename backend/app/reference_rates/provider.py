"""The rate provider protocol and the frame every provider returns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

SERIES_RE = re.compile(r"^[A-Z0-9_]{1,32}$")
DEFAULT_SERIES = "DTB3"


def normalize_series(value: str) -> str:
    """Upper-case and check a series code such as DTB3. Raises ValueError for anything else."""
    series = value.strip().upper()
    if not SERIES_RE.match(series):
        raise ValueError(
            "A series code is 1 to 32 characters: letters, digits or '_' (for example DTB3)."
        )
    return series


@dataclass(frozen=True)
class RateObservation:
    """One dated value in percent per year. ``value_percent`` is None when the source lists the
    date without a value (FRED's ``.``, an empty CSV cell): missing, never zero."""

    obs_date: date
    value_percent: Decimal | None


@dataclass(frozen=True)
class RateFrame:
    series_code: str
    observations: list[RateObservation]
    metadata: dict[str, str] = field(default_factory=dict)


class RateProvider(Protocol):
    """Observations for one series. Implementations raise a ``MarketDataError`` subclass on any
    failure; an empty ``observations`` list means the provider answered with no dates in the
    range."""

    source_code: str

    def observations(self, series: str, start: date | None, end: date | None) -> RateFrame: ...
