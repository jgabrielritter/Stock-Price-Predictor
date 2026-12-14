"""H-day log-return forecasters for securities (docs/FINANCIAL_METHODOLOGY.md §6).

The input is a security's daily log returns r(0..N−1), oldest first, from adjusted closes. The
target at origin t (the last return known) is the H-day log return R(t) = r(t+1) + … + r(t+H):
FinSight forecasts returns over an explicit horizon, never price levels.

Baselines:

* ``zero_return``: R̂ = 0, the random walk (tomorrow's price is today's).
* ``historical_mean``: R̂ = H × the mean daily log return up to t.

Model:

* ``ridge_momentum``: ridge regression of R on the mean daily return over the previous 1, 5, 21
  and 63 days. Training rows are the origins s whose whole target window ends by t
  (s + H ≤ t): a gap of H days, so no training target overlaps the period being forecast.
  Features are standardized on those rows only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.forecasting.linear import fit_ridge

FEATURE_WINDOWS = (1, 5, 21, 63)
WARMUP = max(FEATURE_WINDOWS) - 1  # first origin index with every feature defined
RETURN_RIDGE_ALPHA = 10.0
HORIZONS = (5, 21, 63)

Role = Literal["baseline", "model"]
Params = dict[str, float | int | str]


class ReturnsTooShortError(ValueError):
    def __init__(self, name: str, have: int, need: int) -> None:
        super().__init__(f"{name} needs at least {need} daily returns; {have} available.")
        self.have = have
        self.need = need


@dataclass(frozen=True)
class ReturnFit:
    value: float
    params: Params = field(default_factory=dict)


class ReturnForecaster(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def role(self) -> Role: ...
    @property
    def description(self) -> str: ...

    def min_returns(self, horizon: int) -> int: ...

    def forecast(self, returns: Sequence[float], horizon: int) -> ReturnFit: ...


def horizon_return(returns: Sequence[float], origin: int, horizon: int) -> float:
    """R(t): the sum of the ``horizon`` daily log returns after ``origin``."""
    if origin + horizon >= len(returns):
        raise ValueError("The target window runs past the last return.")
    return sum(returns[origin + 1 : origin + horizon + 1])


def momentum_features(returns: Sequence[float], origin: int) -> list[float]:
    """Mean daily log return over the 1, 5, 21 and 63 days ending at ``origin`` (inclusive)."""
    if origin < WARMUP:
        raise ValueError(f"Features need {WARMUP + 1} returns up to the origin.")
    return [sum(returns[origin - w + 1 : origin + 1]) / w for w in FEATURE_WINDOWS]


def _check(forecaster: ReturnForecaster, returns: Sequence[float], horizon: int) -> None:
    if horizon < 1:
        raise ValueError("The horizon must be at least one day.")
    need = forecaster.min_returns(horizon)
    if len(returns) < need:
        raise ReturnsTooShortError(forecaster.name, len(returns), need)


@dataclass(frozen=True)
class ZeroReturn:
    name: str = "zero_return"
    role: Role = "baseline"
    description: str = "No change: the random walk, which forecasts today's price."

    def min_returns(self, horizon: int) -> int:
        return 1

    def forecast(self, returns: Sequence[float], horizon: int) -> ReturnFit:
        _check(self, returns, horizon)
        return ReturnFit(0.0)


@dataclass(frozen=True)
class HistoricalMean:
    name: str = "historical_mean"
    role: Role = "baseline"
    description: str = "The average daily log return so far, times the horizon."

    def min_returns(self, horizon: int) -> int:
        return 1

    def forecast(self, returns: Sequence[float], horizon: int) -> ReturnFit:
        _check(self, returns, horizon)
        return ReturnFit(horizon * sum(returns) / len(returns))


@dataclass(frozen=True)
class RidgeMomentum:
    name: str = "ridge_momentum"
    role: Role = "model"
    alpha: float = RETURN_RIDGE_ALPHA
    min_training_rows: int = 60
    description: str = (
        "Ridge regression of the H-day return on the mean daily return over the previous 1, 5, "
        "21 and 63 days, trained only on windows that end before the forecast starts."
    )

    def min_returns(self, horizon: int) -> int:
        # The last origin is N−1; training origins run from WARMUP to N−1−H.
        return WARMUP + self.min_training_rows + horizon

    def forecast(self, returns: Sequence[float], horizon: int) -> ReturnFit:
        _check(self, returns, horizon)
        origin = len(returns) - 1
        train = range(WARMUP, origin - horizon + 1)
        rows = [momentum_features(returns, s) for s in train]
        targets = [horizon_return(returns, s, horizon) for s in train]
        model = fit_ridge(rows, targets, self.alpha)
        params: Params = {"ridge_alpha": self.alpha, "training_rows": len(rows)}
        return ReturnFit(model.predict(momentum_features(returns, origin)), params)


RETURN_BASELINES: tuple[ReturnForecaster, ...] = (ZeroReturn(), HistoricalMean())
RETURN_MODELS: dict[str, ReturnForecaster] = {m.name: m for m in (RidgeMomentum(),)}
