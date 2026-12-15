# Reports

Phase 7 adds CSV, Excel and PDF exports. A report is built from the same service calls as the matching page, so its values are the page's values. It carries its sources, methodology and limitations, and is stored exactly as generated, with a SHA-256 checksum. Endpoints are in [API_CONTRACTS.md §8](API_CONTRACTS.md#8-phase-7-endpoints-reports-implemented) and the table is in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#reports--implemented-phase-7).

## 1. Report types

| Type | Subject | Main tables | Data as of | Where it is served |
|---|---|---|---|---|
| `company_summary` | One company (`cik`), a view (`annual`, `quarterly`, `ttm`) and the last 1–20 periods (default 5) | Income statement, balance sheet, cash flow, ratios, the filings behind the values | The company's latest filing date | Everywhere |
| `comparison` | Two to six companies, a view, and an optional fiscal year and period | Companies and the period compared, metrics side by side, alignment warnings | The latest filing date of the companies | Everywhere |
| `portfolio` | One portfolio, as of a date (default today) | Holdings, totals, closed positions, performance summary, daily performance series, the full ledger including voided entries, warnings | The `as_of` date | Local only |
| `security_risk` | One symbol, window (60–2,520 daily returns, default 252), benchmark (default `SPY`), end date | Risk measures, warnings | The window's last date | Local only |
| `portfolio_risk` | One portfolio, window, end date | Risk measures, holding and sector concentration, holding and sector weights, warnings | The window's last date | Local only |
| `forecast` | One stored forecast run | Run details and verdict, forecast points with intervals, evaluation against the baselines, sensitivity, realized values, history, backtest records | The run's as-of date | Local only |

