"""Quarterly level forecasters for company fundamentals (docs/FINANCIAL_METHODOLOGY.md §6).

A history is the values of consecutive fiscal quarters, oldest first; the season length m is 4.
Every forecaster returns a path for steps 1..h after the last value, and the parameters it
used. A forecaster refuses a history shorter than its ``min_history``.

Baselines (always shown beside the model):

* ``seasonal_naive``: ŷ(T+h) = y(T+h−m·k), k = ⌈h/m⌉ (the same quarter one year earlier).
* ``seasonal_naive_drift``: the seasonal naive value plus k × d, where d is the mean
  year-over-year change y(t) − y(t−m) over the history.

Models:

* ``holt_winters``: additive Holt-Winters (level, trend with optional damping φ, additive
  seasonality) in error-correction form. Smoothing parameters are chosen from a fixed grid by
  the smallest in-sample one-step squared error (not maximum likelihood). Initial states come
  from the first two seasons.
* ``ridge_seasonal_lags``: ridge regression of the year-over-year change z(t) = y(t) − y(t−m)
  on its previous ``LAGS`` values, standardized on the training rows only, forecast
  recursively; ŷ(T+h) = ŷ(T+h−m) + ẑ(T+h).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import product
from typing import Literal, Protocol

from app.forecasting.linear import fit_ridge

SEASON = 4
Role = Literal["baseline", "model"]
Params = dict[str, float | int | str]


class HistoryTooShortError(ValueError):
    def __init__(self, name: str, have: int, need: int) -> None:
        super().__init__(f"{name} needs at least {need} quarters of history; {have} available.")
        self.have = have
        self.need = need


@dataclass(frozen=True)
class LevelFit:
    path: list[float]
    params: Params = field(default_factory=dict)


class LevelForecaster(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def role(self) -> Role: ...
    @property
    def min_history(self) -> int: ...
    @property
    def description(self) -> str: ...

    def forecast(self, history: Sequence[float], horizon: int) -> LevelFit: ...


def _check(forecaster: LevelForecaster, history: Sequence[float], horizon: int) -> None:
    if horizon < 1:
        raise ValueError("The horizon must be at least one step.")
    if len(history) < forecaster.min_history:
        raise HistoryTooShortError(forecaster.name, len(history), forecaster.min_history)


def _seasonal_index(length: int, step: int, m: int = SEASON) -> int:
    """Index (0-based) of y(T+h−m·⌈h/m⌉) in a history of ``length`` values."""
    k = math.ceil(step / m)
    return length - 1 + step - m * k


@dataclass(frozen=True)
class SeasonalNaive:
    name: str = "seasonal_naive"
    role: Role = "baseline"
    min_history: int = SEASON
    description: str = "The same quarter one year earlier."

    def forecast(self, history: Sequence[float], horizon: int) -> LevelFit:
        _check(self, history, horizon)
        return LevelFit(
            [float(history[_seasonal_index(len(history), h)]) for h in range(1, horizon + 1)]
        )


@dataclass(frozen=True)
class SeasonalNaiveDrift:
    name: str = "seasonal_naive_drift"
    role: Role = "baseline"
    min_history: int = SEASON + 1
    description: str = (
        "The same quarter one year earlier, plus the average year-over-year change per year ahead."
    )

    def forecast(self, history: Sequence[float], horizon: int) -> LevelFit:
        _check(self, history, horizon)
        changes = [history[t] - history[t - SEASON] for t in range(SEASON, len(history))]
        drift = sum(changes) / len(changes)
        path = [
            float(history[_seasonal_index(len(history), h)]) + math.ceil(h / SEASON) * drift
            for h in range(1, horizon + 1)
        ]
        return LevelFit(path, {"drift_per_year": drift})


# ---------------------------------------------------------------------------- Holt-Winters

ALPHAS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
BETAS = (0.0, 0.05, 0.1, 0.2)
GAMMAS = (0.0, 0.1, 0.2, 0.3)
PHIS = (0.8, 0.9, 0.98, 1.0)


@dataclass(frozen=True)
class HoltWintersState:
    level: float
    trend: float
    seasons: tuple[float, ...]  # the last m seasonal states, oldest first
    sse: float
    steps: int


def holt_winters_initial(
    history: Sequence[float], m: int = SEASON
) -> tuple[float, float, list[float]]:
    """Level and trend at the end of the first season, and the first season's seasonal states.

    b = (mean of season 2 − mean of season 1) / m; the level at the end of season 1 is
    mean(season 1) + (m − 1)/2 · b; sᵢ = yᵢ − (mean(season 1) + (i − (m − 1)/2) · b).
    """
    first = sum(history[:m]) / m
    second = sum(history[m : 2 * m]) / m
    trend = (second - first) / m
    level = first + (m - 1) / 2 * trend
    seasons = [history[i] - (first + (i - (m - 1) / 2) * trend) for i in range(m)]
    return level, trend, seasons


def holt_winters_run(
    history: Sequence[float], alpha: float, beta: float, gamma: float, phi: float, m: int = SEASON
) -> HoltWintersState:
    """Run the recursions from the end of the first season through the last value.

    ŷ(t) = l + φb + s(t−m);  e = y(t) − ŷ(t);  l ← l + φb + αe;  b ← φb + βe;  s(t) = s(t−m) + γe.
    """
    level, trend, seasons = holt_winters_initial(history, m)
    sse = 0.0
    for t in range(m, len(history)):
        season = seasons[t - m]
        error = history[t] - (level + phi * trend + season)
        sse += error * error
        level = level + phi * trend + alpha * error
        trend = phi * trend + beta * error
        seasons.append(season + gamma * error)
    return HoltWintersState(level, trend, tuple(seasons[-m:]), sse, len(history) - m)


def holt_winters_path(
    state: HoltWintersState, phi: float, horizon: int, m: int = SEASON
) -> list[float]:
    """ŷ(T+h) = l + (φ + φ² + … + φʰ)·b + s(T+h−m·⌈h/m⌉)."""
    path = []
    damped = 0.0
    for h in range(1, horizon + 1):
        damped += phi**h
        season = state.seasons[(h - 1) % m]
        path.append(state.level + damped * state.trend + season)
    return path


@dataclass(frozen=True)
class HoltWinters:
    name: str = "holt_winters"
    role: Role = "model"
    min_history: int = 3 * SEASON
    description: str = (
        "Additive Holt-Winters exponential smoothing (level, damped trend, seasonality); "
        "smoothing parameters from a fixed grid by the smallest in-sample one-step error."
    )

    def forecast(self, history: Sequence[float], horizon: int) -> LevelFit:
        _check(self, history, horizon)
        best: tuple[float, tuple[float, float, float, float], HoltWintersState] | None = None
        for alpha, beta, gamma, phi in product(ALPHAS, BETAS, GAMMAS, PHIS):
            if beta > alpha or gamma > 1 - alpha:
                continue
            state = holt_winters_run(history, alpha, beta, gamma, phi)
            if best is None or state.sse < best[0] - 1e-9 * max(1.0, best[0]):
                best = (state.sse, (alpha, beta, gamma, phi), state)
        if best is None:  # pragma: no cover - the grid always has admissible combinations
            raise ValueError("No admissible Holt-Winters parameters.")
        _, (alpha, beta, gamma, phi), state = best
        params: Params = {"alpha": alpha, "beta": beta, "gamma": gamma, "phi": phi}
        return LevelFit(holt_winters_path(state, phi, horizon), params)


# ---------------------------------------------------------------------------- ridge on lags

LAGS = 4
LEVEL_RIDGE_ALPHA = 1.0


@dataclass(frozen=True)
class RidgeSeasonalLags:
    name: str = "ridge_seasonal_lags"
    role: Role = "model"
    min_history: int = 3 * SEASON
    alpha: float = LEVEL_RIDGE_ALPHA
    description: str = (
        "Ridge regression of the year-over-year change on its previous four values "
        "(standardized on the training quarters only), forecast recursively."
    )

    def forecast(self, history: Sequence[float], horizon: int) -> LevelFit:
        _check(self, history, horizon)
        values = [float(v) for v in history]
        changes = [values[t] - values[t - SEASON] for t in range(SEASON, len(values))]
        rows = [changes[i - LAGS : i][::-1] for i in range(LAGS, len(changes))]
        targets = changes[LAGS:]
        model = fit_ridge(rows, targets, self.alpha)
        path: list[float] = []
        for _ in range(horizon):
            change = model.predict(changes[-LAGS:][::-1])
            changes.append(change)
            values.append(values[-SEASON] + change)
            path.append(values[-1])
        params: Params = {"lags": LAGS, "ridge_alpha": self.alpha, "training_rows": len(rows)}
        return LevelFit(path, params)


LEVEL_BASELINES: tuple[LevelForecaster, ...] = (SeasonalNaive(), SeasonalNaiveDrift())
LEVEL_MODELS: dict[str, LevelForecaster] = {m.name: m for m in (HoltWinters(), RidgeSeasonalLags())}
