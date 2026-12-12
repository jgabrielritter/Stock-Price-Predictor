# Financial Methodology

Status: **Proposed (Phase 0)**, `METHODOLOGY_VERSION = 0.1`. This document is the specification that the `backend/app/analytics/` implementations and their tests are written against. A formula change means a change here, a version bump, and a test change in the same PR.

FinSight is an analytical and educational tool. Nothing it computes is investment advice, and historical metrics do not predict future results.

## 1. General rules

| Rule | Detail |
|---|---|
| Result shape | Every metric returns `{value, status, reason, inputs[]}`. `status` ∈ `ok`, `unavailable` (an input is missing), `not_meaningful` (inputs exist but the ratio is uninterpretable, e.g. negative denominator), `not_applicable` (industry structure, e.g. a current ratio for a bank). |
| Missing values | Never treated as zero. If a required input is missing, the metric is `unavailable` and names the missing input. |
| Zero denominators | `not_meaningful`, `reason="zero_denominator"`. |
| Ratios | Returned as decimal fractions (0.253 = 25.3%). |
| Currency | Inputs must share one currency and unit; otherwise `unavailable`, `reason="currency_mismatch"`. No FX conversion in v0.1. |
| Periods | Flow/flow ratios use the same period. Flow/stock ratios use the **average** of opening and closing balances (§3.3). |
| Rounding | None in calculations. Display rounding happens only in the UI and reports. |
| Signs | Expenses and capex are stored as positive magnitudes; the formulas below state signs explicitly. |

## 2. From SEC facts to statements

Implemented in Phase 2 by `backend/app/transforms/periods.py` and `backend/app/transforms/sec_normalization.py` (normalization version `sec-norm-1.0.0`), with metric definitions and concept mappings in `backend/app/reference/sec_mappings.py` (mapping version `2026.12.1`). Operational details are in [SEC_INGESTION.md](SEC_INGESTION.md).

### 2.1 Fact selection
For each company, metric, period (exact start and end dates) and unit:

1. Gather raw facts whose `(taxonomy, concept)` has an **active** mapping to the metric, and whose shape matches it. The unit kind must match (currency, currency per share, shares). Instants must be balance-sheet metrics and durations must be flow metrics. Facts with the wrong shape are not normalized, and are reported.
2. Keep the **highest-priority concept** present for that exact period and unit. Alternative concepts are never summed.
3. **Selection policy `latest_filed`.** If several filings report the period, the displayed value comes from the most recently filed one; ties go to an amendment, then the highest accession number. The earliest filed value and its accession are kept as *first reported*.
4. `is_restated = true` when a later filing reported a different value (`restatement_type`: `amended_filing` for a `/A` form, otherwise `later_filing`). The observation is a `warning`: the value is displayed, and the original value is shown on drill-down.
5. If **one** filing reports two different values for the same concept, period and unit, the observation is `invalid` and its value is null until reviewed. FinSight does not choose between them.
6. *(Not built.)* Point-in-time mode for forecasting (§6) will select the latest filing with `acceptance_datetime ≤ as_of`. `acceptance_datetime` is already stored.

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
* *(Not built.)* **TTM** (sum of the latest four contiguous discrete quarters) arrives with the statement views in Phase 3.

### 2.3 Metric derivations
| Metric | Rule |
|---|---|
| Gross profit | Reported `GrossProfit` when present. Otherwise revenue − cost of revenue (`gross_profit_from_revenue_minus_cost`), only when both exist for the same period and unit. A reported value that differs from revenue − cost by more than 0.5% of revenue is flagged (`gross_profit_inconsistent`) and not changed. |
| Free cash flow | Always derived: operating cash flow − capital expenditures (`free_cash_flow_from_ocf_minus_capex`). Capex is the reported outflow `PaymentsToAcquirePropertyPlantAndEquipment`. |
| Total liabilities | Reported `Liabilities` only. *(Not built.)* Deriving it as liabilities-and-equity − equity is deferred. Until then it is `unavailable` when not reported. |
| Total debt | Not a Phase 2 metric. Short-term debt (`DebtCurrent`) and long-term debt (`LongTermDebtNoncurrent`) are normalized separately. `LongTermDebt` is **excluded** because it includes the current portion and would double-count. |
| EPS | Reported basic and diluted EPS only (`BasicAndDiluted` maps to both). **Never computed** by FinSight. |

Values are never converted between currencies. A metric reported in several currencies keeps one observation per currency, and a `mixed_currency` warning is recorded. Subset checks flag current assets above total assets and current liabilities above total liabilities (`subset_exceeds_total`). The values are not altered.

