# Market Data

How FinSight gets daily prices, how it checks them, and what it refuses to do. Phase 4.

FinSight has **no paid price provider** and assumes no prices exist. A price appears only after you import it (a CSV file you supply) or after you configure your own Tiingo key and run a refresh. Every stored price keeps its source. Prices you supply are labelled **user-provided** everywhere they are shown, because FinSight cannot verify them.

## 1. Sources

| Code | Source | State | Label in the UI |
|---|---|---|---|
| `price_csv_import` | A CSV file you supply | Works with no configuration | "User-provided", in amber |
| `tiingo` | Tiingo end-of-day prices | Off until you set `MARKET_DATA_PROVIDER=tiingo` and `TIINGO_API_KEY` | "Tiingo End-of-Day Prices" |

Both are rows in `data_sources`, registered by migration `0003`, with their licence summary, attribution and `redistribution_allowed = false` in `configuration`. Neither licence lets FinSight redistribute prices. Phase 7 exports will be gated on that flag.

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

No test contacts a price provider. Test prices are **SYNTHETIC**: the symbols start with `SYNTH` (`SYNTH-A`, `SYNTH-IDX`) and every value is invented (`backend/tests/price_helpers.py`). The seeded end-to-end stack imports two such series through the real CSV pipeline (`backend/tests/e2e_seed.py`). Those prices are labelled user-provided in the UI, exactly as your own files would be. They are not market data.
