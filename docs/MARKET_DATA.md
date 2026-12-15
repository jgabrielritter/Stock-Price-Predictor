# Market Data

How FinSight gets daily prices (Phase 4) and reference rates (Phase 5), how it checks them, and what it refuses to do.

FinSight has **no paid price provider** and assumes no prices exist. A price appears only after you import it (a CSV file you supply) or after you configure your own Tiingo key and run a refresh. Every stored price keeps its source. Prices you supply are labelled **user-provided** everywhere they are shown, because FinSight cannot verify them.

## 1. Sources

| Code | Source | State | Label in the UI |
|---|---|---|---|
| `price_csv_import` | A CSV file you supply | Works with no configuration | "User-provided", in amber |
| `tiingo` | Tiingo end-of-day prices | Off until you set `MARKET_DATA_PROVIDER=tiingo` and `TIINGO_API_KEY` | "Tiingo End-of-Day Prices" |
| `demo_synthetic` | Prices FinSight invents for the demo's `DEMO-*` securities (Phase 8) | Written only by `python -m app.cli demo seed` | "Synthetic, not market data" |

The first two are rows in `data_sources`, registered by migration `0003`, with their licence summary, attribution and `redistribution_allowed = false` in `configuration`. Neither licence lets FinSight redistribute prices. Exports (Phase 7) and public pages (Phase 8) apply one rule: raw Tiingo prices are withheld, and your own CSV imports are included, labelled user-provided ([REPORTS.md §3](REPORTS.md#3-export-gating)). `demo_synthetic` (migration `0007`) is marked `synthetic` and redistributable: the prices are invented, are never attached to a real ticker, and are described in [ARCHITECTURE.md §17.2](ARCHITECTURE.md#172-demo-environment).

Every source implements the `MarketDataProvider` protocol (`backend/app/market_data/provider.py`): a `source_code` and `daily_prices(symbol, start, end) -> PriceFrame`. The pipeline, validation and storage don't depend on which provider is used.

**One source per security for valuation.** A security may have prices from both sources. Holdings and returns use one source for the whole period: the one with the most recent price date, with ties going to the lower source id. The chosen source is shown next to every valued holding. FinSight never blends sources within one series.

## 2. CSV import

```bash
cd backend
uv run python -m app.cli prices import-csv --symbol SPY --currency USD --file ~/prices/spy.csv \
  --security-type etf --name "SPDR S&P 500 ETF Trust"
```

The same import is in the UI: **Portfolios → Prices → Import prices** (file picker or paste), and through `POST /api/v1/prices/imports`.

Format: a header row is required. Column names are case-insensitive, spaces and hyphens count as underscores, and the order is free.

```
date,open,high,low,close,adj_close,volume,dividend,split_ratio
2024-01-02,187.15,188.44,183.89,185.64,184.94,82488700,,
```

* `date` (`YYYY-MM-DD`) and `close` are required. All other columns are optional. An empty cell means "not supplied", never zero.
* `adj_close` also accepts `adjclose` and `adjusted_close`. It is stored only if your file has it, because FinSight does not compute adjustments.
* Numbers are plain decimals: no thousands separators, currency symbols, exponents, `NaN` or `Infinity`. `volume` is a whole number.
* `dividend` is cash per share, with its ex-date on that row. `split_ratio` is new shares per old share: 2 for a 2-for-1 split, 0.5 for a 1-for-2 reverse split. Both become `corporate_actions` rows.
* **The currency is never guessed.** `--currency` (or the UI field) is required. A symbol already stored with a different currency is refused.
* Limits: 5 MiB and 50,000 rows per file.

**The whole file is rejected, with every problem and its line number, if it has:** unknown or duplicate columns, a missing required column, a duplicate date, a malformed value, or a row with the wrong number of cells. Nothing is silently dropped. Values that parse but are impossible, such as a negative price, are a different case: validation excludes those rows (§4).

Re-importing a date from the same source replaces that row (a corrected file). Rows from other sources are never touched. Each import records the file name (without its path), size and SHA-256 in the run's parameters.

## 3. Tiingo

Off by default. To turn it on, the project owner:

1. Creates a key in **their own** Tiingo account and reads Tiingo's terms. The free tier is for personal or internal use; FinSight shows the attribution "Source: Tiingo" and never redistributes prices.
2. Sets both variables in the environment (or `.env`). FinSight never asks for a key in the UI or stores one in the database.
   ```
   MARKET_DATA_PROVIDER=tiingo
   TIINGO_API_KEY=<your key>
   ```
3. Makes sure `api.tiingo.com` is reachable from where the CLI runs.
4. Runs a refresh:
   ```bash
   uv run python -m app.cli prices refresh --symbol SPY --start 2024-01-01
   uv run python -m app.cli prices status
   ```

How the adapter behaves (`backend/app/market_data/tiingo.py`):

* No client can be built without both settings. Without them, `prices refresh` exits with code 3 and names the missing variable. The `tiingo` row on **Data sources** says what is missing, and the CSV import keeps working.
* The key is sent only in the `Authorization: Token …` header to `api.tiingo.com`. It is never logged, put in a URL, written to the database or included in an error message. Redirects are not followed.
* It reads `GET /tiingo/daily/{ticker}` (metadata) and `GET /tiingo/daily/{ticker}/prices`. JSON numbers are parsed straight to `Decimal`.
* Only tickers Tiingo lists on a U.S. exchange are accepted (prices in USD). Anything else is refused rather than given a guessed currency.
* 429, 5xx, timeouts and connection failures are retried `TIINGO_MAX_RETRIES` times (default 2), with backoff and `Retry-After` honoured up to 60 s. 401, 403 and 404 are not retried. Each failure is a typed error and fails the run; a failed request never leaves an empty result behind as if it were data.
* A refresh re-fetches the whole stored range, so a re-adjusted `adj_close` replaces every stored day.

**Verification status: Tiingo has not been called live.** `api.tiingo.com` is blocked in the development environment and no key is configured. The adapter is tested only against a fake transport serving SYNTHETIC responses (`backend/tests/unit/test_tiingo.py`, `backend/tests/integration/test_price_pipeline.py`). Before relying on it, run the refresh above for one liquid ETF and compare a few closes with Tiingo's own website.

## 4. Price checks

Every import or refresh runs these checks (`backend/app/market_data/validation.py`). Results go to `validation_results` with `security_id` set, and appear on **Data sources** and in the run detail.

| Check | Result | Effect |
|---|---|---|
| price ≤ 0; high < low; open or close outside [low, high]; dividend or split ratio ≤ 0 | failed (`price_row_rejected`) | Row excluded, never stored; the reasons are recorded |
| close-to-close move above 50% with no split recorded that day | warning (`large_daily_move`) | Row stored with `validation_status = 'warning'` |
| more than 3 consecutive weekdays without a price | warning (`price_gap`) | Reported only; nothing is filled in |
| latest price more than 3 weekdays before the run date | warning (`stale_latest_price`) | Reported only |
| none of the above | passed (`price_checks`) | |

Weekdays stand in for an exchange calendar, which FinSight does not have. A one-day market holiday is counted but not warned about.

Holdings flag a price more than **7 days** older than the valuation date as stale. That's a separate, display-side rule (see [FINANCIAL_METHODOLOGY.md §4](FINANCIAL_METHODOLOGY.md#4-portfolio-accounting)).

## 5. Runs and exit codes

Every import and refresh is an `ingestion_runs` row (`run_type` `price_import` or `price_refresh`) for its source:

* `succeeded`: every row passed the hard checks (warnings allowed).
* `partial`: some rows were excluded; the rest were stored.
* `failed`: the provider failed, every row was excluded, or storing failed.

A run left `running` for more than 2 hours (a killed process) is closed as `failed` the next time a price run starts.

| Exit code | Meaning |
|---|---|
| 0 | Every run succeeded |
| 1 | Every run failed, or the file was rejected |
| 2 | Usage error |
| 3 | Configuration missing (`MARKET_DATA_PROVIDER` / `TIINGO_API_KEY`), or a currency conflict |
| 4 | Mixed or partial results |

## 6. Tests and fixtures

No test contacts a price or rate provider. Test prices are **SYNTHETIC**: the symbols start with `SYNTH` (`SYNTH-A`, `SYNTH-IDX`, `SYNTH-MKT`), or are the tickers of the synthetic SEC fixture companies (`FXDV`, `FXIN`), and every value is invented (`backend/tests/price_helpers.py`). Test rates are invented too, under the series code `SYNTHRF` or a synthetic `DTB3` (`backend/tests/rate_helpers.py`). The seeded end-to-end stack imports such series through the real CSV pipelines (`backend/tests/e2e_seed.py`). They are labelled user-provided in the UI, exactly as your own files would be. They are not market data.

## 7. Reference rates

Sharpe ratios and beta subtract a daily risk-free rate derived from the 3-month Treasury bill secondary-market rate, FRED series **DTB3** (percent per year). FinSight assumes no rate: until stored rates cover every date of a window, Sharpe and beta say "unavailable: no risk-free rate for this window" ([FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics)).

| Code | Source | State | Label in the UI |
|---|---|---|---|
| `rate_csv_import` | A CSV file you supply | Works with no configuration | "User-provided", in amber |
| `fred` | FRED, Federal Reserve Bank of St. Louis | Off until you set `FRED_API_KEY` | "Source: Board of Governors of the Federal Reserve System via FRED" |

Both are rows in `data_sources` (migration `0004`, `source_type = 'reference_rates'`, `redistribution_allowed = false`). Observations are stored in `reference_rate_observations`, one row per series, date and source ([DATA_DICTIONARY.md](DATA_DICTIONARY.md#reference_rate_observations)). When both sources hold DTB3, risk analytics read one: the source with the most recent observation (ties go to the earlier-registered source). The **Risk analytics** page lists every stored series and marks the one in use.

### 7.1 CSV import

From the Risk analytics page (paste or choose a file) or the CLI:

```bash
uv run python -m app.cli rates import-csv --file dtb3.csv --series DTB3
```

The file needs a date column (`date` or `observation_date`, `YYYY-MM-DD`) and one value column (`value`, `rate`, `value_percent`, or the series code itself, so a CSV downloaded from the FRED website imports as is). Values are percent per year: `5.24` means 5.24%. An empty cell or `.` means no value that day; it is counted, not stored and never read as zero. A malformed file is rejected whole, with every problem and its line number, and nothing is stored. Re-importing a date replaces its value for that source; the run counts new, changed and unchanged rows.

### 7.2 FRED

Off by default. To turn it on, the project owner:

1. Requests a free API key in **their own** FRED account and reads FRED's terms of use.
2. Sets it in the environment (or `.env`); FinSight never asks for a key in the UI or stores one in the database:
   ```
   FRED_API_KEY=<your 32-character key>
   ```
3. Makes sure `api.stlouisfed.org` is reachable from where the CLI runs.
4. Runs a refresh:
   ```bash
   uv run python -m app.cli rates refresh --series DTB3 --start 2019-01-01
   uv run python -m app.cli rates status
   ```
   Without `--start`, a refresh starts at the earliest stored date, or about five years back.

How the adapter behaves (`backend/app/reference_rates/fred.py`):

* No client can be built without a well-formed key (32 lowercase letters and digits). Without one, `rates refresh` exits with code 3 and says what is wrong; the `fred` row on **Data sources** says the same, and the CSV import keeps working.
* It reads `GET /fred/series/observations` on `api.stlouisfed.org`. FRED takes the key only as the `api_key` query parameter, so FinSight installs a log filter that redacts it from HTTP client log lines; it is never written to the database or included in an error message, and FRED's own error text is never echoed. Redirects are not followed.
* FRED's `.` (no value) becomes a missing value, as in the CSV import. A response with the same date twice is refused.
* 429, 5xx, timeouts and connection failures are retried `FRED_MAX_RETRIES` times (default 2) with backoff. 400 (unknown series or unregistered key), 401, 403 and 404 are not retried. Each failure fails the run.

**Verification status: FRED has not been called live.** No key is configured and `api.stlouisfed.org` is not reachable from the development environment. The adapter is tested only against a fake transport serving SYNTHETIC responses (`backend/tests/unit/test_fred.py`, `backend/tests/integration/test_rate_pipeline.py`). Before relying on it, refresh DTB3 for a recent month and compare a few values with the series page on the FRED website.

### 7.3 Rate checks

Every import or refresh runs these checks (`backend/app/reference_rates/validation.py`); results go to `validation_results` and appear in the run detail.

| Check | Result | Effect |
|---|---|---|
| value outside −5% to 30%, or a future date | failed (`rate_row_rejected`) | Row excluded, never stored |
| change of more than 1 percentage point from the previous observation | warning (`rate_large_change`) | Row stored with `validation_status = 'warning'` |
| more than 5 consecutive weekdays without a value | warning (`rate_gap`) | Reported only; nothing is filled in |
| latest value more than 5 weekdays before the run date | warning (`stale_latest_rate`) | Reported only |
| none of the above | passed (`rate_checks`) | |

Runs are `ingestion_runs` rows with `run_type` `rate_import` or `rate_refresh`. Statuses, the two-hour abandoned-run rule and the exit codes are the same as for prices (§5); exit code 3 means `FRED_API_KEY` is missing or malformed.
