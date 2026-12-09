# Data Dictionary

Status: the **provenance tables** (`data_sources`, `ingestion_runs`, `validation_results`) are **implemented** (Phase 1). Every other table on this page is **proposed** and is introduced by the phase that first needs it (shown in each heading). Types are PostgreSQL.

Naming: implemented tables use **plural** names. Proposed tables below keep their Phase 0 singular names for readability, and will be created with plural names (`companies`, `securities`, `filings` …) when implemented. All tables have `created_at timestamptz not null default now()`; mutable tables also have `updated_at`. Proposed-table summaries omit these columns for brevity.

## Design principles

1. **Raw and normalized are separate.** `financial_fact` stores what the SEC said, unaltered. `financial_value` stores standardized line items with a pointer back to the raw fact(s) and the derivation method.
2. **CIK, not ticker, identifies a company.** Tickers change and get reused; they live on `security` with validity dates.
3. **Derived things are computed, not stored**, until there is a measured reason to cache them. These are ratios, portfolio positions and statements (a statement is a *view* over line items, not a table).
4. **Every ingested row knows its provenance:** `data_source_id`, `ingestion_run_id` and `retrieved_at`.
5. **No zero-filling.** An absent value is an absent row, or `NULL` with a status. It is never `0`.

## Entity overview

```text
data_sources 1─* ingestion_runs 1─* validation_results        (implemented)
company 1─* security 1─* market_price
company 1─* filing 1─* financial_fact *─* financial_value (via financial_value_source)
line_item_definition 1─* concept_mapping
line_item_definition 1─* financial_value
reference_rate_observation (risk-free rate)
portfolio 1─* portfolio_transaction *─1 security
forecast_run 1─* forecast_point ; forecast_run 1─* forecast_evaluation
generated_report
```

Tables from the brief that are deliberately **not** created:

| Brief entity | Decision |
|---|---|
| `financial_statements` | A statement is a grouping of line items (`line_item_definition.statement`). A table would duplicate `financial_value`. |
| `financial_metrics` | Computed on read from `financial_value` by versioned pure functions. Add a cache table later only if needed. |
| `portfolio_positions` | Derived from the transaction ledger. Storing balances invites drift. A snapshot cache may come in Phase 4 if performance requires it. |
| `benchmarks` | A benchmark is a `security` (e.g. an ETF) with `is_benchmark = true`. |
| `securities` / `companies` | Kept, as `securities` / `companies` (plural, matching the implemented tables). |

---

## Provenance and pipeline

Implemented in Phase 1 by migration `0001` (`backend/alembic/versions/20261209_0001_provenance_foundation.py`). Models: `backend/app/models/`. Constraint names follow the convention in `backend/app/db/base.py` (`pk_`, `fk_`, `uq_`, `ck_<table>_<name>`, `ix_`).

### `data_sources` — implemented (Phase 1)
| Column | Type | Constraints / notes |
|---|---|---|
| id | smallint PK | auto-increment |
| code | text, unique | `^[a-z0-9_]{2,64}$`; stable machine name, e.g. `sec_edgar` |
| provider | text | Organisation that publishes the data, e.g. "U.S. Securities and Exchange Commission" |
| source_name | text | Display name, e.g. "SEC EDGAR" |
| source_type | text | `regulatory_filings` · `market_prices` · `reference_rates` |
| enabled | boolean, default `false` | Whether ingestion may run. Ingestion code must also exist (see below). |
| configuration | jsonb object, default `{}` | Non-secret reference metadata: base URLs, documentation and policy URLs, provider rate limit, `required_settings`, `license_summary`, `attribution`, `redistribution_allowed`. Keys that look like credentials are rejected by the model; secrets live in the environment only. |
| created_at, updated_at | timestamptz, default `now()` | `updated_at` is maintained by the ORM on update |

Seeded by the migration: one row, `sec_edgar`, `enabled = false`, `planned_phase: 2`. This is registration metadata, not financial data.

