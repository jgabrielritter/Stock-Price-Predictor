"""Walk-forward backtests, error metrics, the baseline verdict and empirical intervals
(docs/FINANCIAL_METHODOLOGY.md §6).

* **Walk-forward, expanding window.** At each origin a forecaster sees only the history known at
  that origin and forecasts the following steps; the forecasts are compared with the actuals.
  Nothing is shuffled. Every forecaster is evaluated at the same origins and steps.
* **Point in time.** A level origin carries its own history, so a company backtest can use the
  values that had been filed by then rather than later restatements.
* **Metrics** on errors e = forecast − actual: MAE, RMSE, bias (mean e), MASE (mean of |e|
  divided by the origin's in-sample naive MAE: the seasonal naive one-step error for levels,
  the zero-return error for returns) and MAPE, which is reported only when every actual is at
  least 5% of the series' mean absolute value away from zero.
* **Verdict.** The model beats its baselines only if its MAE is below every baseline's MAE over
  at least ``MIN_FORECASTS`` backtest forecasts. Otherwise the run says which baseline it did
  not beat. No significance test is applied.
* **Intervals** are empirical: the 10th and 90th percentiles of the model's backtest errors at
  each step (an 80% interval), needing ``MIN_INTERVAL_ERRORS`` errors at that step.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.forecasting.levels import SEASON, HistoryTooShortError, LevelForecaster
from app.forecasting.returns import ReturnForecaster, horizon_return

MIN_FORECASTS = 8
MIN_INTERVAL_ERRORS = 8
INTERVAL_LEVEL = 0.8
MAPE_FLOOR_SHARE = 0.05


@dataclass(frozen=True)
class Origin:
    index: int  # position in the final series of the last value known at the origin
    history: tuple[float, ...]


@dataclass(frozen=True)
class Record:
    series: str
    origin: int
    step: int
    forecast: float
    actual: float
    scale: float | None  # the origin's in-sample naive MAE (None when it is zero)

    @property
    def error(self) -> float:
        return self.forecast - self.actual


def quantile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (Hyndman–Fan type 7)."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("quantile of an empty sequence")
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def seasonal_scale(history: Sequence[float], m: int = SEASON) -> float | None:
    diffs = [abs(history[t] - history[t - m]) for t in range(m, len(history))]
    if not diffs:
        return None
    scale = sum(diffs) / len(diffs)
    return scale if scale > 0 else None


# ---------------------------------------------------------------------------- backtests


def level_origins(final: Sequence[float], min_history: int) -> list[Origin]:
    """Origins without vintages: the history at origin t is the final series up to t."""
    return [Origin(t, tuple(final[: t + 1])) for t in range(min_history - 1, len(final) - 1)]


def backtest_levels(
    final: Sequence[float],
    origins: Iterable[Origin],
    horizon: int,
    forecasters: Sequence[LevelForecaster],
) -> list[Record]:
    records: list[Record] = []
    for origin in origins:
        steps = min(horizon, len(final) - 1 - origin.index)
        if steps < 1 or any(len(origin.history) < f.min_history for f in forecasters):
            continue
        scale = seasonal_scale(origin.history)
        for forecaster in forecasters:
            try:
                path = forecaster.forecast(origin.history, steps).path
            except HistoryTooShortError:  # pragma: no cover - filtered above
                continue
            for step, value in enumerate(path, start=1):
                records.append(
                    Record(
                        forecaster.name,
                        origin.index,
                        step,
                        value,
                        final[origin.index + step],
                        scale,
                    )
                )
    return records


def return_origins(count: int, horizon: int, first: int) -> list[int]:
    """Non-overlapping test windows: t = first, first + H, … while t + H ≤ count − 1."""
    return list(range(first, count - horizon, horizon))


def backtest_returns(
    returns: Sequence[float],
    horizon: int,
    forecasters: Sequence[ReturnForecaster],
    first_origin: int,
) -> list[Record]:
    records: list[Record] = []
    need = max(f.min_returns(horizon) for f in forecasters)
    for origin in return_origins(len(returns), horizon, max(first_origin, need - 1)):
        known = returns[: origin + 1]
        actual = horizon_return(returns, origin, horizon)
        in_sample = [abs(horizon_return(known, s, horizon)) for s in range(origin - horizon + 1)]
        scale = sum(in_sample) / len(in_sample) if in_sample else 0.0
        for forecaster in forecasters:
            value = forecaster.forecast(known, horizon).value
            records.append(
                Record(forecaster.name, origin, 1, value, actual, scale if scale > 0 else None)
            )
    return records


# ---------------------------------------------------------------------------- metrics


@dataclass(frozen=True)
class Score:
    series: str
    forecasts: int
    origins: int
    mae: float | None
    rmse: float | None
    bias: float | None
    mase: float | None
    mape: float | None
    mape_note: str | None


def mape_floor(values: Sequence[float]) -> float:
    return MAPE_FLOOR_SHARE * sum(abs(v) for v in values) / len(values)


def score(records: Sequence[Record], series: str, floor: float | None) -> Score:
    own = [r for r in records if r.series == series]
    if not own:
        return Score(series, 0, 0, None, None, None, None, None, "No backtest forecasts.")
    errors = [r.error for r in own]
    n = len(errors)
    mae = sum(abs(e) for e in errors) / n
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    bias = sum(errors) / n
    scaled = [abs(r.error) / r.scale for r in own if r.scale]
    mase = sum(scaled) / len(scaled) if len(scaled) == n else None
    mape: float | None = None
    note: str | None = None
    if floor is None:
        note = "Not meaningful for returns, which are often close to zero."
    elif any(abs(r.actual) < floor for r in own):
        note = (
            "Not meaningful: some actuals are within 5% of the series' mean absolute value of zero."
        )
    else:
        mape = sum(abs(r.error) / abs(r.actual) for r in own) / n
    return Score(series, n, len({r.origin for r in own}), mae, rmse, bias, mase, mape, note)


VerdictStatus = Literal["beats_baselines", "does_not_beat_baseline", "not_enough_evaluation"]


@dataclass(frozen=True)
class Verdict:
    status: VerdictStatus
    detail: str
    not_beaten: tuple[str, ...] = ()


def verdict(model: Score, baselines: Sequence[Score]) -> Verdict:
    if model.mae is None or model.forecasts < MIN_FORECASTS:
        return Verdict(
            "not_enough_evaluation",
            f"Only {model.forecasts} backtest forecast(s); at least {MIN_FORECASTS} are needed "
            "to compare the model with its baselines.",
        )
    not_beaten = tuple(b.series for b in baselines if b.mae is not None and model.mae >= b.mae)
    if not_beaten:
        return Verdict(
            "does_not_beat_baseline",
            f"Out of sample, the model's mean absolute error is not lower than "
            f"{', '.join(not_beaten)}. Prefer the baseline.",
            not_beaten,
        )
    return Verdict(
        "beats_baselines",
        f"Out of sample, the model's mean absolute error is lower than every baseline's over "
        f"{model.forecasts} backtest forecasts. No significance test is applied.",
    )


# ---------------------------------------------------------------------------- intervals


@dataclass(frozen=True)
class IntervalOffsets:
    """Add to a point forecast: lower = point + low, upper = point + high."""

    low: float
    high: float
    errors: int


def interval_offsets(
    records: Sequence[Record], series: str, level: float = INTERVAL_LEVEL
) -> dict[int, IntervalOffsets]:
    by_step: dict[int, list[float]] = defaultdict(list)
    for record in records:
        if record.series == series:
            by_step[record.step].append(record.error)
    tail = (1 - level) / 2
    offsets = {}
    for step, errors in by_step.items():
        if len(errors) >= MIN_INTERVAL_ERRORS:
            # actual = forecast − error, so the band uses the error quantiles reversed.
            offsets[step] = IntervalOffsets(
                -quantile(errors, 1 - tail), -quantile(errors, tail), len(errors)
            )
    return offsets