"Local only" follows the rule for portfolios, risk and forecasting ([ARCHITECTURE.md §13.2](ARCHITECTURE.md#132-single-owner-local-only)). Those reports, and the report history, are served only when `FINSIGHT_ENV` is `development` or `test`; otherwise the API returns `403 local-only-feature`. Company and comparison reports use only public SEC data, so they are served everywhere.

Every report states what it is: financial reports say "Figures normalized by FinSight from SEC filings; ratios are calculated. Not investment advice.", risk reports "Historical measures; not a forecast." and forecast reports the run's own estimate statement.

## 2. One document, three formats

Each builder (`backend/app/reports/builders.py`) produces a format-neutral `ReportDocument`: a title, metadata, tables of typed cells and an appendix. Three renderers turn it into a file:

| Format | What it holds |
|---|---|
| CSV | One line per value (long format), for analysis and reconciliation: `table,row,row_label,column,column_label,value,unit,note`, UTF-8, CRLF line endings. Values are unrounded and machine-readable: decimals as stored (`0.403321…`), ratios as fractions, dates as ISO 8601, empty when there is no value. `unit` gives the currency or measure; `note` says why a value is missing, restated, flagged or withheld. |
| Excel | A **Report** sheet (title, statement, metadata, notices), one sheet per table, then **Sources**, **Methodology** and **Limitations and notices**. Values are stored as numbers with formats for display (percentages, multiples, millions), so the cell holds the full value. Notes on missing values appear in grey italics; notes on present values are cell comments. Header rows are frozen and filtered. |
| PDF | Landscape Letter, for reading. The same tables, formatted as on the pages (millions, percentages, multiples), with the page header, page numbers and the statement on every page. Long series (the daily portfolio performance, forecast backtests, monthly history) are left out of the PDF and listed by name; they are in the CSV and Excel files. The appendix starts on a new page. |

All three end with the same appendix:

* **Report**: type, parameters, generated at, data as of, methodology version, generator version.
* **Sources**: each source the report relied on, its attribution and licence summary, whether it is user-provided, and whether its raw values may be exported.
* **Methodology**: the formulas and rules used, as in [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md) and [FORECASTING.md](FORECASTING.md).
* **Limitations and notices**: what the figures do not say, and anything withheld.

## 3. Export gating

Owner decision for this phase: **allow the owner's own CSV data**.

| Raw values from | In exports |
|---|---|
| SEC EDGAR (`redistribution_allowed: true`) | Included |
| Your own CSV imports of prices and rates (`user_provided: true`) | Included, labelled user-provided and unverified |
| Tiingo prices, FRED rates, or any source not in the registry | **Withheld.** The cell is empty with the note `Withheld (<source> licence)`, and the report opens with "N raw value(s) withheld." and the reason |
| Figures FinSight derives from any source (returns, market values, risk measures, forecasts) | Included, with the source's attribution in the Sources appendix |

The rule is in `backend/app/reports/policy.py` and reads each source's `configuration` from `data_sources`, so a source's terms are changed in one place. The API returns the policy text on `GET /reports/types`, and the Reports page shows it.

Whether showing derived figures is allowed depends on each provider's terms. Confirm with the provider before a public launch ([DATA_SOURCES.md](DATA_SOURCES.md#display-and-export-gating)).

## 4. Storage and reproducibility

Generation is synchronous: one request builds, renders, hashes and stores the file (no job queue). Reports are tens to hundreds of kilobytes; anything over 10 MiB is refused with `422`. Each row of `generated_reports` keeps:

* the exact bytes, with `size_bytes` and `sha256`. Both are **checked by the database** against the bytes, so a stored report cannot disagree with its checksum;
* the parameters, data-as-of date, methodology version and generator version (`reports-1`), so the report can be produced again. Regenerating later can give different values if the data has changed since; the stored file stays as it was.

A download returns the stored bytes with `Content-Disposition: attachment`, `X-Content-SHA256` and a strong `ETag`. Anyone holding a file can compare its SHA-256 with the one the API lists.

The PDF is generated with ReportLab's invariant mode and the Excel workbook's properties come from the generation time, so the same document renders to the same bytes.

## 5. Safety of the files

* **Spreadsheet formula injection.** Company names, notes, symbols and other text come from filings and user input. In CSV, any text that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`. In Excel, every text cell is written as a string, so it can never become a formula. Characters that are illegal in XML are removed.
* **PDF markup.** Text is escaped before it reaches ReportLab's paragraph markup. Characters outside the standard PDF font (≈, ≤, −, Σ …) are replaced with ASCII equivalents.
* **Secrets.** Reports contain no API key and no configuration value. Parameters are validated by the API (Pydantic models with limits) before any query runs.

## 6. Reconciliation tests

* `backend/tests/api/test_reports.py` generates every type through the API over SYNTHETIC data. It checks the CSV value for value against the matching API endpoint: statements, ratios against `value_exact`, comparison metrics, holdings, risk measures and forecast points. It also checks the workbook and the PDF text, Tiingo withholding, formula and markup injection, local-only gating, the size limit and the database checksum constraints.
* `backend/tests/unit/test_report_rendering.py` pins the formats, units, notes and policy, and checks that wide tables fit the PDF page.
* `frontend/e2e/reports.seeded.spec.ts` exports a company summary and a portfolio from their pages and checks the downloaded CSV against the API, including the hand-computed gross margin (340 / 843) and portfolio market value (50 × 110). It creates a comparison PDF on the Reports page, checks that a download from the history has the stored SHA-256, and deletes it.

All test data is synthetic. No test contacts SEC, Tiingo or FRED.

## 7. Where to export

* The **Reports** page creates any report type, lists stored reports (newest first, with the data date, size and SHA-256 prefix) and deletes them after a confirmation.
* **Export** controls sit on the company statements panel, the comparison, each portfolio, its risk panel, the security risk view and each forecast run. Each exports what the page shows, in Excel, PDF or CSV.

## 8. Known limitations

* **Shared deployments.** In a shared deployment (`FINSIGHT_ENV` other than `development` or `test`), CORS allows only `GET` from the browser. The Phase 8 deployment serves the web app from the API's origin, so company, comparison and **demo portfolio** reports can be created from its pages ([DEPLOYMENT.md](DEPLOYMENT.md)). Reports on private portfolios, risk and forecasts, and the report history, stay local only.
* **Rate limiting and retention (Phase 8).** Locally, reports are kept until you delete them. On a shared deployment, each client may create `REPORT_RATE_LIMIT_PER_HOUR` reports an hour (default 20, `429 rate-limited` above it), and creating a report first deletes stored reports older than `REPORT_RETENTION_DAYS` (default 30). `python -m app.cli reports prune --older-than-days N` does the same by hand. A link to a report deleted this way answers 404. The history still needs accounts before it can be offered there.
* **No live data.** The reports have been generated only from SYNTHETIC fixtures, prices and rates. No live SEC, Tiingo or FRED data has been exported.
* **Large statements.** A company summary shows at most 20 periods, and PDF tables shrink their columns to fit the page; the CSV and Excel files are the complete record.
