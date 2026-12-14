# Financial Methodology

Status: **§2 and §3 implemented (Phases 2–3), §4 implemented (Phase 4)**; §5–§7 proposed. `METHODOLOGY_VERSION = 0.2`. This document is the specification that the `backend/app/analytics/` implementations and their tests are written against. A formula change means a change here, a version bump, and a test change in the same PR.

FinSight is an analytical and educational tool. Nothing it computes is investment advice, and historical metrics do not predict future results.

## 1. General rules

| Rule | Detail |
|---|---|
| Result shape | Every metric returns `{value, status, reason, inputs[]}`. `status` ∈ `ok`, `unavailable` (an input is missing), `not_meaningful` (inputs exist but the ratio is uninterpretable, e.g. negative denominator), `not_applicable` (industry structure, e.g. a current ratio for a bank). |
| Missing values | Never treated as zero. If a required input is missing, the metric is `unavailable` and names the missing input. |
| Zero denominators | `not_meaningful`, `reason="zero_denominator"`. |
| Ratios | Returned as decimal fractions (0.253 = 25.3%). |
| Currency | A company's **reporting currency** is the currency of most of its normalized observations. Metrics use only values in that currency; an input reported only in another currency makes the metric `unavailable`, `reason="currency_mismatch"`. No FX conversion. |
| Periods | Flow/flow ratios use the same period. Flow/stock ratios use the **average** of opening and closing balances (§3, notation). |
| Applicability | `not_applicable` is decided per company: an input the company **never** reports in any period (e.g. cost of revenue for a bank). A gap in one period is `unavailable`, never `not_applicable`. |
| Rounding | None in calculations. Display rounding happens only in the UI and reports. |
| Signs | Expenses and capex are stored as positive magnitudes; the formulas below state signs explicitly. |

## 2. From SEC facts to statements

Implemented in Phase 2 by `backend/app/transforms/periods.py` and `backend/app/transforms/sec_normalization.py` (normalization version `sec-norm-1.1.0`), with metric definitions and concept mappings in `backend/app/reference/sec_mappings.py` (mapping version `2026.12.2`). Operational details are in [SEC_INGESTION.md](SEC_INGESTION.md).

### 2.1 Fact selection
For each company, metric, period (exact start and end dates) and unit:

