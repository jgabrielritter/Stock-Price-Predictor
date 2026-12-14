# Project Audit — Stock-Price-Predictor → FinSight

| | |
|---|---|
| Audit date | 2026-12-09 |
| Scope | Entire repository, all branches, full Git history |
| Method | File-by-file inspection, history review, and **execution** of the legacy script (see [§4](#4-verification-performed)) |
| Reproduce | `python -I legacy/audit/reproduce_findings.py` (deps: `legacy/requirements.txt`), at commit `1d02d43`: `legacy/` was removed after Phase 6 |
| Follow-up | Phase 6 compared the legacy method with FinSight's walk-forward forecasting: [FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method) |

## 1. Summary

The repository contains **one 127-line Python script and a README**. There is no package structure, no tests, no dependency file, no configuration, no data, no notebooks and no CI. The README describes files that do not exist.

The script runs end to end, but its evaluation is methodologically invalid. It shuffles overlapping time windows into train and test sets, fits the scaler on the full dataset, and never compares against a baseline. When evaluated correctly (chronological split, naive baseline), the model is **1.9×–4.9× worse than predicting "tomorrow = today"** on synthetic random-walk data. The chart it produces plots test values against the wrong dates.

**Conclusion:** there is no application architecture to preserve. The single reusable asset is the *concept* (price-series forecasting with a scikit-learn model and an interactive chart). FinSight should be built as a new, structured codebase. The original script stays in `legacy/` as a documented reference until Phase 6 replaces it with a validated forecasting module.

> **Update after Phase 6.** Phase 6 built that module and compared it with the legacy method ([FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method)), and `legacy/` was then removed. Paths under `legacy/` in this audit refer to commit `1d02d43`, the last one that contains them. The findings below are unchanged.

## 2. Repository inventory

### 2.1 Git history and branches

| Commit | Date | Change |
|---|---|---|
| `8c8bd9f` | 2024-02-01 10:25 | Initial commit: GitHub's Python `.gitignore`, GPL-3.0 `LICENSE`, 2-line README |
| `b6d9705` | 2024-02-01 10:26 | README expanded (28 lines) |
| `23e8133` | 2024-02-01 10:26 | "Create StockPricePredictor.python": the file was actually created as **`.python`** |

Branches: `main` and `claude/epic-wright-2iw904` (the working branch, identical to `main` at audit start). There are no tags, releases, or other contributors.

### 2.2 Files at audit start

| Path | Status | Notes |
|---|---|---|
| `.python` | Only source file | Hidden dotfile with no base name. Most tools, linters, test runners and many IDE views will not treat it as a Python module. Now moved to `legacy/stock_price_predictor.py` with `git mv` (history preserved, content unchanged). |
| `README.md` | Inaccurate | See §3.1 |
| `.gitignore` | Fine | Standard GitHub Python template; already ignores `.env`. Needs Node/Next.js entries in Phase 1. |
| `LICENSE` | GPL-3.0 | Has implications; see §7 |

### 2.3 What does *not* exist (despite the README)

| README claim | Reality |
|---|---|
| `python stock_price_predictor.py` | **Missing.** The code lives in `.python`. |
| `pip install -r requirements.txt` | **Missing.** There is no dependency file of any kind. |
| Dependency `matplotlib` | Listed but **never imported** (Plotly is used). |
| "Splits data into training and testing sets" | True, but with a random shuffle, which is invalid for time series (§5). |
| "Warnings if there are NaN values … options to replace or handle them" | There are no options. One NaN target is created by the code itself and silently replaced with the training-set mean. |

No tests, notebooks, CI workflows, Docker files, configuration, environment-variable handling, stored datasets, saved models or result files exist.

## 3. Existing functionality

### 3.1 What the script does

1. Prompts on stdin for ticker, start date and end date. There is no validation: an invalid ticker or empty date range fails deep inside pandas or scikit-learn.
2. Downloads daily OHLCV from Yahoo Finance via `yfinance.download` **at runtime**. Nothing is hardcoded or cached, and no data is stored locally.
3. Builds 10-day windows of **all** columns (Open, High, Low, Close, [Adj Close], Volume), flattened to 50–60 features.
4. Min-max scales features, then fits a `RandomForestRegressor(n_estimators=100)`.
5. Prints test MAE (in price units) and opens a Plotly chart of "actual vs predicted".

### 3.2 Verified status

| Feature | Status | Evidence |
|---|---|---|
| Data download | Works *if Yahoo is reachable*. Not reachable from the audit environment; the network policy blocks the host. | — |
| Compatibility with current yfinance (1.8.0: MultiIndex columns, `auto_adjust=True`) | **Works** | F1 |
| Compatibility with the 2024-era single-level column format | **Works** | F1 |
| Training and MAE output | Runs, but **the number is not meaningful** | F3 |
| Interactive chart | Renders, but **values are plotted at the wrong dates** | F4 |
| Hard-coded data or results | **None found** | Inspection |

## 4. Verification performed

The audit environment's network policy blocks Yahoo Finance (and SEC, Alpha Vantage, Tiingo and FRED), so real downloads could not be tested. `legacy/audit/reproduce_findings.py` replaces `yfinance.download` with a **seeded synthetic random walk**, shaped like both old and current yfinance output, and runs the legacy functions unmodified.

A random walk is a deliberate choice: the best forecast of the next price is approximately the last price, so an evaluation in which a model "beats" that naive forecast has a validity problem.

Actual output (Python 3.13.18, versions in `legacy/requirements.txt`):

```text
F1  main() end to end (network call and plot display patched out)
    columns multiindex=False: completed
    columns multiindex=True: completed
F2  target construction
    samples=740; NaN targets=1 (last sample); build_model silently replaces it with mean(y_train)
    window's last row = 14; target equals Close[last_row + [2]] -> forecast horizon is 2 trading days, not 1
F3  evaluation validity: RF MAE / naive MAE, mean of 20 seeds (<1 means RF beats naive)
    drift=0.0003: random split (legacy) = 1.03; chronological split = 1.92; chronological worse than naive in 19/20
    drift=0.0015: random split (legacy) = 1.01; chronological split = 4.95; chronological worse than naive in 19/20
F4  plot alignment
    148 shuffled test targets plotted against the last 148 dates; values equal to the close on their plotted date: 0
    prediction hovertemplate uses '%Y-%m-d' (missing '%' before d)
```

## 5. Defects in the prediction model

| # | Severity | Defect | Effect |
|---|---|---|---|
| D1 | **Critical** | `train_test_split(..., random_state=42)` shuffles samples. Adjacent 10-day windows share 9 of 10 rows, so test samples have near-identical twins in training. | The evaluation measures interpolation, not forecasting. On held-out *future* data the model is far worse than naive (F3). |
| D2 | **Critical** | Random forests cannot predict outside the range of training targets. Combined with predicting the **price level**, any trend leaves the model stuck at its historical maximum or minimum. | The error ratio vs naive rises from 1.92 to 4.95 as drift increases (F3). |
| D3 | High | `MinMaxScaler` is fit on the full dataset before splitting. | Leakage of future min/max into training. Minor for trees, but disqualifying as a pattern. |
| D4 | High | No baseline. | MAE in dollars has no reference point; a user cannot tell that the model adds nothing. |
| D5 | High | `prepare_data` assigns `Target = Close.shift(-1)` but then indexes `target.iloc[i + n_features]`. | The horizon is **t+2**, while the README implies next-day (F2). |
| D6 | Medium | `data = data.dropna()` runs after features and target are extracted, so it has no effect. The last sample's target is NaN. | `build_model` silently imputes it with `mean(y_train)`. If the NaN landed in the test split, `mean_absolute_error` would raise. In the 100 series lengths tested it always fell in train, so that crash is latent. |
| D7 | Medium | Shuffled `y_test` is plotted against `stock_data.index[-len(y_test):]`. | The chart is meaningless: 0 of 148 points sit at their true date (F4). |
| D8 | Low | Hover template `%Y-%m-d`. | Dates render wrongly in the predicted-price tooltip. |
| D9 | Low | Predictions are computed twice (in `evaluate_model` and `main`); the model is not persisted; there are no seeds or configs for the experiment. | Waste and poor reproducibility. |
| D10 | Low | stdin `input()` with no validation; no logging. | Not usable as a library or service. |

## 6. Technical debt and structural deficiencies

- No package structure, no entry point, no module boundaries. Data access, feature engineering, modelling and presentation are in one file.
- No dependency manifest, no version pins, no lockfile.
- No tests and no CI.
- No configuration layer; values like window size and test fraction are hard-coded.
- No persistence: every run re-downloads, and there is no record of what data a result came from.
- No data validation: no handling of missing days, zero/negative prices, splits or empty downloads.
- No provenance: results do not record source, retrieval time, or adjustment basis (adjusted vs unadjusted prices).

## 7. Data-source, licensing and security observations

- **Yahoo Finance via yfinance is unofficial.** The yfinance README states the project is not affiliated with Yahoo, is intended for research/educational use, and that Yahoo's API is meant for personal use. Yahoo publishes no rate limit and may throttle at its discretion. It is **not suitable as FinSight's system-of-record or for any public redistribution**. Details in [DATA_SOURCES.md](DATA_SOURCES.md).
- **License: GPL-3.0.** Code derived from this repository must stay GPL-3.0 when distributed. The repository owner, as sole author, may relicense. Code licensing is separate from **data** licensing: provider terms govern market data regardless of the code license. *Decision needed: keep GPL-3.0 or relicense (e.g. MIT/Apache-2.0) before Phase 1.*
- **Secrets:** none committed (`git log -p` reviewed: 3 commits, no keys, tokens or URLs with credentials). `.env` is already gitignored.
- **No attack surface yet** (local CLI only). The future API is a new surface, covered by [ARCHITECTURE.md §8](ARCHITECTURE.md#8-security-baseline).

## 8. Disposition of existing components

| Component | Disposition | Reason |
|---|---|---|
| `.python` script | **Preserve as reference** in `legacy/stock_price_predictor.py`, unmodified | Documented history; baseline for the Phase 6 "before/after". Not imported by FinSight. |
| Concept: 10-day OHLCV window → RF | **Replace** in Phase 6 | Invalid evaluation (D1–D5). Replace with return-based targets, walk-forward validation and naive baselines ([FINANCIAL_METHODOLOGY.md §6](FINANCIAL_METHODOLOGY.md#6-forecasting)). |
| yfinance download | **Replace** with a provider interface; keep yfinance only as an optional dev-only adapter | Licensing and reliability (§7) |
| Plotly chart | **Replace** with Recharts in the web UI | Stack decision; the legacy chart is also wrong (D7) |
| README | **Rewritten** | It described non-existent files |
| `.gitignore` | **Preserve and extend** | Correct for Python; Node entries to be added in Phase 1 |
| `LICENSE` | **Preserve** pending owner decision | §7 |

Nothing was deleted. The only change to existing files is the `git mv` of `.python` and the README rewrite.

## 9. Recommended migration strategy

1. **Phase 0 (this change).** Docs, legacy relocation, reproducible audit evidence, architecture, schema and API contracts.
2. **Phase 1.** Scaffold `backend/` (FastAPI + SQLAlchemy + Alembic) and `frontend/` (Next.js) **alongside** `legacy/`. No migration of legacy code; it is not reusable as written.
3. **Phases 2–5.** Build the SEC pipeline, company analytics, portfolio and risk modules in that order. This yields a working product before any forecasting.
4. **Phase 6.** Implement forecasting in `backend/app/analytics/forecasting/` with walk-forward validation. Add a one-page write-up comparing it to the legacy method using `legacy/audit/reproduce_findings.py`. Then archive or remove `legacy/` (owner's call). *Done: built in `backend/app/forecasting/`, compared in [FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method), and `legacy/` removed.*
