# Data Sources and Licensing

Status: **SEC EDGAR is the chosen initial source** (decided in Phase 1). It is registered in the database (`data_sources.code = 'sec_edgar'`, enabled by migration `0002`). The Phase 2 ingestion pipeline is built and tested offline against synthetic SEC-format fixtures. **It has not yet been run against the live SEC**: it needs the owner's `SEC_USER_AGENT` contact and network access to the SEC hosts, and the client refuses to make any request without that contact ([SEC_INGESTION.md](SEC_INGESTION.md)). **No paid market-data provider will be used for now**, and nothing may assume market prices are available. Phase 4 implemented two price sources (decided 2026-12-14): a **CSV import of prices you supply**, labelled user-provided, and a **Tiingo** adapter that stays off until you configure your own key. Tiingo has **not** been called live. Phase 5 added the risk-free rate the same way (decided 2026-12-14): a **CSV import of rates you supply**, labelled user-provided, and a **FRED** adapter that stays off until you set your own `FRED_API_KEY`. FRED has **not** been called live either. Details: [MARKET_DATA.md](MARKET_DATA.md). Terms below were checked on **2026-12-09** from provider pages and secondary sources (links at the end). Provider terms change, so **re-verify each before enabling it**, and record the check date here.

> FinSight is not a licensed redistributor of market data. Until a licensing decision is made (see [Open decisions](#open-decisions)), any market prices shown in a *shared or public* deployment must come from a source whose terms allow it.

## Summary

| Need | Primary source | Status | License posture |
|---|---|---|---|
| Company identity, filings, financial statements | **SEC EDGAR** (`data.sec.gov`) | Recommended, no key | US government public data; fair-access rules apply |
| Ticker ↔ CIK ↔ exchange map | SEC `company_tickers_exchange.json` | Recommended | As above |
| Sector / industry | SEC SIC code (from submissions) | Recommended | As above. GICS is proprietary (MSCI/S&P) and is not used. |
| Daily prices | **Your own CSV file** (`price_csv_import`) | Implemented (Phase 4); labelled user-provided, unverified | Whatever terms apply to where you got the file |
| Daily prices | **Tiingo EOD** (`tiingo`, your own key) | Implemented (Phase 4), off until configured; not verified live | Internal/personal use on free plans; redistribution needs a separate license |
| Daily prices (alternative) | Alpha Vantage | Not implemented | As Tiingo |
| Daily prices (the removed legacy script only) | Yahoo via `yfinance` | Not implemented, by decision | Unofficial; personal use |
| Benchmark | ETF proxy (e.g. SPY), its prices imported or refreshed like any security | Implemented (Phase 4) | Index levels (S&P DJI etc.) are licensed separately |
| Risk-free rate | **Your own CSV file** (`rate_csv_import`), e.g. DTB3 downloaded from the FRED website | Implemented (Phase 5); labelled user-provided, unverified | Whatever terms apply to where you got the file |
| Risk-free rate | **FRED** series `DTB3` (`fred`, your own key) | Implemented (Phase 5), off until configured; not verified live | Fed rate data are public; FRED requires a free API key and its terms of use; attribution shown |

## 1. SEC EDGAR

**Endpoints** (JSON):

| Purpose | URL |
|---|---|
| Ticker/CIK/exchange list | `https://www.sec.gov/files/company_tickers_exchange.json` |
| Company submissions (profile, SIC, fiscal year end, filing index) | `https://data.sec.gov/submissions/CIK##########.json` |
| All XBRL facts for a company | `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` |
| One concept for a company | `https://data.sec.gov/api/xbrl/companyconcept/CIK##########/{taxonomy}/{concept}.json` |
| One concept across companies for a period | `https://data.sec.gov/api/xbrl/frames/{taxonomy}/{concept}/{unit}/{CY####[Q#][I]}.json` |
| Nightly bulk archives | `companyfacts.zip`, `submissions.zip` (EDGAR bulk data) |

`##########` is the 10-digit, zero-padded CIK.

**Fair-access requirements** (the client enforces them; they are not optional):
* At most **10 requests per second** per user, across all machines. FinSight's client spaces its requests (default 5 req/s; settings above 10 are rejected), retries `429`, `5xx`, timeouts and connection errors with exponential backoff, and honours `Retry-After` up to 120 s. It does **not** retry `403`: a 403 usually means the User-Agent was rejected or the SEC has blocked the client, and hammering it would make that worse.
* A descriptive **`User-Agent`** that identifies the app and a contact, e.g. `FinSight/0.1 (admin@your-domain.example)`. It is configured via `SEC_USER_AGENT`, which **the owner must supply**. It is never hardcoded, committed or logged. When it is missing or still the placeholder, the CLI exits with code 3 before any request.
* Prefer the bulk archives for initial loads of many companies. (Phase 2 uses the per-company endpoints only; bulk loading is not built.)
* The client requests only `data.sec.gov` and `www.sec.gov` and follows no redirects. The `companyconcept` and `frames` endpoints are not used.

**XBRL pitfalls the pipeline must handle** (details in [FINANCIAL_METHODOLOGY.md §2](FINANCIAL_METHODOLOGY.md#2-from-sec-facts-to-statements)):
* `fy`/`fp` describe the **filing**, not the fact. A 10-K for FY2024 also reports FY2023 and FY2022 values, so derive periods from `start`/`end`.
* The same fact appears in multiple filings, possibly restated. Keep all of them, select by policy, and flag restatements.
* There is no reported Q4. Q4 = FY − 9-month YTD, and only when both come from compatible filings.
* 10-Q cash-flow values are **year-to-date**, so discrete quarters must be differenced.
* Concept names vary by company and era (e.g. `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, pre-ASC 606 `SalesRevenueNet`). This is handled by the prioritized mapping registry, `backend/app/reference/sec_mappings.py`.
* Foreign private issuers (20-F/40-F) report in `ifrs-full`, often in non-USD currencies. Phase 2 maps **us-gaap** only. `ifrs-full` facts are stored unaltered but not normalized, and the data-quality report lists them as unmapped concepts. Non-USD values in us-gaap are kept in their own currency, never converted, and flagged `mixed_currency`.
* Not every company reports every concept (banks have no "current assets"). The value is unavailable, not zero.

**Attribution:** "Source: U.S. Securities and Exchange Commission, EDGAR", with the filing accession number linked on drill-down.

## 2. Market prices

### Requirements for any provider adapter
`MarketDataProvider` is a Python protocol with `daily_prices(symbol, start, end) -> PriceFrame`. Each adapter must return:

* unadjusted OHLCV and adjusted close (stating its adjustment basis),
* currency and exchange,
* splits and dividends if available.

It must also surface rate-limit and authorization failures as typed errors; they must never become empty frames.

### Candidates

| Provider | Free-tier limits (as published, 2026-12) | License notes | Assessment |
|---|---|---|---|
| **Tiingo** | 50 requests/hour, 1,000/day, 1 GB/month bandwidth | Plans are licensed for **internal use only**. Redistributing data to users who lack their own Tiingo account requires a redistribution license (contact sales). | Good fit for development and a private deployment. EOD history is deep, and adjusted prices with splits/dividends are included. |
| **Alpha Vantage** | 25 requests/day on the free key; premium plans remove the daily cap | Sources conflict on whether `TIME_SERIES_DAILY_ADJUSTED` is free or premium-only; **test with a key**. | Workable for a handful of tickers; 25/day is tight for comparisons and benchmarks. |
| **Yahoo (yfinance)** | Unpublished; throttled at Yahoo's discretion | yfinance states it is not affiliated with Yahoo, is for research/education, and that Yahoo's API is meant for personal use. | **Dev-only adapter, disabled by default.** Never the source for a public deployment or exports. |

**Recommendation:** implement the protocol with a **Tiingo** adapter first (the higher free quota fits multi-company work), keep Alpha Vantage as the second adapter, and make yfinance an opt-in dev adapter (`MARKET_DATA_PROVIDER=yfinance_dev`) that prints a licensing warning on start. Store `data_source_id` on every price row so mixed sources are never silently blended.

### Display and export gating
`data_source.redistribution_allowed = false` means raw prices may be **charted for the logged-in user** but are excluded from CSV/Excel/PDF exports and from any public demo. Derived analytics (returns, volatility) are shown with attribution. Whether that is permissible depends on the chosen provider's terms; confirm with the provider before a public launch.

As implemented in Phase 7 ([REPORTS.md §3](REPORTS.md#3-export-gating)): exports include raw values from SEC EDGAR and from the owner's own CSV imports (`user_provided`, labelled unverified), and withhold raw values from Tiingo, FRED and any source missing from the registry, with a note in the cell and a notice at the top of the report. Derived figures are included, with the source's attribution in the Sources appendix.

## 3. Benchmarks and risk-free rate

* **Benchmark:** use a liquid ETF (SPY for US large-cap) as a total-return proxy via adjusted close, from the same price provider. Index levels themselves are licensed by index providers. ETF expense ratios make the proxy slightly understate the index; this is documented in the UI.
* **Risk-free rate:** FRED `DTB3` (3-month Treasury bill, secondary market, percent, daily). Implemented in Phase 5 as two sources: a CSV file you supply (labelled user-provided), and the FRED API with your own free key (`FRED_API_KEY`, kept only in the environment). Attribution: "Source: Board of Governors of the Federal Reserve System via FRED". Without stored rates covering a window, Sharpe ratio and beta are reported as unavailable; no rate is ever assumed. Alternative not implemented: the U.S. Treasury daily Treasury bill rates (no key). Details: [MARKET_DATA.md §7](MARKET_DATA.md#7-reference-rates).

## 4. Data integrity checks

### SEC filings (implemented in Phase 2)

The full list of checks, with the status each produces, is in [SEC_INGESTION.md §6](SEC_INGESTION.md#6-validation). Compared with the Phase 0 plan:

| Planned check | As implemented |
|---|---|
| Duplicate fact with a different value | Across filings: the latest filing is selected and the value is marked restated (`warning`). Within one filing: `duplicate_fact_conflict`, `failed`; the observation is `invalid` with a null value. |
| Gross profit ≈ revenue − cost of revenue | `gross_profit_inconsistent`, `warning`, tolerance 0.5% of revenue |
| Period sanity | Facts whose dates do not form a quarter, half, nine-month or annual span aligned to the fiscal year end stay in `sec_raw_facts`, are not normalized, and are reported as `fact_not_normalized_*` warnings |
| Unit / currency consistency | Units that do not match a metric's unit kind are not normalized; more than one currency for a metric gives `mixed_currency`, `warning` |
| Staleness | Facts older than `SEC_FACTS_MAX_AGE_DAYS` (default 7) are reported stale on the Data Sources page and company profiles; incremental runs re-fetch them |
| Balance sheet identity: assets ≈ liabilities + equity | **Not implemented.** Many filers do not report total liabilities, and FinSight does not derive it. A weaker check (`subset_exceeds_total`: current assets > total assets, current liabilities > total liabilities) is implemented. |

Results go to `validation_results`, keyed by run and CIK, and are shown on the company data-quality panel and the Data Sources page.

### Market prices (implemented in Phase 4)

| Check | Severity |
|---|---|
| Price ≤ 0, high < low, open or close outside [low, high], dividend or split ratio ≤ 0 | failed → row excluded |
| Close-to-close move above 50% without a split that day | warning, row stored and flagged |
| More than 3 consecutive weekdays without a price (no exchange calendar yet) | warning, nothing filled in |
| Latest price more than 3 weekdays before the run | warning |

Results go to `validation_results` with `security_id` set ([MARKET_DATA.md §4](MARKET_DATA.md#4-price-checks)).

### Reference rates (implemented in Phase 5)

| Check | Severity |
|---|---|
| Value outside −5% to 30%, or a future date | failed → row excluded |
| Change of more than 1 percentage point from the previous observation | warning, row stored and flagged |
| More than 5 consecutive weekdays without a value | warning, nothing filled in |
| Latest value more than 5 weekdays before the run | warning |

Results go to `validation_results` ([MARKET_DATA.md §7.3](MARKET_DATA.md#73-rate-checks)).

## Open decisions

1. ~~Price provider for development~~ — decided in Phase 4: CSV import plus Tiingo with your own key, kept only in the environment ([MARKET_DATA.md §3](MARKET_DATA.md#3-tiingo)). Live Tiingo verification is still pending.
2. **Deployment visibility:** private (owner only), or a public portfolio demo. A public demo needs a provider license that permits display, or must restrict itself to SEC-derived fundamentals.
3. **SEC contact string** for `SEC_USER_AGENT`. Still open: it blocks the first live ingestion. Format and setup: [SEC_INGESTION.md §1](SEC_INGESTION.md#1-configuration).
4. **Network access** for cloud development sessions: `data.sec.gov`, `www.sec.gov`, the chosen price provider's API host, and `api.stlouisfed.org` are **blocked** in the cloud development environment (still true during Phases 4 and 5; `api.tiingo.com` is blocked too). Live SEC verification needs an environment that allows the two SEC hosts.

## Sources consulted (2026-12-09)
* SEC — [Accessing EDGAR Data](https://www.sec.gov/os/accessing-edgar-data); [EDGAR API documentation](https://www.sec.gov/edgar/sec-api-documentation); [Developer resources](https://www.sec.gov/developer); [Rate control limits announcement](https://www.sec.gov/filergroup/announcements-old/new-rate-control-limits)
* Alpha Vantage — [Support / free key](https://www.alphavantage.co/support/); [Premium](https://www.alphavantage.co/premium); secondary: [Airbyte connector docs](https://docs.airbyte.com/integrations/sources/alpha-vantage), [Macroption](https://www.macroption.com/alpha-vantage-api-limits/)
* Tiingo — [IEX/EOD product page](https://api.tiingo.com/products/iex-api); [Documentation](https://api.tiingo.com/documentation); [Developer appendix](https://www.tiingo.com/documentation/appendix/developers)
* yfinance — [Project README](https://raw.githubusercontent.com/ranaroussi/yfinance/main/README.md); [PyPI](https://pypi.org/project/yfinance/0.2.49)