What is **not** a column: whether ingestion is implemented, whether configuration is complete, and whether data exists. The API computes these on each request (see [API_CONTRACTS.md §2.3](API_CONTRACTS.md#23-data-sources-and-pipeline)), so a stored flag cannot go stale.

### `ingestion_runs` — implemented (Phase 1, first written in Phase 2)
| Column | Type | Constraints / notes |
|---|---|---|
| id | bigint PK | auto-increment |
| data_source_id | smallint FK → `data_sources.id` | `ON DELETE RESTRICT`: a source with history cannot be deleted |
| status | text | `running` · `succeeded` · `partial` · `failed` |
| started_at | timestamptz, default `now()` | |
| completed_at | timestamptz null | Null **if and only if** `status = 'running'`; must be ≥ `started_at` |
| records_processed | integer, default 0 | ≥ 0 |
| records_failed | integer, default 0 | 0 ≤ `records_failed` ≤ `records_processed` |
| error_summary | text null | ≤ 2000 characters. No secrets, no payloads. |
| execution_metadata | jsonb object, default `{}` | Job parameters, code version, etc. |
| created_at | timestamptz, default `now()` | |

Indexes: `ix_ingestion_runs_started_at (started_at DESC)` for the run history, and `ix_ingestion_runs_source_started (data_source_id, started_at DESC)` for per-source history and "last run" lookups.

Nothing writes to this table in Phase 1, and no rows are seeded.

### `validation_results` — implemented (Phase 1, first written in Phase 2)
| Column | Type | Constraints / notes |
|---|---|---|
| id | bigint PK | auto-increment |
| ingestion_run_id | bigint FK → `ingestion_runs.id` | `ON DELETE CASCADE`; indexed |
| validation_type | text | `^[a-z0-9_]{2,64}$`, e.g. `duplicate_fact_conflict`, `balance_sheet_identity` |
| status | text | `passed` · `warning` · `failed` |
| affected_records | integer, default 0 | ≥ 0 |
| message | text | Human-readable summary |
| details | jsonb object, default `{}` | Observed vs expected, tolerance, entity identifiers |
| created_at | timestamptz, default `now()` | |

Index: `ix_validation_results_type_status (validation_type, status)`.

Differences from the Phase 0 proposal:

* Every result belongs to a run. Scheduled freshness checks will create a run of their own rather than leave `ingestion_run_id` null.
* `severity` (`info`/`warning`/`error`) became `status` (`passed`/`warning`/`failed`), so passing checks are recorded too.
* Entity columns (`entity_type`, `entity_id`, `period_end`) and `resolved_at` are deferred to Phase 2, when real checks define what they need. Until then those details go in `details`.

---

## Companies and securities

### `company` — Phase 2
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| cik | char(10) unique | Zero-padded SEC Central Index Key; the canonical identifier |
| name | text | Current conformed name from SEC submissions |
| former_names | jsonb | From submissions `formerNames` |
| sic_code / sic_description | text | SEC SIC classification, used as "sector/industry" (GICS is proprietary) |
| fiscal_year_end | char(4) | `MMDD`, e.g. `0930` |
| entity_type | text | `operating`, … |
| state_of_incorporation | text null | |
| reporting_taxonomy | text | `us-gaap` or `ifrs-full` (dominant in companyfacts) |
| submissions_retrieved_at | timestamptz | |

### `security` — Phase 2
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| company_id | FK null | Null for instruments without a CIK-based company profile |
| ticker | text | |
| exchange | text null | From SEC `company_tickers_exchange.json` |
| security_type | text | `common_stock` · `etf` · `index_proxy` |
| currency | char(3) | ISO 4217 |
| is_benchmark | boolean | |
| valid_from / valid_to | date / date null | Ticker validity window |
| | | Unique: (ticker, exchange, valid_from) |

---

## Fundamentals

### `filing` — Phase 2
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| company_id | FK | |
| accession_number | text unique | e.g. `0000320193-24-000123` |
| form | text | `10-K`, `10-Q`, `10-K/A`, `20-F`, `40-F`, … |
| filed_date | date | |
| acceptance_datetime | timestamptz null | Used for point-in-time ("known as of") queries |
| report_date | date null | Period of report |
| is_amendment | boolean | |

### `financial_fact` (raw, immutable) — Phase 2
One row per XBRL fact as published in SEC companyfacts.

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| company_id | FK | |
| filing_id | FK | via `accn` |
| taxonomy | text | `us-gaap`, `ifrs-full`, `dei`, `srt` |
| concept | text | e.g. `RevenueFromContractWithCustomerExcludingAssessedTax` |
| unit | text | As published: `USD`, `EUR`, `USD/shares`, `shares`, `pure` |
| value | numeric | Exactly as published |
| period_start | date null | Null for instant (balance-sheet) facts |
| period_end | date | |
| duration_days | integer null | Generated: `period_end - period_start` |
| fy / fp | integer / text | **Filing's** fiscal year/period labels, *not* necessarily the fact's own period |
| form | text | Form of the filing that reported it |
| frame | text null | SEC calendar frame (e.g. `CY2023Q4I`), present on SEC's deduplicated pick |
| data_source_id, ingestion_run_id, retrieved_at | | Provenance |
| | | Unique: (company_id, taxonomy, concept, unit, period_start, period_end, filing_id) |

### `line_item_definition` — Phase 2 (reference data)
| Column | Type | Notes |
|---|---|---|
| code | text PK | `revenue`, `cost_of_revenue`, `gross_profit`, `operating_income`, `net_income`, `eps_diluted`, `cash_and_equivalents`, `current_assets`, `total_assets`, `current_liabilities`, `total_liabilities`, `total_equity`, `short_term_debt`, `long_term_debt`, `inventory`, `receivables`, `short_term_investments`, `operating_cash_flow`, `investing_cash_flow`, `financing_cash_flow`, `capex`, `shares_outstanding`, … |
| statement | text | `income` · `balance` · `cash_flow` · `per_share` · `cover` |
| period_kind | text | `duration` · `instant` |
| unit_kind | text | `currency` · `currency_per_share` · `shares` |
| sign_convention | text | e.g. capex stored as a positive outflow |
| display_name, description | text | |

### `concept_mapping` — Phase 2 (reference data, versioned)
| Column | Type | Notes |
|---|---|---|
| id | serial PK | |
| line_item_code | FK | |
| taxonomy / concept | text | |
| priority | smallint | Lower wins when several concepts are present for the same period |
| valid_from_fy / valid_to_fy | integer null | e.g. `SalesRevenueNet` before ASC 606 adoption |
| mapping_version | text | Bumped on change; recorded on `financial_value` |
| notes | text | Rationale |

### `financial_value` (normalized) — Phase 2
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| company_id | FK | |
| line_item_code | FK | |
| period_type | text | `FY` · `Q` (discrete quarter) · `YTD` · `INSTANT` |
| fiscal_year / fiscal_quarter | integer / smallint null | Derived from period dates and `company.fiscal_year_end`, **not** copied from `fy`/`fp` |
| period_start / period_end | date null / date | |
| value | numeric null | |
| unit / currency | text / char(3) | |
| status | text | `reported` · `derived` · `unavailable` · `conflict` |
| derivation | text | `direct` · `q4_from_fy_minus_9m` · `quarter_from_ytd_difference` · `sum_of_components` · `gross_profit_from_revenue_minus_cost` |
| selected_filing_id | FK → filing | Filing whose value was selected |
| first_reported_filing_id | FK → filing | Earliest filing that reported this period |
| is_restated | boolean | Selected value differs from the first-reported value |
| as_first_reported_value | numeric null | Kept when restated |
| transform_version | text | |
| | | Unique: (company_id, line_item_code, period_type, period_end, transform_version) |

### `financial_value_source` — Phase 2
Many-to-many lineage: (`financial_value_id`, `financial_fact_id`, `role` = `input` · `subtracted`).

---

## Market data

### `market_price` — Phase 2/4
| Column | Type | Notes |
|---|---|---|
| security_id | FK | |
| price_date | date | Exchange trading date |
| open / high / low / close | numeric | **Unadjusted**, as provided |
| adj_close | numeric null | Provider's split- and dividend-adjusted close |
| volume | bigint | |
| data_source_id, ingestion_run_id, retrieved_at | | |
| | | PK: (security_id, price_date, data_source_id) |

Adjusted closes change retroactively after each distribution. Re-ingestion updates `adj_close` and records the run, and return calculations always use one consistent pull.

### `corporate_action` — Phase 4 (if the provider supplies it)
(`security_id`, `ex_date`, `action_type` = `split`·`cash_dividend`, `ratio` or `amount`, provenance). Needed to apply splits to portfolio quantities.

### `reference_rate_observation` — Phase 5
(`series_code` e.g. `DTB3`, `obs_date`, `value_percent`, provenance). PK (series_code, obs_date). The risk-free rate is used for Sharpe ratios.

---

## Portfolios

### `portfolio` — Phase 4
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| owner_id | bigint null | Null until auth exists; required before multi-user deployment |
| name | text | |
| base_currency | char(3) | `USD` only, initially |
| cost_basis_method | text | `fifo` (default) · `average_cost` |
| benchmark_security_id | FK null | |
| is_demo | boolean | Demo portfolios are labelled everywhere and excluded from aggregate stats |

### `portfolio_transaction` (ledger, append-mostly) — Phase 4
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| portfolio_id | FK | |
| security_id | FK null | Null for cash-only rows |
| txn_type | text | `buy` · `sell` · `dividend` · `deposit` · `withdrawal` · `fee` · `split` |
| trade_date | date | |
| quantity | numeric null | Positive; direction comes from `txn_type` |
| price | numeric null | Per unit, in `currency` |
| fees | numeric not null default 0 | |
| amount | numeric | Signed cash effect on the portfolio |
| currency | char(3) | |
| split_ratio | numeric null | For `split` |
| note | text null | |
| voided_at | timestamptz null | Corrections void and re-enter; rows are not edited in place |

Check constraints enforce, per `txn_type`, which fields are required and their sign.

---

## Forecasting — Phase 6

### `forecast_run`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| target | text | `revenue` · `net_income` · `log_return_21d` … |
| company_id / security_id | FK null | Exactly one set |
| model_name / model_version | text | `seasonal_naive`, `ets`, `ridge_lags`, … |
| as_of | timestamptz | **Information cutoff:** only facts with `filing.acceptance_datetime ≤ as_of` (or prices dated ≤ `as_of`) are used |
| horizon | integer | Periods ahead |
| train_start / train_end | date | |
| params | jsonb | Hyperparameters and scenario assumptions |
| code_version | text | |

### `forecast_point`
(`forecast_run_id`, `target_period_end`, `scenario` = `base`·`bull`·`bear`, `point`, `lower`, `upper`, `interval_level`).

### `forecast_evaluation`
(`forecast_run_id`, `metric` = `mae`·`rmse`·`mape`·`bias`·`mase`, `value`, `baseline_model`, `baseline_value`, `n_folds`).

## Reports — Phase 7

### `generated_report`
(`id`, `report_type`, `params jsonb`, `data_as_of`, `methodology_version`, `file_format`, `sha256`, `storage_path`, `generated_at`). Exports are regenerated from the same service calls as the UI, and `sha256` makes reconciliation auditable.
