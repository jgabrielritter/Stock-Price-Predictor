"""Phase 6 write-up: the legacy method next to FinSight's walk-forward forecasting.

ALL DATA IN THIS SCRIPT IS SYNTHETIC. Two kinds of invented price series are used:

* seeded geometric random walks (the Phase 0 audit series): nothing is predictable, so the best
  forecast is "no change" and any method that beats it is measuring something wrong;
* seeded "regime" series whose daily drift flips sign every 60 trading days: momentum is real,
  so an honest method should find it.

For each series it reports the ratio of a method's mean absolute error to the naive "no change"
error (below 1 beats naive):

* legacy, as published: the Random Forest with the script's shuffled train/test split;
* legacy, chronological: the same model, trained on the first 80 % and tested on the rest;
* FinSight: ``ridge_momentum`` on 5-day log returns, walk-forward with an expanding window and a
  horizon-length gap, against the ``zero_return`` baseline (the random walk), with the verdict.

Run from the repository root with the legacy dependencies (legacy/requirements.txt):
    python -I legacy/audit/compare_with_walk_forward.py
"""

from __future__ import annotations

import pathlib
import sys

import numpy as np

AUDIT = pathlib.Path(__file__).resolve().parent
ROOT = AUDIT.parents[1]
sys.path.insert(0, str(AUDIT))
sys.path.insert(0, str(ROOT / "backend"))

import reproduce_findings as rf  # noqa: E402  (loads the legacy module unmodified)
from sklearn.ensemble import RandomForestRegressor  # noqa: E402
from sklearn.metrics import mean_absolute_error  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402

from app.forecasting import evaluation as ev  # noqa: E402  (pure Python, no database)
from app.forecasting.returns import RETURN_BASELINES, RETURN_MODELS  # noqa: E402

SEEDS = 20
N = 750
HORIZON = 5


def regime_prices(seed: int) -> np.ndarray:
    rng = np.random.default_rng(1000 + seed)
    t = np.arange(N)
    drift = np.where(np.sin(2 * np.pi * t / 120) >= 0, 0.004, -0.004)
    return 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.008, N)))


def legacy_ratios(close: np.ndarray) -> tuple[float, float]:
    """The legacy features and target (prepare_data, unmodified), split two ways."""
    frame = rf.synthetic_prices(n=N)
    frame["Close"] = close
    frame["Adj Close"] = close
    X, y = rf.lp.prepare_data(frame.copy(), "Close")
    keep = ~np.isnan(y)
    X, y = X[keep].reshape(keep.sum(), -1), y[keep]
    naive = close[np.arange(len(y)) + rf.WINDOW - 1]
    n, cut = len(y), int(len(y) * 0.8)
    train, test = train_test_split(np.arange(n), test_size=0.2, random_state=42)
    ratios = []
    for a, b in ((train, test), (np.arange(cut), np.arange(cut, n))):
        model = RandomForestRegressor(n_estimators=100, random_state=42, n_jobs=-1).fit(X[a], y[a])
        ratios.append(mean_absolute_error(y[b], model.predict(X[b])) / mean_absolute_error(y[b], naive[b]))
    return ratios[0], ratios[1]


def finsight(close: np.ndarray) -> tuple[float, str, int]:
    returns = list(np.diff(np.log(close)))
    model = RETURN_MODELS["ridge_momentum"]
    records = ev.backtest_returns(returns, HORIZON, [model, *RETURN_BASELINES], 0)
    scores = [ev.score(records, f.name, None) for f in (model, *RETURN_BASELINES)]
    zero = next(s for s in scores if s.series == "zero_return")
    return scores[0].mae / zero.mae, ev.verdict(scores[0], scores[1:]).status, scores[0].forecasts


def summarize(label: str, series: list[np.ndarray]) -> None:
    rows = []
    for close in series:
        shuffled, chronological = legacy_ratios(close)
        ratio, status, forecasts = finsight(close)
        rows.append((shuffled, chronological, ratio, status, forecasts))
    data = np.array([r[:3] for r in rows])
    beats = sum(r[3] == "beats_baselines" for r in rows)
    print(f"{label} ({len(rows)} seeds, {N} prices each)")
    print(f"    legacy, shuffled split (as published): mean ratio {data[:, 0].mean():.2f}")
    print(f"    legacy, chronological split:           mean ratio {data[:, 1].mean():.2f}; "
          f"worse than naive in {int((data[:, 1] > 1).sum())}/{len(rows)}")
    print(f"    FinSight walk-forward, ridge_momentum vs zero_return ({HORIZON}-day, "
          f"{rows[0][4]} out-of-sample forecasts each): mean ratio {data[:, 2].mean():.2f}; "
          f"verdict 'beats_baselines' in {beats}/{len(rows)}")


if __name__ == "__main__":
    print("SYNTHETIC DATA ONLY: results describe methods, not any real security.\n")
    walks = {
        drift: [rf.synthetic_prices(n=N, seed=s, drift=drift)["Close"].to_numpy() for s in range(SEEDS)]
        for drift in (0.0003, 0.0015)
    }
    for drift, series in walks.items():
        summarize(f"Random walk, drift {drift}", series)
    summarize("Regime series (real momentum)", [regime_prices(s) for s in range(SEEDS)])
