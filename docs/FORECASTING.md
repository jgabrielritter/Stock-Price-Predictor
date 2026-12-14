# Forecasting (Phase 6)

FinSight forecasts three things: a company's **quarterly revenue** and **quarterly net income** (from its SEC filings), and a security's **log return** over 5, 21 or 63 trading days (from stored prices). Every forecast is an **estimate**. It is shown with its model, training window, as-of date, the baselines it has to beat, an out-of-sample evaluation, and its limitations. The rules are in [FINANCIAL_METHODOLOGY.md §6](FINANCIAL_METHODOLOGY.md#6-forecasting). This document describes how they are implemented, and compares the result with the legacy Random Forest script this repository started from.

Forecasting is **local only**, like portfolios and risk: the API answers `403 local-only-feature` unless `FINSIGHT_ENV` is `development` or `test`.

## 1. Models and baselines

All of it is pure Python in `backend/app/forecasting/`. No numerical library is added, so every number can be checked by hand. The unit tests in `backend/tests/unit/test_forecasting_core.py` do that.

| Target | Role | Name | What it forecasts |
|---|---|---|---|
| Revenue, net income | baseline | `seasonal_naive` | The same quarter one year earlier |
| | baseline | `seasonal_naive_drift` | The seasonal naive value plus the mean year-over-year change, once per year ahead |
| | model | `holt_winters` | Additive Holt-Winters: level, trend with optional damping φ, additive seasonality (m = 4), in error-correction form. α, β, γ and φ come from a fixed grid (β ≤ α, γ ≤ 1 − α), chosen by the smallest in-sample one-step squared error. Initial states come from the first two years. Needs 12 quarters |
| | model | `ridge_seasonal_lags` | Ridge regression (λ = 1) of the year-over-year change on its previous four values, forecast recursively. Needs 12 quarters |
| Log return | baseline | `zero_return` | No change: the random walk |
| | baseline | `historical_mean` | The mean daily log return so far × H |
| | model | `ridge_momentum` | Ridge regression (λ = 10) of the H-day log return on the mean daily return over the previous 1, 5, 21 and 63 days. It trains only on windows whose target ended by the forecast origin, so no training target overlaps the period being forecast. Needs 62 + 60 + H daily returns |

Ridge features are standardized with the mean and standard deviation of that fit's training rows only, inside every backtest fit.

## 2. Point in time

A run has an **as-of date** D (default: today; never in the future).

* **Fundamentals.** Only raw SEC facts with `filed_date ≤ D` are normalized, with the same normalizer as the rest of FinSight ([SEC_INGESTION.md](SEC_INGESTION.md)). The training series is the contiguous run of quarters, in USD, that ends at the latest quarter. A value that failed validation counts as a gap. Q4 is usually derived (fiscal year minus nine months), as everywhere in FinSight.
* **Backtest origins replay the filings.** FinSight normalizes again at every distinct filing date up to D. The history at an origin is the series as it stood on the date that quarter was **first** filed. A restatement filed later is therefore used only as an actual, never as an input the model could not have had. The run lists the quarters whose value changed after first filing (`restated_periods`).
* **Returns.** Only prices dated on or before D are used, from the security's valuation source (as in portfolios and risk), with adjusted closes when every price has one. Stored prices are not versioned, so a later correction to a price changes history; the run says so.

## 3. Evaluation

* **Walk-forward with an expanding window.** Every forecaster runs at the same origins and steps. Quarterly: every quarter with enough history, up to the horizon (1–8 quarters). Returns: non-overlapping H-day test windows.
* **Metrics** per series: MAE, RMSE, bias (mean of forecast − actual), MASE, and MAPE when meaningful (never for returns).
* **Verdict.** `beats_baselines` only when the model's out-of-sample MAE is below **every** baseline's over at least 8 backtest forecasts. Otherwise `does_not_beat_baseline` names the baseline that won, and the page says to prefer it. With fewer than 8 forecasts the verdict is `not_enough_evaluation`. No significance test is applied: a narrow win on a short history can be luck.
* **Intervals** are empirical: the 10th to 90th percentile of the model's own backtest errors at each step (an 80% interval). A step with fewer than 8 errors has no interval. The interval is not a guaranteed coverage, and a biased model's point can sit outside its own interval.
* **Scenarios** (fundamentals only) apply one stated driver, a growth adjustment g in percentage points per year, to the model path: base(h) + |base(h)| × ((1 + g/100)^(h/4) − 1). Bull defaults to +5 and bear to −5; the owner can set either from −50 to +50. **Sensitivity** is a one-way table of the same driver at −10, −5, 0, +5 and +10.
* **Forecast versus actual.** A stored run is compared, on read, with the data now available: quarters filed since the run, or prices H trading days after the run's last price. `GET /forecasts/accuracy` aggregates those realized errors per target and series.

On the SYNTHETIC retail fixture (28 quarters, as of 2025-03-01, 4 quarters ahead, 58 backtest forecasts each) the verdicts differ by model. That is the point of showing baselines:

| Model | Model MAE | seasonal_naive MAE | seasonal_naive_drift MAE | Verdict |
|---|---|---|---|---|
| holt_winters | $12.76M | $40.15M | $6.97M | does not beat `seasonal_naive_drift` |
| ridge_seasonal_lags | $5.64M | $40.15M | $6.97M | beats its baselines |

These are invented figures for an invented company; they say nothing about real companies.

## 4. Storage, API and page

* Tables `forecast_runs`, `forecast_points` and `forecast_evaluations` (migration `0005`; [DATA_DICTIONARY.md](DATA_DICTIONARY.md#forecasting--implemented-phase-6)). A run that cannot be computed is not stored; the request fails with the reason.
* Endpoints under `/api/v1/forecasts` ([API_CONTRACTS.md §7](API_CONTRACTS.md#7-phase-6-endpoints-forecasting-implemented)).
* The **Forecasting** page runs a model for a company or security, lists stored runs, and shows one run. The run view has the verdict, a chart of the recent history and the forecast with its interval band and the strongest baseline (with a table view and keyboard reading), the forecast table with every baseline and the scenarios, the evaluation, sensitivity, forecast versus actual, the inputs, and the limitations. Deleting a run asks for a named confirmation.

## 5. Compared with the legacy method

The repository began as `stock_price_predictor.py`: a Random Forest on ten days of scaled OHLCV that predicts the close, with an MAE from a **shuffled** train/test split ([PROJECT_AUDIT.md §5](PROJECT_AUDIT.md#5-defects-in-the-prediction-model)). Phase 6 ran both methods on the same **SYNTHETIC** price series, offline, with the legacy code unmodified. The script is `legacy/audit/compare_with_walk_forward.py` at commit `1d02d43`, the last commit that contains `legacy/`. The table gives each method's MAE divided by the naive "no change" MAE; below 1 beats naive. 20 seeds per row, 750 prices per series.

| Synthetic series | Legacy, shuffled split (as published) | Legacy, chronological split | FinSight walk-forward, `ridge_momentum` vs `zero_return` (5-day, 124 forecasts per series) |
|---|---|---|---|
| Random walk, drift 0.03%/day | 0.98 | 2.09 (worse than naive 20/20) | 1.05; claims to beat its baselines 0/20 |
| Random walk, drift 0.15%/day | 0.97 | 5.41 (worse than naive 20/20) | 1.03; claims to beat its baselines 0/20 |
| Regime series (60-day up and down drifts: real momentum) | 0.94 | 1.49 (worse than naive 17/20) | 0.82; beats its baselines 20/20 |

What this shows:

* On a random walk nothing can beat "no change". The legacy evaluation still reports roughly naive-level accuracy, because shuffling lets the model see the days around each test day. Tested in time order, it is 2–5× **worse** than naive. FinSight's walk-forward is a little worse than naive too (the honest answer), and labels the model as not beating its baseline every time.
* When there is a real signal, the legacy model still loses to naive in time order. It predicts price levels, which a tree ensemble cannot extrapolate. FinSight's return model finds the signal and says so, out of sample.
* Neither result is about real markets. The series are invented to have a known answer.

Reproduce with the legacy dependencies (Python 3.13, `legacy/requirements.txt` at that commit; no network access needed):

```bash
git worktree add ../finsight-legacy 1d02d43
```

```bash
cd ../finsight-legacy && uv venv .venv-legacy -p 3.13 && VIRTUAL_ENV=.venv-legacy uv pip install -r legacy/requirements.txt
```

```bash
.venv-legacy/bin/python -I legacy/audit/compare_with_walk_forward.py
```

It takes about a minute. After this comparison `legacy/` was removed, as the owner decided ([ROADMAP.md, decisions made](ROADMAP.md#decisions-made)). Git history and [PROJECT_AUDIT.md](PROJECT_AUDIT.md) keep the record.

## 6. Limitations

* The models see one series each: no guidance, acquisitions, accounting changes, macro conditions or news.
* Holt-Winters is additive. A business whose seasonal swing grows with its size is better served by a multiplicative form, which is not implemented; the baseline comparison shows when that matters.
* No significance test separates a real win from luck. Few backtest forecasts mean a weak verdict.
* Intervals are empirical and assume future errors look like past ones.
* Scenarios use one driver (growth). A margin driver is not implemented.
* Return forecasts are not price targets, trading signals or investment advice, and include no transaction costs.
* Everything has been tested only on SYNTHETIC fixtures. No live SEC, FRED, Tiingo or Yahoo Finance request was made.
