"""Scenarios and one-way sensitivity (docs/FINANCIAL_METHODOLOGY.md §6, items 7 and 8).

Scenarios are **assumptions the owner states**, not statistical intervals. The only driver is a
growth adjustment g, in percentage points per year, applied to the base path:

    scenario(h) = base(h) + |base(h)| × ((1 + g/100)^(h/m) − 1)

so a positive g raises every value (a loss shrinks), a negative g lowers it, and g = 0 is the
base path. Defaults are +5 (bull) and −5 (bear). Scenarios apply to fundamentals only: an
assumed return would be a prediction, not a sensitivity.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.forecasting.levels import SEASON

DEFAULT_BULL_PP = 5.0
DEFAULT_BEAR_PP = -5.0
GROWTH_LIMIT_PP = 50.0
SENSITIVITY_STEPS_PP = (-10.0, -5.0, 0.0, 5.0, 10.0)


def adjusted_path(base: Sequence[float], growth_pp: float, m: int = SEASON) -> list[float]:
    if not -GROWTH_LIMIT_PP <= growth_pp <= GROWTH_LIMIT_PP:
        raise ValueError(f"A growth adjustment must be within ±{GROWTH_LIMIT_PP:g} points.")
    factor = 1 + growth_pp / 100
    return [value + abs(value) * (factor ** (h / m) - 1) for h, value in enumerate(base, start=1)]


@dataclass(frozen=True)
class SensitivityRow:
    growth_pp: float
    final_value: float  # the last step of the horizon
    total: float  # the sum over the horizon (e.g. the next four quarters)


def sensitivity(
    base: Sequence[float], steps: Sequence[float] = SENSITIVITY_STEPS_PP
) -> list[SensitivityRow]:
    rows = []
    for growth in steps:
        path = adjusted_path(base, growth)
        rows.append(SensitivityRow(growth, path[-1], sum(path)))
    return rows
