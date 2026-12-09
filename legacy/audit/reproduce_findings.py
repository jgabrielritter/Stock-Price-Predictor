"""Reproduce the Phase 0 audit findings for legacy/stock_price_predictor.py.

ALL DATA IN THIS SCRIPT IS SYNTHETIC (a seeded geometric random walk). It is not market
data and must never be presented as such. Synthetic data is used deliberately: on a random
walk the best possible forecast of tomorrow is (approximately) today's price, so any
evaluation method that reports a model beating that naive baseline is suspect.

Run from the repository root:
    python -I legacy/audit/reproduce_findings.py
"""
from __future__ import annotations

import builtins
import importlib.util
import pathlib
import warnings

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import yfinance as yf
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

warnings.filterwarnings("ignore")
LEGACY = pathlib.Path(__file__).resolve().parents[1] / "stock_price_predictor.py"
spec = importlib.util.spec_from_file_location("legacy_predictor", LEGACY)
lp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lp)
WINDOW = 10  # legacy prepare_data default n_features


def synthetic_prices(n: int = 750, seed: int = 0, drift: float = 0.0003, multiindex: bool = False) -> pd.DataFrame:
    """SYNTHETIC OHLCV frame shaped like yfinance output (2024-era or current MultiIndex shape)."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
    df = pd.DataFrame(
        {"Open": close * (1 + rng.normal(0, 0.003, n)), "High": close * 1.01, "Low": close * 0.99,
         "Close": close, "Adj Close": close, "Volume": rng.integers(1_000_000, 5_000_000, n)},
        index=idx,
    )
    if multiindex:  # current yfinance default: auto_adjust=True (no Adj Close), (Price, Ticker) columns
        df = df.drop(columns="Adj Close")[["Close", "High", "Low", "Open", "Volume"]]
        df.columns = pd.MultiIndex.from_product([df.columns, ["SYN"]], names=["Price", "Ticker"])
    return df


def finding_end_to_end() -> None:
    print("F1  main() end to end (network call and plot display patched out)")
    go.Figure.show = lambda self, *a, **k: None
    for multi in (False, True):
        yf.download = lambda *a, multi=multi, **k: synthetic_prices(multiindex=multi)
        answers = iter(["SYN", "2020-01-01", "2022-12-31"])
        builtins.input = lambda prompt="": next(answers)
        try:
            lp.main()
            print(f"    columns multiindex={multi}: completed")
        except Exception as exc:  # report, do not hide
            print(f"    columns multiindex={multi}: FAILED {type(exc).__name__}: {exc}")


def finding_target() -> None:
    print("F2  target construction")
    df = synthetic_prices()
    close = df["Close"].to_numpy()
    X, y = lp.prepare_data(df.copy(), "Close")
    print(f"    samples={len(y)}; NaN targets={int(np.isnan(y).sum())} (last sample); "
          "build_model silently replaces it with mean(y_train)")
    i = 5
    last_row = i + WINDOW - 1
    k = [k for k in range(4) if np.isclose(y[i], close[last_row + k])]
    print(f"    window's last row = {last_row}; target equals Close[last_row + {k}] -> forecast horizon is 2 trading days, not 1")


def _rf_vs_naive(seed: int, drift: float) -> tuple[float, float]:
    df = synthetic_prices(seed=seed, drift=drift)
    close = df["Close"].to_numpy()
    X, y = lp.prepare_data(df.copy(), "Close")
    keep = ~np.isnan(y)
    X, y = X[keep].reshape(keep.sum(), -1), y[keep]
    naive = close[np.arange(len(y)) + WINDOW - 1]  # last observed close in the window
    n, cut = len(y), int(len(y) * 0.8)
    tr, te = train_test_split(np.arange(n), test_size=0.2, random_state=42)  # legacy split
    ratios = []
    for a, b in ((tr, te), (np.arange(cut), np.arange(cut, n))):
        pred = RandomForestRegressor(n_estimators=100, random_state=42, n_jobs=-1).fit(X[a], y[a]).predict(X[b])
        ratios.append(mean_absolute_error(y[b], pred) / mean_absolute_error(y[b], naive[b]))
    return ratios[0], ratios[1]


def finding_leakage(seeds: int = 20) -> None:
    print(f"F3  evaluation validity: RF MAE / naive MAE, mean of {seeds} seeds (<1 means RF beats naive)")
    for drift in (0.0003, 0.0015):
        r = np.array([_rf_vs_naive(s, drift) for s in range(seeds)])
        print(f"    drift={drift}: random split (legacy) = {r[:, 0].mean():.2f}; "
              f"chronological split = {r[:, 1].mean():.2f}; chronological worse than naive in {int((r[:, 1] > 1).sum())}/{seeds}")


def finding_plot() -> None:
    print("F4  plot alignment")
    df = synthetic_prices()
    close = df["Close"].to_numpy()
    _, _, _, y_test = lp.split_data(*lp.prepare_data(df.copy(), "Close"))
    plotted_dates = df.index[-len(y_test):]
    matches = sum(np.isclose(v, close[df.index.get_loc(d)]) for v, d in zip(y_test, plotted_dates))
    print(f"    {len(y_test)} shuffled test targets plotted against the last {len(y_test)} dates; "
          f"values equal to the close on their plotted date: {matches}")
    print("    prediction hovertemplate uses '%Y-%m-d' (missing '%' before d)")


if __name__ == "__main__":
    print("SYNTHETIC DATA ONLY: results describe the legacy method, not any real security.\n")
    finding_end_to_end()
    finding_target()
    finding_leakage()
    finding_plot()
