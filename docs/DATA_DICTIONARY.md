# Data Dictionary

Status: every table on this page is **implemented**, through Phase 8 (migrations `0001`–`0007`); each heading names the phase that introduced it. Types are PostgreSQL.

Naming: tables use **plural** names (`companies`, `securities`, `generated_reports` …). Most tables have `created_at timestamptz not null default now()`, and mutable ones also have `updated_at`; child rows that live and die with their parent (such as `forecast_points`) do not.

## Design principles

1. **Raw and normalized are separate.** `sec_raw_facts` stores what the SEC said, unaltered (and `sec_source_documents` the exact downloaded bytes). `normalized_facts` stores standardized metrics with lineage back to the raw fact(s) and the derivation method.
2. **CIK, not ticker, identifies a company.** Tickers change and get reused; they live in `company_identifiers` (history) and `sec_ticker_map` (SEC's current list). A `securities` table for priced instruments arrives with market data in Phase 4.
3. **Derived things are computed, not stored**, until there is a measured reason to cache them. These are ratios, portfolio positions and statements (a statement is a *view* over line items, not a table).
4. **Every ingested row knows its provenance:** `data_source_id`, `ingestion_run_id` and `retrieved_at`.
5. **No zero-filling.** An absent value is an absent row, or `NULL` with a status. It is never `0`.

## Entity overview

```text
data_sources 1─* ingestion_runs 1─* validation_results               (implemented, Phase 1)
companies 1─* company_identifiers                                     (implemented, Phase 2)
companies 1─* sec_filings 1─* sec_raw_facts *─* normalized_facts      (via normalized_fact_sources)
sec_source_documents 1─* sec_raw_facts ; xbrl_concepts ; sec_ticker_map
metric + concept mapping registry: version-controlled code, not tables (app/reference/sec_mappings.py)
companies 0..1─* securities 1─* market_prices ; securities 1─* corporate_actions   (implemented, Phase 4)
portfolios 1─* portfolio_transactions *─1 securities ; portfolios *─0..1 securities (benchmark)
data_sources 1─* reference_rate_observations (risk-free rate)            (implemented, Phase 5)
forecast_runs 1─* forecast_points ; forecast_runs 1─* forecast_evaluations  (implemented, Phase 6)
generated_reports (the stored file, its parameters and SHA-256)           (implemented, Phase 7)
```

Tables from the brief that are deliberately **not** created:

| Brief entity | Decision |
|---|---|
| `financial_statements` | A statement is a grouping of metrics (`MetricDefinition.statement`). A table would duplicate `normalized_facts`. |
| `financial_metrics` | Ratios are computed on read from `normalized_facts` by versioned pure functions (Phase 3). Add a cache table later only if needed. |
| `portfolio_positions` | Derived from the transaction ledger on every request (Phase 4). Storing balances invites drift; no snapshot cache was needed. |
| `benchmarks` | A benchmark is an ordinary `securities` row (e.g. an ETF) chosen per portfolio in `portfolios.benchmark_security_id`. No `is_benchmark` flag: any security can be one. |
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

Seeded by migration `0001`: one row, `sec_edgar`, `enabled = false`, `planned_phase: 2`. Migration `0002` sets `enabled = true`, replaces `planned_phase` with `implemented_phase: 2`, and adds `datasets` and `client_rate_limit_requests_per_second_default: 5` (the downgrade restores the Phase 1 row). This is registration metadata, not financial data.

What is **not** a column: whether ingestion is implemented, whether configuration is complete, and whether data exists. The API computes these on each request (see [API_CONTRACTS.md §2.3](API_CONTRACTS.md#23-data-sources-and-pipeline)), so a stored flag cannot go stale.

### `ingestion_runs` — implemented (Phase 1; written by the SEC pipeline since Phase 2)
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
| execution_metadata | jsonb object, default `{}` | Trigger, app and normalization versions, job parameters, and per-company outcomes (first 200) |
| run_type | text null | Phase 2. `company_ingest` · `metadata_refresh` · `facts_refresh` · `reprocess` · `ticker_map_refresh`; null only for pre-Phase 2 rows |
| companies_processed, companies_failed | integer, default 0 | Phase 2. ≥ 0; `companies_failed` ≤ `companies_processed` |
| filings_processed, raw_facts_retrieved, raw_facts_inserted, normalized_facts_created, records_skipped | integer, default 0 | Phase 2. ≥ 0. `raw_facts_inserted` counts only rows new to the database, so an unchanged re-run reports 0 |
| validation_warnings, validation_failures | integer, default 0 | Phase 2. ≥ 0 |
| api_requests | integer, default 0 | Phase 2. SEC HTTP requests made by the run, retries included |
| created_at | timestamptz, default `now()` | |

For SEC runs, `records_processed` = filings processed + raw facts retrieved + ticker-map rows; `records_failed` counts facts and filings that could not be stored in typed form.

Indexes: `ix_ingestion_runs_started_at (started_at DESC)` for the run history, and `ix_ingestion_runs_source_started (data_source_id, started_at DESC)` for per-source history and "last run" lookups.

No rows are seeded. Only ingestion jobs write runs; nothing fabricates history.

### `validation_results` — implemented (Phase 1; written by the SEC pipeline since Phase 2)
| Column | Type | Constraints / notes |
|---|---|---|
| id | bigint PK | auto-increment |
| ingestion_run_id | bigint FK → `ingestion_runs.id` | `ON DELETE CASCADE`; indexed |
| validation_type | text | `^[a-z0-9_]{2,64}$`, e.g. `duplicate_fact_conflict`, `balance_sheet_identity` |
| status | text | `passed` · `warning` · `failed` |
| affected_records | integer, default 0 | ≥ 0 |
| message | text | Human-readable summary |
| details | jsonb object, default `{}` | Observed vs expected, tolerance, entity identifiers |
| cik | text null FK → `companies.cik` | Phase 2. `ON DELETE CASCADE`; null for run-level checks such as the ticker map |
| subject_type | text null | Phase 2. `company` · `filing` · `raw_fact` · `normalized_fact` · `source_document`; Phase 4 adds `security` · `market_price`; Phase 5 adds `reference_rate` |
| security_id | bigint null FK → `securities.id` | Phase 4. `ON DELETE CASCADE`; set by price checks |
| created_at | timestamptz, default `now()` | |

Indexes: `ix_validation_results_type_status (validation_type, status)`, `ix_validation_results_cik_status (cik, status)` and `ix_validation_results_security_status (security_id, status)`. The check types written by the SEC pipeline are listed in [SEC_INGESTION.md §6](SEC_INGESTION.md#6-validation).

Differences from the Phase 0 proposal:

* Every result belongs to a run. Scheduled freshness checks will create a run of their own rather than leave `ingestion_run_id` null.
* `severity` (`info`/`warning`/`error`) became `status` (`passed`/`warning`/`failed`), so passing checks are recorded too.
* Phase 2 added `cik` and `subject_type`. Per-fact identifiers (fact IDs, periods, accession numbers) go in `details`. `resolved_at` is not needed: each company's open issues are the results of its latest run.

---

## SEC pipeline tables — implemented (Phase 2)

Created by migration `0002` (`backend/alembic/versions/20261210_0002_sec_financial_data_pipeline.py`). Models: `backend/app/models/sec.py`. The pipeline that writes them is described in [SEC_INGESTION.md](SEC_INGESTION.md). Natural keys are SHA-256 hashes of the listed parts, so every write is an idempotent upsert.

### `companies`
| Column | Type | Notes |
|---|---|---|
| cik | text PK | 10 digits, zero-padded (check constraint). The canonical identifier |
| name | text | Current conformed name from submissions |
| entity_type, sic_code, sic_description, state_of_incorporation | text null | As reported. SIC is the industry classification (GICS is proprietary) |
| fiscal_year_end | text null | `MMDD`, from submissions `fiscalYearEnd` |
| tickers, exchanges | jsonb arrays | Current values from submissions |
| entity_metadata | jsonb object | Other submissions profile fields (addresses excluded) |
| reporting_taxonomies | jsonb null | Taxonomies present in companyfacts, e.g. `["dei", "us-gaap"]` |
| latest_filing_date, latest_period_end | date null | |
| metadata_retrieved_at, facts_retrieved_at | timestamptz null | `facts_retrieved_at` stays null when SEC has no companyfacts (404) |
| facts_sha256 | text null | Hash of the last processed companyfacts document (skips unchanged downloads) |
| normalization_version | text null | Version that produced the current normalized facts |
| last_ingestion_run_id | bigint null FK → `ingestion_runs` | `ON DELETE SET NULL` |
| last_ingestion_status | text null | `succeeded` · `partial` · `failed` |
| last_successful_ingestion_at | timestamptz null | |

A company with raw or normalized facts cannot be deleted (`RESTRICT`).

### `company_identifiers`
Ticker and name history. Unique `natural_key` (CIK, type, value, exchange, source).

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| cik | text FK → `companies` | `ON DELETE CASCADE` |
| identifier_type | text | `ticker` · `name` |
| value, exchange | text, text null | |
| source | text | `sec_submissions` · `sec_submissions_former_names` · `sec_company_tickers_exchange` |
| valid_from, valid_to | date null | From SEC `formerNames` where reported; otherwise null |
| is_current | boolean | Set false when a later submissions document no longer lists the value |
| first_seen_at, last_seen_at | timestamptz | When FinSight first and last saw the value |

### `sec_ticker_map`
SEC's `company_tickers_exchange.json`: one row per (CIK, ticker, exchange), with `company_name`, `is_current` (false once SEC stops listing it), first/last seen times and the `source_document_id` it came from. Used for ticker → CIK resolution; it does not register companies.

### `sec_source_documents`
Every distinct SEC document version, stored unaltered. Unique `natural_key` (document type, URL, SHA-256).

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| document_type | text | `submissions` · `submissions_page` · `companyfacts` · `company_tickers_exchange` |
| cik | text null | |
| url | text | |
| sha256 | text | Hash of the uncompressed bytes |
| byte_size | bigint | Uncompressed size |
| content_encoding, payload | text, bytea | `gzip`; the exact response bytes, compressed |
| http_last_modified | text null | |
| first_retrieved_at, last_retrieved_at | timestamptz | |
| first_ingestion_run_id, last_ingestion_run_id | bigint null FK | `ON DELETE SET NULL` |

Append-only: a download whose bytes changed creates a new row, and earlier versions are kept, so every raw fact can still be traced to the exact document it was parsed from (`RESTRICT`). Re-downloading identical bytes only updates `last_retrieved_at`, `last_ingestion_run_id` and `http_last_modified`. No retention policy exists yet, so storage grows with each changed companyfacts version.

### `sec_filings`
Unique (`cik`, `accession_number`).

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| cik | text FK → `companies` | `RESTRICT` |
| accession_number | text | `##########-##-######` (check constraint) |
| form | text | `10-K`, `10-Q`, `10-K/A`, `8-K`, … |
| filing_date, report_date | date, date null | |
| acceptance_datetime | timestamptz null | Kept for future point-in-time queries |
| primary_document, primary_document_description | text null | |
| is_amendment | boolean | Form ends in `/A` |
| is_xbrl, is_inline_xbrl | boolean null | |
| archive_url | text | EDGAR archive folder of the filing |
| record_source | text | `submissions`, or `companyfacts` for filings known only because facts cite them |
| filing_metadata | jsonb object | Other submissions columns (items, size, act, …) |

### `xbrl_concepts`
Unique (`taxonomy`, `concept`), with the SEC `label` and `description`. Labels shown on drill-down.

### `sec_raw_facts`
One row per distinct XBRL fact in companyfacts, **exactly as published**. Unique `fact_key` = SHA-256 of (CIK, taxonomy, concept, unit, start, end, accession, canonical value).

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| cik | text FK → `companies` | `RESTRICT` |
| filing_id | bigint FK → `sec_filings` | `RESTRICT`; never null |
| accession_number, form, filed_date | text, text, date | Of the reporting filing |
| taxonomy, concept, unit | text | Unit as published: `USD`, `EUR`, `USD/shares`, `shares`, `pure`, … |
| value | numeric | Exact decimal |
| period_start | date null | Null for instants (`period_end ≥ period_start` checked) |
| period_end | date | |
| fiscal_year, fiscal_period | integer null, text null | SEC `fy`/`fp`: the **filing's** labels, not the fact's own period |
| frame | text null | SEC's calendar frame. The only field updated in place: SEC reassigns frames |
| extra | jsonb null | Any fact fields FinSight does not model, kept verbatim |
| source_document_id | bigint FK → `sec_source_documents` | `RESTRICT` |
| first_ingestion_run_id | bigint null FK | |
| ingested_at | timestamptz | |

Every fact is stored, mapped or not. A raw fact cited by lineage cannot be deleted.

### `normalized_facts`
Standardized observations. Unique `natural_key` = (CIK, metric, frequency, start, end, unit, normalization version).

| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| cik | text FK → `companies` | `RESTRICT` |
| metric, statement | text | From the mapping registry; `income_statement` · `balance_sheet` · `cash_flow_statement` |
| period_type | text | `duration` · `instant`; instants have no `period_start` (checked) |
| frequency | text | `annual` · `quarterly` · `year_to_date` · `point_in_time` |
| fiscal_year, fiscal_period | integer, text | From period dates and `fiscal_year_end`; `FY`, `Q1`–`Q4` |
| period_start, period_end | date null, date | |
| unit, currency | text, text null | As reported; never converted |
| value | numeric null | Null **only** when `validation_status = 'invalid'` (checked) |
| derivation | text | `reported` · `quarter_from_ytd_difference` · `q4_from_annual_minus_ytd` · `gross_profit_from_revenue_minus_cost` · `free_cash_flow_from_ocf_minus_capex` |
| concept | text null | `taxonomy:concept` of reported values |
| selected_filing_id, selected_accession, selected_filed_date | | Filing whose value is displayed |
| first_reported_accession, first_reported_value | text null, numeric null | |
| is_restated, restatement_type | boolean, text | `none` · `amended_filing` · `later_filing` · `derived_from_restated_input` |
| observation_count, distinct_value_count | smallint | How many facts reported this period, and how many distinct values |
| selection_policy | text | `latest_filed` |
| normalization_version, mapping_version | text | |
| validation_status | text | `valid` · `warning` · `invalid` |
| validation_messages | jsonb array | `{code, message}` per finding |
| derivation_details | jsonb object | Formula and input references for derived values |
| ingestion_run_id | bigint null FK | Run that last wrote the row |

### `normalized_fact_sources`
Lineage. Primary key (`normalized_fact_id`, `raw_fact_id`, `role`). `role` is `selected` · `alternative` (other filings reporting the same period) · `minuend` · `subtrahend` · `component`. Deleting a normalized fact deletes its lineage (`CASCADE`); a referenced raw fact cannot be deleted (`RESTRICT`).

### Mapping registry (code, not tables)
Metric definitions and concept mappings live in `backend/app/reference/sec_mappings.py`, versioned with `MAPPING_VERSION`, reviewed in pull requests, and served at `GET /api/v1/reference/sec-mappings`. The Phase 0 plan proposed `line_item_definition` and `concept_mapping` tables; code was chosen because mappings change only with a code release and must be reviewed with the logic that uses them. Each row of `normalized_facts` records the `mapping_version` it was produced with.

Version `2026.12.2` has 27 metrics. Phase 3 added three balance-sheet instants, all currency, non-additive: `short_term_investments`, `receivables` (accounts receivable, net) and `inventory`.

### Company analytics (computed, not stored) — Phase 3
Statements, ratios and comparisons are calculated on request from `normalized_facts` (`backend/app/analytics/`); no table stores them. A trailing-twelve-months value is the sum of four discrete quarterly rows and keeps all four ids, so its lineage is the lineage of those rows. Each metric result keeps the ids of the facts behind every input. Results carry `METHODOLOGY_VERSION` (0.2); formulas are in [FINANCIAL_METHODOLOGY.md §3](FINANCIAL_METHODOLOGY.md#3-company-metrics).

---

## Market data — implemented (Phase 4)

Sources, the CSV format and the checks are in [MARKET_DATA.md](MARKET_DATA.md). `ingestion_runs.run_type` gained `price_import` and `price_refresh`.

**Demo prices (Phase 8).** Migration `0007` (`20261215_0007_demo_price_source.py`) adds one `data_sources` row, `demo_synthetic`: `source_type = 'market_prices'`, configuration `synthetic: true` and `redistribution_allowed: true`. Its prices are invented by `app/demo/synthetic.py` for four securities whose symbols start with `DEMO-` and whose names end in `(SYNTHETIC)`. They are stored through the same price pipeline, as `price_import` runs, and are never attached to a real ticker. No table was added.

### `securities`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| symbol | text unique | `^[A-Z0-9][A-Z0-9.\-]{0,15}$`, upper-cased on input |
| name, exchange | text null | Recorded from the first import or provider metadata; never invented |
| currency | text null | ISO 4217. Null until a price import states it; later imports in another currency are refused |
| security_type | text, default `other` | `stock` · `etf` · `fund` · `other` |
| cik | text null FK → `companies.cik` | `ON DELETE SET NULL`. Not filled in automatically yet |
| created_at, updated_at | timestamptz | |

A symbol typed into a portfolio transaction creates a bare row (symbol only), so a holding can exist before any price does. It then shows as unpriced.

### `market_prices`
| Column | Type | Notes |
|---|---|---|
| security_id | FK → `securities.id` | `ON DELETE CASCADE` |
| price_date | date | Trading date as supplied |
| data_source_id | FK → `data_sources.id` | `price_csv_import`, `tiingo` or `demo_synthetic` (Phase 8) |
| open, high, low | numeric(20,6) null | As supplied. Checks: positive, high ≥ low, open within [low, high] |
| close | numeric(20,6) | **Unadjusted**, positive, within [low, high] |
| adj_close | numeric(20,6) null | The source's split- and dividend-adjusted close; only stored if supplied |
| volume | bigint null | ≥ 0 |
| currency | text | ISO 4217 |
| validation_status | text, default `valid` | `valid` · `warning` (rows failing a hard check are never stored) |
| ingestion_run_id | FK null → `ingestion_runs.id` | `ON DELETE SET NULL`; the run that last wrote the row |
| retrieved_at | timestamptz | |
| | | PK: (security_id, price_date, data_source_id). Index (data_source_id, price_date) |

Re-importing a date from the same source replaces that row; other sources' rows are never touched. Valuation uses one source per security ([MARKET_DATA.md §1](MARKET_DATA.md#1-sources)).

### `corporate_actions`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| security_id, data_source_id | FK | |
| action_type | text | `split` (needs `split_ratio` > 0) · `cash_dividend` (needs `cash_amount` > 0); the other value must be null |
| ex_date | date | |
| split_ratio | numeric(20,10) null | New shares per old share |
| cash_amount | numeric(20,6) null | Per share |
| ingestion_run_id, retrieved_at | | Provenance |
| | | Unique: (security_id, data_source_id, action_type, ex_date) |

Recorded from the `dividend` / `split_ratio` CSV columns or Tiingo's `divCash` / `splitFactor`. The large-move check uses them. Portfolio splits and dividends are **not** applied from here automatically: the owner records them as ledger transactions, so the ledger stays the only source of truth.

## Reference rates — implemented (Phase 5)

Migration `0004`. Sources, the CSV format and the checks are in [MARKET_DATA.md §7](MARKET_DATA.md#7-reference-rates). `ingestion_runs.run_type` gained `rate_import` and `rate_refresh`. `data_sources` gained `rate_csv_import` and `fred` (`source_type = 'reference_rates'`).

### `reference_rate_observations`
| Column | Type | Notes |
|---|---|---|
| series_code | text | Upper case, 1–32 letters, digits or `_` (e.g. `DTB3`) |
| obs_date | date | Observation date as published |
| data_source_id | FK → `data_sources.id` | `ON DELETE RESTRICT`; `rate_csv_import` or `fred` |
| value_percent | numeric(9,4) | Percent per year as published (`5.24` = 5.24%). Check: between −5 and 30. Dates without a value are not stored |
| validation_status | text, default `valid` | `valid` · `warning` (rows failing a hard check are never stored) |
| ingestion_run_id | FK null → `ingestion_runs.id` | `ON DELETE SET NULL`; the run that last wrote the row |
| retrieved_at | timestamptz | |
| | | PK: (series_code, obs_date, data_source_id). Index (data_source_id, obs_date) |

Re-importing a date from the same source replaces that row. Risk analytics read DTB3 from one source ([FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics)). Risk measures themselves are computed on read and not stored.

---

## Portfolios — implemented (Phase 4)

Rules: [FINANCIAL_METHODOLOGY.md §4](FINANCIAL_METHODOLOGY.md#4-portfolio-accounting). Nothing derived (positions, cash, P&L, returns) is stored.

### `portfolios`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| name | text | 1–100 characters after trimming; unique case-insensitively (`lower(name)` index) |
| description | text null | ≤ 500 |
| base_currency | text, default `USD` | `USD` only for now (check constraint) |
| cost_basis_method | text, default `fifo` | `fifo` · `average_cost` |
| benchmark_security_id | FK null → `securities.id` | `ON DELETE SET NULL` |
| is_demo | boolean, default false | Set only by `python -m app.cli demo seed`, never through the API. Demo portfolios are labelled in the UI and, since Phase 8, are the only portfolios a shared deployment serves (read-only) |
| created_at, updated_at | timestamptz | |

**No `owner_id`.** The Phase 0 proposal had a nullable one. There are no accounts yet, and a column nobody checks would suggest protection that doesn't exist, so it was left out. The API serves portfolios only in development and test ([ARCHITECTURE.md §13.2](ARCHITECTURE.md#132-single-owner-local-only)). Accounts must add the column, and an ownership check on every query, before private portfolios are served on a shared deployment. Phase 8 shared deployments serve only `is_demo` portfolios.

### `portfolio_transactions` (ledger)
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| portfolio_id | FK → `portfolios.id` | `ON DELETE CASCADE` |
| txn_type | text | `deposit` · `withdrawal` · `buy` · `sell` · `dividend` · `fee` · `split` |
| trade_date | date | Not in the future (checked by the API) |
| security_id | FK null → `securities.id` | `ON DELETE RESTRICT`. Required for buy, sell, dividend and split; null otherwise |
| quantity | numeric(24,8) null | > 0. Buy and sell only |
| price | numeric(20,6) null | > 0, per share. Buy and sell only |
| fees | numeric(20,6), default 0 | ≥ 0. Non-zero only on buy and sell |
| amount | numeric(20,6) null | > 0. Deposit, withdrawal, dividend and fee only |
| split_ratio | numeric(20,10) null | > 0 and ≠ 1. Split only |
| currency | text, default `USD` | |
| note | text null | ≤ 500 |
| voided_at, void_reason | timestamptz null, text null | Both null or both set. Corrections void and re-enter; rows are never edited |
| created_at | timestamptz | |
| | | Index (portfolio_id, trade_date, id): the replay order |

**Amounts are unsigned.** The type gives the direction, and the API derives the signed `cash_effect`. This differs from the Phase 0 proposal (a signed `amount`), which allowed contradictory rows such as a deposit with a negative amount. The `columns_match_type` check constraint enforces, per type, which columns are required and which must be null.

---

## Forecasting — implemented (Phase 6)

Migration `0005`. Rules: [FINANCIAL_METHODOLOGY.md §6](FINANCIAL_METHODOLOGY.md#6-forecasting); description: [FORECASTING.md](FORECASTING.md). Forecasts are estimates: values are `double precision`, never `numeric`, and nothing here is a reported figure. A run that cannot be computed is not stored. Sensitivity tables and forecast-versus-actual comparisons are computed on read.

### `forecast_runs`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| target | text | `revenue` · `net_income` · `log_return` |
| cik | FK null → `companies.cik` | `ON DELETE CASCADE`. Set for `revenue` and `net_income` only |
| security_id | FK null → `securities.id` | `ON DELETE CASCADE`. Set for `log_return` only (check `subject_matches_target`) |
| model_name / model_version | text | `holt_winters` · `ridge_seasonal_lags` · `ridge_momentum`; version `1` |
| frequency | text | `quarterly` · `daily` |
| horizon | smallint | ≥ 1. Quarters (1–8) or trading days (5, 21, 63) |
| unit | text | `USD` or `log_return` |
| as_of | date | **Information cutoff:** only facts with `filed_date ≤ as_of`, or prices dated ≤ `as_of`, are used |
| train_start / train_end | date | First and last period end (or price date) in the training series. Check: `train_start ≤ train_end ≤ as_of` |
| observations | integer | Quarters, or daily returns |
| params | jsonb | The model's fitted parameters (e.g. Holt-Winters `alpha`, `beta`, `gamma`, `phi`) |
| assumptions | jsonb | `bull_growth_pp`, `bear_growth_pp` (null for returns), `interval_level` (0.8) |
| verdict / verdict_detail | text | `beats_baselines` · `does_not_beat_baseline` · `not_enough_evaluation`, with the sentence shown to the user |
| inputs | jsonb | The training `history` (label, period end, value); `vintages` (filing dates replayed); `restated_periods`; `fiscal_year_end`; or `price_basis`, `price_source`, `last_price_date` |
| backtest | jsonb | Every backtest record: series, origin label, target label, step, forecast, actual |
| limitations | jsonb | List of sentences shown with the run |
| created_at | timestamptz | |
| | | Indexes on `cik` and `security_id` |

### `forecast_points`
| Column | Type | Notes |
|---|---|---|
| run_id | FK → `forecast_runs.id` | `ON DELETE CASCADE` |
| series | text | The model or a baseline (`seasonal_naive`, `seasonal_naive_drift`, `zero_return`, `historical_mean`) |
| scenario | text | `base` · `bull` · `bear` (bull and bear: the model, fundamentals only) |
| step | smallint | ≥ 1 |
| role | text | `model` · `baseline` |
| target_label | text | `FY2025 Q1`, or `21 trading days after 2024-08-12` |
| target_period_end | date null | Expected quarter end (null for returns) |
| point | double | |
| lower / upper | double null | Empirical 80% interval; null with fewer than 8 backtest errors at the step, and for scenarios. Check: `lower ≤ upper` (the point can sit outside it when the model is biased) |
| | | PK: (run_id, series, scenario, step) |

### `forecast_evaluations`
| Column | Type | Notes |
|---|---|---|
| run_id | FK → `forecast_runs.id` | `ON DELETE CASCADE` |
| series | text | The model and each baseline, evaluated at the same origins |
| role | text | `model` · `baseline` |
| forecasts / origins | integer | Backtest forecasts and origins scored |
| mae, rmse, bias, mase | double null | Bias is the mean of forecast − actual |
| mape | double null | Null when not meaningful, with `mape_note` saying why |
| | | PK: (run_id, series) |

Deviations from the Phase 0 proposal: the subject is a `cik` (companies are keyed by CIK) or a `security_id`; `as_of` is a date compared with `filed_date` (the stored filing date; SEC acceptance times are not stored); the return target is `log_return` with the horizon in `horizon` rather than in the target name; evaluations hold one row per series instead of one per metric, so each baseline is a row of its own; `code_version` is replaced by `model_version`.

## Reports — implemented (Phase 7)

Migration `0006`. Formats and gating: [REPORTS.md](REPORTS.md).

### `generated_reports`
| Column | Type | Notes |
|---|---|---|
| id | bigint PK | |
| report_type | text | `company_summary` · `comparison` · `portfolio` · `security_risk` · `portfolio_risk` · `forecast` (CHECK) |
| title, subject | text | As shown in the file and the history |
| file_format | text | `csv` · `xlsx` · `pdf` (CHECK) |
| media_type, file_name | text | Served on download |
| content | bytea | The exact bytes generated. Not loaded with the row; read only for a download |
| size_bytes | integer | CHECK `size_bytes = octet_length(content)` |
| sha256 | text | Lower-case hex. CHECK `sha256 = encode(sha256(content), 'hex')`, so the database rejects a checksum that does not match the bytes |
| params | jsonb | The validated request parameters, including `type` |
| data_as_of | date null | Latest filing date (company, comparison), `as_of` (portfolio), window end (risk) or run as-of date (forecast) |
| methodology_version | text null | The methodology the figures follow |
| generator_version | text | Version of the report builders and renderers (`reports-1`) |
| local_only | boolean | Whether the report is served only in development and test |
| notices | jsonb | Notices shown with the report, e.g. how many raw values were withheld and why |
| created_at | timestamptz | Index `ix_generated_reports_created_at` |

Deviations from the Phase 0 proposal: the file is stored in the database (`content`) instead of at a `storage_path`, so a report and its checksum cannot drift apart and backups include it; `generated_at` is `created_at`; `title`, `subject`, `media_type`, `file_name`, `size_bytes`, `generator_version`, `local_only` and `notices` were added.