### 2.4 Mapping registry
Every metric definition states its statement, period type, unit kind, whether it is additive, and its accounting meaning. Every concept mapping states its priority, the concept's accounting meaning, and when it applies (for example, `SalesRevenueNet` for pre-ASC 606 periods). Concepts reviewed and deliberately not used are recorded as `excluded`, with the reason; they appear in each company's data-quality report. Any other concept is `unmapped`: it is stored raw, counted in the data-quality report, and never silently discarded. Changing a mapping requires bumping `MAPPING_VERSION`, and changing normalization logic requires bumping `NORMALIZATION_VERSION`. The latter makes the next run re-normalize every company.

## 3. Company metrics

Notation: *avg(X)* = (X at the end of the prior period + X at the end of the current period) / 2. For quarterly views, return metrics use **TTM** numerators and the average of the balance at the start and end of the TTM window.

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
* `not_meaningful` when Xₜ₋₁ ≤ 0. A move from a loss to a profit has no meaningful percentage; the UI shows the absolute change instead.
* A multi-year CAGR = (X_end / X_start)^(1/years) − 1 requires both endpoints > 0.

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
* Companies are compared by **fiscal period**, and the UI shows each company's period end dates. When fiscal year ends differ by more than 31 days, a "periods not aligned" notice is displayed.
* Calendar alignment (optional view) maps each fiscal period to the calendar quarter containing its end date.
* Currencies must match (USD in v0.1).

## 4. Portfolio accounting

* **Ledger is the source of truth.** Positions, cost basis and P&L are recomputed from `portfolio_transaction`.
* **Cost basis:** FIFO by default; average cost is selectable per portfolio. Buy fees are added to basis; sell fees reduce proceeds.
* **Realized P&L** = proceeds net of fees − cost basis of lots relieved.
* **Unrealized P&L** = quantity × latest close − remaining cost basis. Valued at the **latest available close**, and that date is displayed. If no price is available, the position shows "unpriced" and is excluded from market value totals, with a warning.
* **Splits** adjust quantity and per-unit basis; total basis is unchanged.
* **Dividends** are cash income, recorded on the pay-date transaction. Reinvestment is a separate buy.
* **Time-weighted return (TWR):** daily valuation; sub-period returns are chain-linked across external cash flows (deposits/withdrawals). Flows are assumed at the start of the day. This is used for benchmark comparison.
* **Money-weighted return:** XIRR on external cash flows plus ending value. It reflects the investor's own timing.
* **Benchmark return:** TWR of the benchmark ETF's adjusted close over the same dates.
* All accounting uses `Decimal`. Tax lots, wash sales and taxes are out of scope (stated in the UI).

## 5. Risk analytics

Defaults (all user-visible and configurable): **daily** returns from adjusted closes, a **252-trading-day** window (1Y), benchmark **SPY**, risk-free rate **FRED DTB3**.

| Metric | Definition |
|---|---|
| Simple return | rₜ = Pₜ / Pₜ₋₁ − 1 (adjusted close) |
| Annualized volatility | sample standard deviation of daily log returns × √252 |
| Maximum drawdown | min over t of (Pₜ / max₍ₛ≤ₜ₎ Pₛ − 1), with peak and trough dates reported |
| Beta | Cov(rᵢ − r_f, r_m − r_f) / Var(r_m − r_f), OLS on daily excess returns, on dates where both series exist |
| Correlation | Pearson correlation of daily simple returns over the window; the number of overlapping observations is reported |
| Sharpe ratio | (mean daily excess return × 252) / (std of daily excess return × √252). Daily r_f = (1 + DTB3/100)^(1/252) − 1. |
| Concentration | Weights wᵢ by market value; Herfindahl–Hirschman index Σwᵢ² and effective N = 1/HHI; top-1 and top-5 weight |
| Sector concentration | Same, aggregated by SIC division (2-digit SIC grouped per the SEC division table) |
| Downside | Worst 1-day and worst 21-day return in the window; historical 5% quantile of daily returns |

Minimum data: 60 overlapping observations; otherwise `unavailable`. Every risk response includes window start/end, frequency, benchmark and r_f series, plus the statement "Historical measures; not a forecast."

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

## 7. Reports and exports

Each export embeds: generation timestamp (UTC), data as-of timestamps per source, selected periods, `METHODOLOGY_VERSION`, data sources with attribution, and the limitations relevant to the content. Exports are produced from the same service-layer results as the screen, and an integration test asserts equality of the exported and API values for the same request.