1. Gather raw facts whose `(taxonomy, concept)` has an **active** mapping to the metric, and whose shape matches it. The unit kind must match (currency, currency per share, shares). Instants must be balance-sheet metrics and durations must be flow metrics. Facts with the wrong shape are not normalized, and are reported.
2. Keep the **highest-priority concept** present for that exact period and unit. Alternative concepts are never summed.
3. **Selection policy `latest_filed`.** If several filings report the period, the displayed value comes from the most recently filed one; ties go to an amendment, then the highest accession number. The earliest filed value and its accession are kept as *first reported*.
4. `is_restated = true` when a later filing reported a different value (`restatement_type`: `amended_filing` for a `/A` form, otherwise `later_filing`). The observation is a `warning`: the value is displayed, and the original value is shown on drill-down.
5. If **one** filing reports two different values for the same concept, period and unit, the observation is `invalid` and its value is null until reviewed. FinSight does not choose between them.
6. **Point in time (forecasting, Phase 6).** Forecasts normalize only the raw facts with `filed_date ≤ as_of`, using this same policy, and replay it at each distinct filing date so that a backtest origin sees each quarter as first filed ([FORECASTING.md §2](FORECASTING.md#2-point-in-time)). The cutoff is the filing date, not `acceptance_datetime`: facts carry their own `filed` date, and a day's resolution is enough for quarterly data.

### 2.2 Fiscal periods
* A fact's period comes from its own `start`/`end` dates, **never** from `fy`/`fp`, which describe the filing (a FY2024 10-K also reports FY2023 and FY2022).
* Duration classes (days between start and end): quarter 80–100, half year 170–200, nine months 260–290, annual 350–380. Other durations are kept raw but not normalized (`unsupported_duration`).
* The **fiscal year is labelled by the year of the nominal fiscal-year-end date** (`company.fiscal_year_end`, MMDD) that the period end falls on. A 52/53-week year may end up to **10 days** after the nominal date; quarter ends may sit up to **16 days** from the nominal quarter boundary. Example: a December filer whose 53-week year ends on 2021-01-02 reports **FY2020**. This differs from a plain "calendar year in which it ends" rule only for such January ends, which would otherwise be mislabelled.
* Quarters are numbered in 3-month steps from the previous fiscal year end. Half-year, nine-month and annual durations must start at the fiscal year start (within 10 days) to count as year-to-date or annual.
* When submissions give no fiscal year end, it is inferred from the month-day of 10-K annual periods, and the inference is recorded. If neither is available, no fact can be placed in a period: a `failed` validation result is recorded and nothing is normalized.
* **Derived discrete quarters.** These apply to additive flow metrics only. Per-share metrics are never differenced.

  | Quarter | Derivation | Name |
  |---|---|---|
  | Q2 | half-year YTD − Q1 | `quarter_from_ytd_difference` |
  | Q3 | nine-month YTD − half-year YTD | `quarter_from_ytd_difference` |
  | Q4 | annual − nine-month YTD | `q4_from_annual_minus_ytd` |

  A derivation requires both inputs to use the same concept and start date, and the difference to span a valid quarter. Otherwise nothing is derived and a validation result explains why. A reported discrete quarter always wins over a derived one. Inputs use their latest-filed values. If either input was restated, the derived quarter is flagged `derived_from_restated_input`. Lineage records both inputs (`minuend`, `subtrahend`), and `derivation_details` records the formula.
* Balance-sheet items are instants and need no derivation.
* **Trailing twelve months (TTM)** (Phase 3, `backend/app/analytics/financial_data.py`). For an additive flow metric, TTM at fiscal quarter *q* is the sum of the four discrete quarters ending at *q* (reported or derived as above). All four must exist in the reporting currency and be valid; otherwise the TTM value is unavailable. The value links all four facts (`derivation = ttm_sum_of_four_quarters`), so its lineage lists each quarter's SEC source. Per-share values (EPS) are not additive and have no TTM value (`not_additive`). Balance-sheet items in the TTM view are the balance at the quarter end.
* **Q4 balances** are the fiscal-year-end instant.

### 2.3 Metric derivations
| Metric | Rule |
|---|---|
| Gross profit | Reported `GrossProfit` when present. Otherwise revenue − cost of revenue (`gross_profit_from_revenue_minus_cost`), only when both exist for the same period and unit. A reported value that differs from revenue − cost by more than 0.5% of revenue is flagged (`gross_profit_inconsistent`) and not changed. |
| Free cash flow | Always derived: operating cash flow − capital expenditures (`free_cash_flow_from_ocf_minus_capex`). Capex is the reported outflow `PaymentsToAcquirePropertyPlantAndEquipment`. |
| Total liabilities | Reported `Liabilities` only. *(Not built.)* Deriving it as liabilities-and-equity − equity is deferred. Until then it is `unavailable` when not reported. |
| Total debt | Short-term debt (`DebtCurrent`) + long-term debt (`LongTermDebtNoncurrent`), normalized separately. `LongTermDebt` is **excluded** because it includes the current portion and would double-count. Total debt is computed only inside debt-to-equity (§3.3): each part is optional, but at least one must be reported for the period; a part that is not reported is listed in `inputs[]` as `not_reported`, so the assumption is visible. Neither reported → `unavailable`, `reason="missing_input:total_debt"`. |
| EPS | Reported basic and diluted EPS only (`BasicAndDiluted` maps to both). **Never computed** by FinSight. |

Values are never converted between currencies. A metric reported in several currencies keeps one observation per currency, and a `mixed_currency` warning is recorded. Subset checks flag current assets above total assets and current liabilities above total liabilities (`subset_exceeds_total`). The values are not altered.

### 2.4 Mapping registry
Every metric definition states its statement, period type, unit kind, whether it is additive, and its accounting meaning. Every concept mapping states its priority, the concept's accounting meaning, and when it applies (for example, `SalesRevenueNet` for pre-ASC 606 periods). Concepts reviewed and deliberately not used are recorded as `excluded`, with the reason; they appear in each company's data-quality report. Any other concept is `unmapped`: it is stored raw, counted in the data-quality report, and never silently discarded. Changing a mapping requires bumping `MAPPING_VERSION`, and changing normalization logic requires bumping `NORMALIZATION_VERSION`. The latter makes the next run re-normalize every company.

## 3. Company metrics

Notation: *avg(X)* = (X at the opening balance + X at the period end) / 2, where the **opening balance is the balance one year earlier** (the prior fiscal year end in the annual view; the same fiscal quarter end one year earlier in the quarterly and TTM views). Both balances are required.

Each metric is calculated for three views:

| View | Flow inputs of margins and cash-flow ratios | Flow inputs of return and turnover ratios (ROA, ROE, asset and inventory turnover) | Growth compares with |
|---|---|---|---|
| Annual | The fiscal year | The fiscal year | The prior fiscal year |
| Quarterly | The discrete quarter | The TTM ending at the quarter | The same quarter one year earlier (not sequential, to avoid seasonality) |
| TTM | The TTM ending at the quarter | The TTM ending at the quarter | The TTM ending one year earlier |

Equity is **equity attributable to the parent** (`StockholdersEquity`). Each result lists its inputs (`inputs[]`: line item, role, period, value and the normalized fact ids behind it) so every number can be traced to its SEC filings. Values are exact decimals (28 significant digits); the API returns them as `value` (a JSON number) and `value_exact` (a string). The hand-computed test tables are in `backend/tests/unit/test_company_metrics.py` and, end to end through the API, `backend/tests/api/test_analytics.py`.

### 3.1 Profitability
| Metric | Formula | Not meaningful when |
|---|---|---|
| Gross margin | Gross profit / Revenue | Revenue ≤ 0 |
| Operating margin | Operating income / Revenue | Revenue ≤ 0 |
| Net margin | Net income attributable to parent / Revenue | Revenue ≤ 0 |
| Return on assets (ROA) | Net income attributable to parent / avg(Total assets) | avg assets ≤ 0 |
| Return on equity (ROE) | Net income attributable to parent / avg(Equity attributable to parent) | avg equity ≤ 0 (negative equity makes ROE uninterpretable) |

Gross margin is `not_applicable` for companies that do not report cost of revenue (many banks, insurers and REITs).

### 3.2 Liquidity
| Metric | Formula | Notes |
|---|---|---|
| Current ratio | Current assets / Current liabilities | `not_applicable` for unclassified balance sheets (banks, insurers, many REITs and utilities) |
| Quick ratio | (Cash and equivalents + Short-term investments + Accounts receivable, net) / Current liabilities | Short-term investments is the one optional input: if not reported, it is left out of the numerator and listed in `inputs[]` as `not_reported`, so the user can see the assumption. Missing cash or receivables means `unavailable`. |

### 3.3 Leverage
| Metric | Formula | Not meaningful when |
|---|---|---|
| Debt-to-equity | Total debt (§2.3) / Total equity | Equity ≤ 0 |
| Debt ratio | Total liabilities / Total assets | Assets ≤ 0 |

"Debt ratio" here is **liabilities**/assets (a common textbook definition). Debt-to-equity uses **interest-bearing debt**. Both definitions are shown in the metric info popover because sources differ.

### 3.4 Efficiency
| Metric | Formula | Notes |
|---|---|---|
| Asset turnover | Revenue / avg(Total assets) | |
| Inventory turnover | Cost of revenue / avg(Inventory) | `not_applicable` if inventory is not reported in either period (service companies); `not_meaningful` if avg inventory ≤ 0 |

### 3.5 Growth
| Metric | Formula |
|---|---|
| Revenue / net income / operating income growth | (Xₜ − Xₜ₋₁) / Xₜ₋₁ |

* Annual view: year over year. Quarterly view: **same quarter of the prior year** (not sequential, to avoid seasonality). Sequential growth is a separate, explicitly labelled metric.
* `not_meaningful` when Xₜ₋₁ ≤ 0 (`non_positive_prior_period`). A move from a loss to a profit has no meaningful percentage. *(Not built.)* Showing the absolute change instead.
* *(Not built.)* Sequential growth, and a multi-year CAGR = (X_end / X_start)^(1/years) − 1, which requires both endpoints > 0.

### 3.6 Cash flow
| Metric | Formula |
|---|---|
| Free cash flow | Operating cash flow − Capital expenditures (`PaymentsToAcquirePropertyPlantAndEquipment`; stored as a positive magnitude) |
| Operating cash flow margin | Operating cash flow / Revenue (`not_meaningful` if revenue ≤ 0) |
| FCF margin | Free cash flow / Revenue |

FCF definitions vary (some deduct capitalized software or acquisitions). FinSight uses the narrow PP&E definition above and says so.

### 3.7 Market-based metrics (require a licensed price)
* Market capitalization ≈ `dei:EntityCommonStockSharesOutstanding` (cover page, with its as-of date) × close price on that date or the latest one. Flagged as approximate for companies with multiple share classes.
* P/E (TTM) = price / TTM diluted EPS; `not_meaningful` when EPS ≤ 0.

### 3.8 Comparisons
Implemented in Phase 3 (`GET /api/v1/comparisons`, 2–6 companies).

* Companies are compared by **fiscal period** (the same fiscal year, or fiscal quarter in the quarterly and TTM views). Each company's period label and end date are shown. With no period requested, the latest period **all** companies have is used; if they have none in common, the most recent period of any of them is used and `no_common_period` is raised.
* Alignment warnings (each shown with an icon and a label, never colour alone):

  | Code | When |
  |---|---|
  | `fiscal_year_ends_differ` | Two companies' fiscal-year-end dates (MMDD) are more than 31 days apart, measured around the calendar (Feb 29 counts as Feb 28) |
  | `period_ends_differ` | The compared period's end dates are more than 31 days apart |
  | `currencies_differ` | Reporting currencies differ; values are never converted |
  | `period_missing` | Some companies have no data for the compared period; their metrics are `unavailable` |
  | `no_common_period` | The companies share no period (see above) |

* *(Not built.)* Calendar alignment (an optional view mapping each fiscal period to the calendar quarter containing its end date).

## 4. Portfolio accounting

Implemented in `backend/app/portfolio/accounting.py` (pure `Decimal` functions, no floats) and tested against hand-computed ledgers in `backend/tests/unit/test_portfolio_accounting.py`. Tax lots, wash sales and taxes are out of scope; the UI says so.

**Ledger.** The ledger is the only source of truth: positions, cost basis, cash and P&L are recomputed from `portfolio_transactions` on every request, replayed in (trade date, id) order. Voided transactions stay in the table and the UI, struck through, but are left out of the replay. A transaction is refused, and nothing is stored, if replaying the ledger with it fails: selling more than is held, a split of a position that isn't held, or a date in the future.

| Type | Fields | Cash effect |
|---|---|---|
| deposit, withdrawal | amount | + / − amount. These are the **only external flows**. |
| buy | symbol, quantity, price, fees | − (quantity × price + fees) |
| sell | symbol, quantity, price, fees | + (quantity × price − fees) |
| dividend | symbol, amount | + amount (cash income on the transaction date; reinvesting is a separate buy) |
| fee | amount | − amount |
| split | symbol, split ratio (new shares per old) | none |

Amounts are stored unsigned. The type gives the direction, and the API shows the signed `cash_effect`.

**Cost basis.** FIFO by default; average cost is selectable per portfolio and can be changed later, since everything is recomputed. Buy fees are added to the basis; sell fees reduce the proceeds. Realized P&L = net proceeds − basis of the lots relieved. A split multiplies the quantity by the ratio and keeps the total basis, so the per-share basis is divided by the ratio.

**Valuation.** A holding is valued at the latest stored close **on or before** the valuation date, from one price source per security (see [MARKET_DATA.md §1](MARKET_DATA.md#1-sources)). The price date and source are shown. A price more than 7 days older than the valuation date is flagged **stale**. A holding with no price at all is **unpriced**: excluded from market value with a warning, never valued at cost or zero. Unrealized P&L = quantity × close − remaining basis.

**Negative cash** (purchases recorded without the deposit that paid for them) is a warning on holdings. It makes performance unavailable: returns on capital that was never paid in would be meaningless.

**Time-weighted return (TWR).** Daily valuation on every transaction date and every price date of a held security, from the first transaction to the end date. By default the end date is the latest day every held security has a price, never before the last transaction or after today. Prices are carried forward between their dates. External flows happen at the start of the day:

r_t = V_t / (V_{t−1} + F_t) − 1, TWR = ∏(1 + r_t) − 1

V_t is the end-of-day value (cash + priced holdings) and F_t is the day's net deposits minus withdrawals. TWR is annualized only for periods of at least 365 days: (1 + TWR)^(365 / days) − 1. Performance is **unavailable**, with the reason shown, when a held security has no price on some day of the period (`missing_price`), cash goes negative (`negative_cash`), there is value without capital paid in (`no_capital`), or withdrawals exceed the value (`negative_capital`). The number of valuation days that used a stale price is reported with the result.

**Money-weighted return (XIRR).** The annual rate r that solves Σ CF_i / (1 + r)^(d_i / 365) = 0 over deposits (negative), withdrawals (positive) and the ending value (positive). Solved by bisection on [−99%, +100,000%]; no result is shown if there's no sign change in that range. It is shown only for periods of at least **30 days**: an annual rate extrapolated from a few days is noise.

**Benchmark.** The benchmark's total return over the same dates, from the same one-source-per-security rule. It uses `adj_close` when every point in the range has one; otherwise it uses `close`, labelled as a price return without dividends. The base is the last price strictly before the start date, or the start-date price when there's none earlier. An ETF's adjusted close is a total-return proxy for its index, and fund fees make it trail the index slightly. Index levels themselves are not used: they need a separate licence.

## 5. Risk analytics

Implemented in `backend/app/risk/calculators.py` (pure functions over dated series) and `backend/app/services/risk.py`, and tested against hand-computed values in `backend/tests/unit/test_risk_calculators.py` and closed-form synthetic series in `backend/tests/api/test_risk.py`. Every risk response carries the window (requested and actual observations, start and end), the frequency (daily), the benchmark and risk-free series it used with their sources, and the statement **"Historical measures; not a forecast."**

Defaults, all visible and changeable in the UI and the API: **daily** returns from adjusted closes, a window of the last **252 daily returns** (60, 126, 252 and 504 are offered; the API takes 60 to 2,520), benchmark **SPY** for a security and the portfolio's own benchmark for a portfolio, risk-free rate **DTB3**.

| Metric | Definition |
|---|---|
| Simple return | rₜ = Pₜ / Pₜ₋₁ − 1 (adjusted close; the close where the source has no adjusted close, with a warning) |
| Annualized volatility | sample standard deviation (n − 1) of daily log returns ln(Pₜ / Pₜ₋₁) × √252 |
| Maximum drawdown | min over t of (Pₜ / max₍ₛ≤ₜ₎ Pₛ − 1) over the window's levels, with the peak date, the trough date and the first later date back at the peak (or "not recovered") |
| Beta | Cov(rᵢ − r_f, r_m − r_f) / Var(r_m − r_f) on daily excess returns, on the dates both series have a price |
| Correlation | Pearson correlation of daily simple returns, per pair, on the dates both series have a price; the number of shared observations is reported. Clamped to [−1, 1] against rounding. |
| Sharpe ratio | (mean daily excess return × 252) / (sample std of daily excess return × √252) |
| Concentration | Weights wᵢ = market value of each priced holding / total market value of priced holdings (cash excluded); Herfindahl–Hirschman index Σwᵢ², effective N = 1/HHI, largest weight and its symbol, combined weight of the five largest |
| Sector concentration | The same over SIC divisions (A–K, from the first two digits of the company's SIC code per the SEC division table) |
| Downside | Worst daily simple return and its date; worst return over 21 consecutive observations and its end date; historical 5% quantile of daily simple returns with linear interpolation (Hyndman–Fan type 7) |

**Risk-free rate.** The daily rate for a return dated t is (1 + DTB3/100)^(1/252) − 1, using the latest stored DTB3 observation on or before t and no more than 7 calendar days older (so weekends and holidays are covered, a missing month is not). DTB3 is quoted on a discount basis; FinSight uses the published value as is and says so in the response's `conversion` text. If any return date in the window has no usable rate, Sharpe and beta are **unavailable** with reason `no_risk_free_rate` and the uncovered date; FinSight never assumes a rate, and never substitutes zero. When more than one source holds DTB3, risk reads one: the source with the most recent observation (ties go to the earlier-registered source). Rates imported from a CSV file are labelled user-provided in every response that uses them.

**Pairs and windows.** Pairwise measures (beta, correlation) first keep the dates both series share, then take the last N + 1 levels, so a gap in either series never pairs returns from different days. In a correlation matrix each pair is aligned on its own; a short series limits only its own pairs. Without an explicit end date, each series (and each pair) ends on its latest stored price.

**Portfolios.** A portfolio's daily return series is its chain-linked time-weighted return (§4), so deposits and withdrawals do not count as performance; its levels are 1 + cumulative TWR. Any reason §4 gives for TWR being unavailable (no transactions, a missing price, negative cash and so on) makes the return measures unavailable with the same reason. Concentration uses holdings at the window end. A holding's sector comes from the security's CIK, or else from a ticker identifier that maps to exactly one company; sector concentration is reported only when every priced holding is classified, and otherwise is unavailable (`unclassified_holdings`) with the unclassified weight shown.

**Currencies.** Sharpe ratio and beta need a USD security and a USD benchmark (DTB3 is a U.S. dollar rate); otherwise they are unavailable with reason `currency_mismatch`. A correlation matrix across currencies is computed with a warning that it mixes currency and price moves.

**Minimum data.** Every return measure needs at least 60 return observations in the window (pairwise: 60 shared observations). Otherwise the measure is `unavailable` with reason `insufficient_data` and the count it had. A series whose returns do not vary gives `zero_variance` instead of dividing by zero.

## 6. Forecasting

Lessons from the legacy audit ([PROJECT_AUDIT.md §5](PROJECT_AUDIT.md#5-defects-in-the-prediction-model)) become requirements:

1. **Temporal validation only.** Walk-forward (expanding window) evaluation. No random splits. Use a gap ≥ horizon between the last training target and the first test input when windows overlap.
2. **Fit every transform on training folds only** (scalers, imputers, feature selection).
3. **Point-in-time fundamentals.** A forecast made "as of" date D uses only filings accepted on or before D, not today's restated history.
4. **Baselines are mandatory and shown beside every model:**
   * Prices/returns: random walk (last value), and zero return.
   * Quarterly fundamentals: seasonal naive (same quarter last year), and seasonal naive with drift.
   A model that does not beat its baseline out of sample is labelled as such, not hidden.
5. **Targets:** for prices, forecast **log returns** over an explicit horizon, not price levels. Tree ensembles cannot extrapolate levels (audit D2). For revenue, forecast the level, with intervals.
6. **Metrics:** MAE, RMSE, bias (mean of forecast − actual), and MASE (scaled by the in-sample seasonal-naive error). MAPE is reported **only** when every actual in the evaluation set is at least 5% of the series' mean absolute value away from zero; otherwise `not_meaningful`.
7. **Scenarios:** bull, base and bear are **explicit, user-visible assumptions** (e.g. revenue growth ±x pp, margin ±y pp) applied to the base model. They are not statistical intervals, and are labelled as assumptions.
8. **Sensitivity:** one-way tables over the scenario drivers.
9. **Labelling:** every forecast is displayed as an estimate, with model, training window, as-of date, baseline comparison and limitations.

**Implementation (Phase 6).** Pure Python in `backend/app/forecasting/` (no numerical dependencies), stored and served by `backend/app/services/forecasting.py`, and tested against hand-computed values in `backend/tests/unit/test_forecasting_core.py` and against the SYNTHETIC fixture company in `backend/tests/api/test_forecasting.py`. The full description, with the comparison against the legacy method, is in [FORECASTING.md](FORECASTING.md). How each requirement is met:

| # | How |
|---|---|
| 1 | Every forecaster is evaluated at the same walk-forward origins with an expanding window. Quarterly origins use every quarter with enough history; return origins are non-overlapping H-day windows. The return model trains only on windows whose target ended by the origin (a gap of H days). |
| 2 | The only transform is the ridge feature standardization, computed from each training set alone, inside every backtest fit. |
| 3 | Only facts filed on or before the as-of date are normalized. Each backtest origin uses the series as it stood on the filing date that first reported that quarter, so a restatement filed later is used only as an actual. |
| 4 | Fundamentals: `seasonal_naive` and `seasonal_naive_drift`. Returns: `zero_return` (the random walk: for log returns, "last value" and "zero return" are the same forecast) and `historical_mean`. The verdict is `beats_baselines` only when the model's out-of-sample MAE is below every baseline's over at least 8 forecasts; otherwise `does_not_beat_baseline` names the baselines it did not beat, or `not_enough_evaluation`. No significance test is applied, so a narrow win on few forecasts can be luck. |
| 5 | Returns: the H-day log return for H = 5, 21 or 63 trading days. Revenue and net income: the quarterly level for 1 to 8 quarters, with an empirical 80% interval (the 10th to 90th percentile of the model's backtest errors at each step, given at least 8 errors). |
| 6 | MAE, RMSE, bias and MASE for every series. MASE scales by the in-sample seasonal naive one-step error at each origin (zero-return error for returns). MAPE follows the 5% rule; for returns it is always not meaningful. |
| 7 | One driver, the growth adjustment g in percentage points per year: scenario(h) = base(h) + \|base(h)\| × ((1 + g/100)^(h/4) − 1). Defaults are +5 (bull) and −5 (bear), each from −50 to +50. Scenarios apply to fundamentals only: an assumed return would be a prediction, not a sensitivity. A separate margin driver is not implemented. |
| 8 | A one-way table of the model path at −10, −5, 0, +5 and +10 points: the last step and the total over the horizon. |
| 9 | Every run response and page carries "Estimate, not a reported figure, a guarantee or investment advice.", the model and version, the training window, the as-of date, the verdict with the evaluation table, and a list of limitations. |

## 7. Reports and exports

Each export embeds: generation timestamp (UTC), data as-of timestamps per source, selected periods, `METHODOLOGY_VERSION`, data sources with attribution, and the limitations relevant to the content. Exports are produced from the same service-layer results as the screen, and an integration test asserts equality of the exported and API values for the same request.
