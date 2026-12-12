# SEC EDGAR Ingestion (Phase 2)

How FinSight collects company filings and XBRL financial facts from SEC EDGAR, stores them
unaltered, normalizes them into standardized metrics, and validates the result. The accounting
rules are in [FINANCIAL_METHODOLOGY.md §2](FINANCIAL_METHODOLOGY.md#2-from-sec-facts-to-statements);
the tables are in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#sec-pipeline-tables--implemented-phase-2).

> **Verification status.** The pipeline has been exercised end to end only against the
> **synthetic fixtures** in `backend/tests/fixtures/sec/`. No live SEC ingestion has been run:
> no `SEC_USER_AGENT` contact address has been supplied, and the development environment's
> network policy blocks `data.sec.gov` and `www.sec.gov`. See [§9](#9-live-verification-checklist).

## 1. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SEC_USER_AGENT` | *(none)* | **Required for any SEC request.** Application name and a contact email the owner controls, e.g. `FinSight/0.2 (data-team@your-own-domain.org)`. |
| `SEC_MAX_REQUESTS_PER_SECOND` | `5` | Client-side throttle. Values above SEC's limit of 10 are rejected at startup. |
| `SEC_REQUEST_TIMEOUT_SECONDS` | `30` | Per-request timeout. |
| `SEC_MAX_RETRIES` | `4` | Retries for 429, 5xx, timeouts and connection errors. |
| `SEC_FACTS_MAX_AGE_DAYS` | `7` | Incremental runs re-download companyfacts older than this. |
| `DATABASE_URL` | *(none)* | Required by every CLI command. |

`SEC_USER_AGENT` must be supplied by the project owner. FinSight never invents one. It refuses
values that are missing, contain no email address, or use placeholder domains such as
`example.com`, `your-domain` or `your-own-domain` (so the examples on this page are refused until
you replace them). In that case:

* Every CLI command that would contact SEC exits with code **3** before making any request, and
  prints `Configuration error: SEC_USER_AGENT is not usable: … No SEC request was made.`
* The API keeps running. `GET /api/v1/health` and `GET /api/v1/data-sources` report the SEC
  configuration as incomplete, and the web app shows **Ingestion needs configuration**.
* `reprocess` and `status` still work: they read only the database.
* Offline tests still run. They inject a test contact (`ops@finsight-tests.io`) into an
  in-memory transport that cannot reach the network.

To configure it locally, put the value in `.env` (gitignored) or export it:

```bash
export SEC_USER_AGENT='FinSight/0.2 (you@your-own-domain.org)'
```

With Docker Compose, set it in `.env` next to `docker-compose.yml`. The `api` service passes
`SEC_USER_AGENT` and the other `SEC_*` variables through, so you can run commands with
`docker compose exec api python -m app.cli sec …`.

## 2. SEC endpoints used

| Purpose | URL | Stored as `document_type` |
|---|---|---|
| Ticker → CIK → exchange map | `https://www.sec.gov/files/company_tickers_exchange.json` | `company_tickers_exchange` |
| Company profile and recent filings | `https://data.sec.gov/submissions/CIK##########.json` | `submissions` |
| Older filing pages (`--all-filing-pages`) | `https://data.sec.gov/submissions/CIK##########-submissions-###.json` | `submissions_page` |
| All XBRL facts of a company | `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | `companyfacts` |

The client (`backend/app/ingestion/sec/client.py`) applies SEC's fair-access policy:

* It sends the configured `User-Agent` on every request and never logs its value.
* It spaces requests at least `1 / SEC_MAX_REQUESTS_PER_SECOND` seconds apart (thread-safe).
* It retries **429, 5xx, timeouts and connection errors** with exponential backoff
  (1, 2, 4, 8 s, capped at 30 s) and honours `Retry-After`. A `Retry-After` longer than 120 s
  is not waited out: the request fails as rate-limited.
* It does **not** retry **403** (a rejected User-Agent or an SEC rate block) or **404**
  (no such document). Other 4xx responses are permanent errors.
* It requests only `https://data.sec.gov` and `https://www.sec.gov`, follows no redirects, and
  rejects responses over 256 MiB.
* It parses numbers as exact decimals; values are never converted to binary floats.
* Each error is a typed exception (`SecNotFoundError`, `SecAccessDeniedError`,
  `SecRateLimitedError`, `SecServerError`, `SecTransportError`, `SecInvalidResponseError`,
  `SecConfigurationError`).

## 3. Command-line interface

Run from `backend/` (or inside the `api` container) as `python -m app.cli sec <command>`.
Every command accepts `--json` for machine-readable output.

| Command | Does | Contacts SEC |
|---|---|---|
| `refresh-tickers` | Downloads the ticker map; marks tickers no longer listed as not current | yes |
| `resolve QUERY` | Looks up a name, ticker or CIK in registered companies and the stored ticker map | no |
| `ingest --cik 320193 [--ticker AAPL] [--tickers-file f.txt] [--force] [--all-filing-pages]` | Metadata, then facts when needed, then normalization and validation | yes |
| `refresh-metadata …` | Submissions only (profile, identifiers, filings) | yes |
| `refresh-facts … [--force]` | Companyfacts only, for registered companies | yes |
| `reprocess [--cik …]` | Re-normalizes stored raw facts with the current mapping. No targets means every company that has facts | no |
| `status [--cik …] [--limit N]` | Stored record counts, recent runs and one company's state | no |

`--ticker` resolves through the stored ticker map. Run `refresh-tickers` first. A ticker that
maps to several CIKs is refused; ingest by CIK instead. In a tickers file, list one ticker or CIK
per line; text after `#` is ignored.

**Exit codes:** `0` run succeeded · `1` run failed (or `resolve` found nothing) · `2` usage
error (bad CIK, unknown or ambiguous ticker, no target) · `3` configuration error
(`DATABASE_URL` or `SEC_USER_AGENT` missing or unusable) · `4` run partially succeeded.

## 4. What one company ingest does

Each company is processed in its own database transactions. A failure in one company never
rolls back another.

1. **Metadata.** Fetch submissions. Store the gzip-compressed payload with its SHA-256. Upsert
   the company (keyed on the 10-digit CIK), its tickers and exchanges, current and former names
   (`company_identifiers`), and its filings (`sec_filings`, unique per CIK and accession).
   If this step fails, the company is marked **failed** and nothing else is attempted for it.
2. **Decide whether facts are needed.** Facts are fetched when `--force` is given, they were
   never retrieved, the last ingestion did not succeed, a new 10-K/10-Q/20-F/40-F (or
   transition report) has appeared since the last retrieval, the normalization version has
   changed, or the stored facts are older than `SEC_FACTS_MAX_AGE_DAYS`. Otherwise the result is
   `up_to_date` and no companyfacts request is made.
3. **Facts.** Fetch companyfacts. If its SHA-256 equals the stored hash and the normalization
   version is unchanged, the result is `unchanged` and nothing is rewritten. Otherwise:
   * Store the payload document.
   * Upsert concepts (`xbrl_concepts`).
   * Insert every parsable fact into `sec_raw_facts`. This includes facts of concepts that no
     metric uses, units FinSight does not interpret, and the `dei` taxonomy.
   * Link each fact to its filing. When companyfacts cites an accession number that is absent
     from submissions (older filings), a filing row is created with
     `record_source = 'companyfacts'`.
   * Count facts that cannot be stored in typed form (bad dates, unparsable values, malformed
     accession numbers) as rejected, record the reason, and mark the company **partial**.
   * A 404 means SEC publishes no XBRL financial data for the CIK (for example, shell companies
     and some funds). The facts outcome is `unavailable` and the company is **partial**.
4. **Normalize** the company's mapped raw facts into `normalized_facts` and their lineage
   (`normalized_fact_sources`), then **validate** ([§6](#6-validation)).
5. **Record the outcome** on the company (`last_ingestion_status`, timestamps, `facts_sha256`,
   `normalization_version`) and on the run.

### Run status

| Run status | When |
|---|---|
| `succeeded` | Every company succeeded |
| `partial` | Some companies did not fully succeed: metadata only, facts unavailable, or rejected facts |
| `failed` | Every company failed, or the run itself failed before processing companies |

A run is never marked `succeeded` when a critical step failed. Runs still marked `running` more
than 6 hours after they started (for example, after a killed process) are closed as `failed`
when the next run starts. Each run records:

* its type (`company_ingest`, `metadata_refresh`, `facts_refresh`, `reprocess`,
  `ticker_map_refresh`);
* companies processed and failed, filings processed, raw facts retrieved and newly inserted,
  normalized facts created, records skipped, validation warnings and failures, and SEC requests
  made;
* a bounded error summary, and a per-company outcome list in `execution_metadata`.

### Idempotency

Every write is an upsert on a deterministic natural key:

* **Raw fact key:** SHA-256 of CIK, taxonomy, concept, unit, start, end, accession number and
  the canonical decimal value. SEC's mutable `frame` label is excluded from the key; it is the
  only raw field that is updated in place.
* **Normalized fact key:** CIK, metric, frequency, start, end, unit and normalization version.
* **Documents:** document type, URL and SHA-256. Identical bytes update only the retrieval time; changed bytes add a new version, and earlier versions are kept.

Re-running an ingest with `--force` therefore inserts **0** raw facts and creates **0**
normalized facts when SEC's data has not changed. The integration tests verify this.
Normalized rows of the current version that a new run no longer produces are deleted together
with their lineage. Raw facts are never deleted.

## 5. Normalization

The mapping registry is `backend/app/reference/sec_mappings.py`, version-controlled with
`MAPPING_VERSION` and `NORMALIZATION_VERSION`. Version `2026.12.2` / `sec-norm-1.1.0`
defines 27 metrics and 53 concept mappings (36 active) across the income statement, balance
sheet and cash flow statement. Phase 3 added short-term investments (`ShortTermInvestments`,
then `MarketableSecuritiesCurrent`), accounts receivable (`AccountsReceivableNetCurrent`;
`ReceivablesNetCurrent` excluded because it can include non-trade receivables) and inventory
(`InventoryNet`; `InventoryGross` excluded because it is before reserves), the inputs of the
quick ratio and inventory turnover.

**Upgrading an existing database.** A new `NORMALIZATION_VERSION` makes the next ingestion run
re-normalize each company it touches. To update every company at once without any SEC request,
run `python -m app.cli sec reprocess` after upgrading. Until then, the new metrics are absent
for companies normalized by the older version, and ratios that need them say so. Each concept mapping records its priority,
the accounting meaning of the concept, and applicability notes. Concepts reviewed and
deliberately not used (for example `LongTermDebt`, which includes the current portion) are
listed with status `excluded` and a reason. The registry is served at
`GET /api/v1/reference/sec-mappings`.

Rules (details and rationale in [FINANCIAL_METHODOLOGY.md §2](FINANCIAL_METHODOLOGY.md#2-from-sec-facts-to-statements)):

* **Periods come from each fact's own start and end dates and the company's `fiscalYearEnd`,**
  never from the filing's `fy`/`fp` labels. Durations are quarter (80–100 days), half year
  (170–200), nine months (260–290) or annual (350–380). A 52/53-week year end may fall up to 10
  days after the nominal date (16 days for quarter ends). The fiscal year is labelled by the year
  of its nominal year-end date, so a year ending 2021-01-02 for a December filer is FY2020.
* **Concept priority** is applied per exact period and unit. Alternative concepts are never
  summed.
* **Selection policy, `latest_filed`:** among facts for the same concept, period and unit, the
  most recently filed value is displayed (ties: amendment first, then highest accession). The
  first reported value and its accession are kept. `is_restated` is true when a later filing
  reported a different value.
* **Conflicts:** two different values for the same period inside **one** filing make the
  observation `invalid`, with no value displayed.
* **Derived quarters**, for additive duration metrics only (not EPS):
  * Q2 = H1 YTD − Q1
  * Q3 = 9M YTD − H1 YTD
  * Q4 = FY − 9M YTD

  Both inputs must use the same concept and start date, and the result must span a valid
  quarter. A reported discrete quarter always wins over a derived one.
* **Component derivations:** gross profit = revenue − cost of revenue (only when gross profit
  is not reported); free cash flow = operating cash flow − capital expenditures.
* **Units and currencies** are kept as reported. Values in different currencies are separate
  observations and are never converted. Facts whose unit does not match the metric's unit kind
  are not normalized and are reported.

Facts that cannot be placed in a fiscal period stay in `sec_raw_facts` and are reported as
`fact_not_normalized_<reason>` validation warnings. They are never silently dropped.

## 6. Validation

Validation results are written to `validation_results` with the run, CIK and subject type. Structural checks also record a `passed` result when nothing is found, so a clean run is distinguishable from an unchecked one.

| Check | Status when it finds something |
|---|---|
| `filing_structure`: malformed filing rows in submissions | failed |
| `ticker_cik_confirmation`: a requested ticker is not listed for the CIK | warning |
| `raw_fact_structure`: facts that cannot be stored in typed form | failed |
| `duplicate_facts`: identical facts repeated in the document (stored once) | warning |
| `duplicate_fact_conflict`: one filing reporting two values for the same period | failed |
| `unrecognized_units`: units FinSight does not interpret (stored, not normalized) | warning |
| `fact_filing_association`: facts citing filings absent from submissions (stub filing rows created; informational) | passed, with the count |
| `fact_not_normalized_*`: facts that could not be placed in a fiscal period, or had the wrong shape | warning |
| `ytd_difference_*`: a quarter that could not be derived (concepts differ, starts differ, invalid span) | warning or failed |
| `subset_exceeds_total`: current assets above total assets, or current liabilities above total liabilities | warning |
| `gross_profit_inconsistent`: reported gross profit ≠ revenue − cost of revenue by more than 0.5% of revenue | warning |
| `mixed_currency`: a metric reported in more than one currency | warning |
| `fiscal_year_end_unknown`: no fiscal year end, so nothing can be placed in a period | failed |
| `normalized_observations`: summary of valid / warning / invalid observations | warning if any warning, failed if any invalid |

Each normalized observation has one of these statuses:

* `valid`
* `warning`: restated, derived from a restated input, or failed a consistency check. The value
  is still shown.
* `invalid`: conflicting values; the value is null.

At metric level, the data-quality report adds `unavailable` (no qualifying fact) and lists
`unmapped` and `excluded` concepts with their fact counts.

## 7. API and web app

* **Companies:** `GET /api/v1/companies`, `/companies/{cik}`, `/companies/{cik}/filings`,
  `/companies/{cik}/facts`, `/companies/{cik}/facts/{fact_id}/source` (lineage to the original
  SEC facts, filings and source document) and `/companies/{cik}/data-quality`.
* **Monitoring:** `GET /api/v1/data-sources` and `GET /api/v1/pipeline/runs`.
* **Contracts:** see [API_CONTRACTS.md §3](API_CONTRACTS.md#3-phase-2-endpoints-implemented).
* **Web app:**
  * **Companies:** directory, profile, financial data availability, facts with source
    drill-down, filings, data quality.
  * **Data Sources:** retrieval health, counts, freshness, errors and run history.

  Every page shows loading, error and empty states. Nothing is shown before an ingestion run
  has produced it.

## 8. Offline fixtures and tests

`backend/tests/fixtures/sec/` holds **synthetic** documents shaped like SEC responses. The
fictional companies (CIKs `9990000001`–`9990000003`) and their values are invented to cover
edge cases:

* a September 52/53-week year, a December filer with a 53-week year ending in January, and a
  shell company with no companyfacts;
* a 10-K/A restatement, YTD-only quarters, a duplicate fact, and a conflicting value inside
  one filing;
* a pre-ASC 606 revenue concept, an excluded concept, an unmapped concept, and a non-monetary
  unit;
* a EUR value, current assets exceeding total assets, a malformed accession number, a broken
  ticker-map row, and a ticker listed only in the ticker map.

`generate_fixtures.py` regenerates them, and CI fails if the committed files differ. The tests
serve them through an in-memory HTTP transport (`tests/sec_helpers.py`) that answers 404 for any
other URL. No test can reach the network, and none needs a real contact address. Fixture data
is never loaded by production code and must not be described as SEC data.

## 9. Live verification checklist

Not yet performed. When a contact address and network access to `data.sec.gov` and
`www.sec.gov` are available:

1. Set `SEC_USER_AGENT` to the owner's contact and run `alembic upgrade head`.
2. Run `python -m app.cli sec refresh-tickers`, then
   `python -m app.cli sec ingest --cik 320193 --cik 789019`, plus a September filer, a 52/53-week
   filer, a bank and a recent restater.
3. Check the exit code, `python -m app.cli sec status`, and each company's
   `/companies/{cik}/data-quality` report. Review every `failed` validation result.
4. Run the same ingest again: expect `up_to_date`, and **0** new raw or normalized facts.
5. Compare several normalized values with the filings on EDGAR through the lineage view.

## 10. Known limitations

* Only the `us-gaap` taxonomy is mapped. `ifrs-full` facts (20-F/40-F filers) are stored but
  not normalized, and they appear as unmapped concepts.
* Companyfacts contains no dimensional (segment) facts, so segment data is out of scope.
* Total liabilities and total debt are not derived when not reported. They are `unavailable`.
* Trailing-twelve-month values and point-in-time ("as known on date") queries are not built.
* The ticker map lists current tickers only. Identifier history begins when FinSight first
  sees a value; former names come from SEC's `formerNames`.
* Ingestion runs from the CLI only. There is no scheduler, queue or API trigger in this phase.
* Every changed version of a source document is retained (compressed). There is no retention or pruning policy yet.
