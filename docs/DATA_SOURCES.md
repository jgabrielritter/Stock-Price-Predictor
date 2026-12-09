# Data Sources and Licensing

Status: **SEC EDGAR is the chosen initial source** (decided in Phase 1). It is registered in the database (`data_sources.code = 'sec_edgar'`, `enabled = false`); ingestion is built in Phase 2 and needs a real `SEC_USER_AGENT` contact first. **No paid market-data provider will be used for now**, and nothing may assume market prices are available: the market-data evaluation below is kept as input for Phase 4, not as a commitment. Terms below were checked on **2026-12-09** from provider pages and secondary sources (links at the end). Provider terms change, so **re-verify each before enabling it**, and record the check date here.

> FinSight is not a licensed redistributor of market data. Until a licensing decision is made (see [Open decisions](#open-decisions)), any market prices shown in a *shared or public* deployment must come from a source whose terms allow it.

## Summary

| Need | Primary source | Status | License posture |
|---|---|---|---|
| Company identity, filings, financial statements | **SEC EDGAR** (`data.sec.gov`) | Recommended, no key | US government public data; fair-access rules apply |
| Ticker ↔ CIK ↔ exchange map | SEC `company_tickers_exchange.json` | Recommended | As above |
| Sector / industry | SEC SIC code (from submissions) | Recommended | As above. GICS is proprietary (MSCI/S&P) and is not used. |
| Daily prices (dev) | **Tiingo EOD** *or* **Alpha Vantage** (user-supplied key) | Needs owner decision | Internal/personal use on free plans; redistribution needs a separate license |
| Daily prices (legacy/dev only) | Yahoo via `yfinance` | Dev-only adapter, off by default | Unofficial; personal use |
| Benchmark | ETF proxy (e.g. SPY) from the same price provider | — | Index levels (S&P DJI etc.) are licensed separately |
| Risk-free rate | FRED series `DTB3` (3-month T-bill) or U.S. Treasury daily rates | Recommended | Treasury and Fed rate data are public; FRED requires a free API key |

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
* At most **10 requests per second** per user, across all machines. FinSight's client caps itself well below this (default 5 req/s) with retry and backoff on `429` and `403`.
* A descriptive **`User-Agent`** that identifies the app and a contact, e.g. `FinSight/0.1 (admin@your-domain.example)`. It is configured via `SEC_USER_AGENT`, which **the owner must supply**. It is never hardcoded or committed.
* Prefer the bulk archives for initial loads of many companies.

**XBRL pitfalls the pipeline must handle** (details in [FINANCIAL_METHODOLOGY.md §2](FINANCIAL_METHODOLOGY.md#2-from-sec-facts-to-statements)):
* `fy`/`fp` describe the **filing**, not the fact. A 10-K for FY2024 also reports FY2023 and FY2022 values, so derive periods from `start`/`end`.
* The same fact appears in multiple filings, possibly restated. Keep all of them, select by policy, and flag restatements.
* There is no reported Q4. Q4 = FY − 9-month YTD, and only when both come from compatible filings.
* 10-Q cash-flow values are **year-to-date**, so discrete quarters must be differenced.
* Concept names vary by company and era (e.g. `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, pre-ASC 606 `SalesRevenueNet`). This is handled by the prioritized `concept_mapping` table.
* Foreign private issuers (20-F/40-F) report in `ifrs-full`, often in non-USD currencies. Phase 2 scope is **us-gaap, USD filers**. Others display as "not yet supported", not as half-mapped data.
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

## 3. Benchmarks and risk-free rate

* **Benchmark:** use a liquid ETF (SPY for US large-cap) as a total-return proxy via adjusted close, from the same price provider. Index levels themselves are licensed by index providers. ETF expense ratios make the proxy slightly understate the index; this is documented in the UI.
* **Risk-free rate:** FRED `DTB3` (3-month Treasury bill, secondary market, percent, daily). It needs a free FRED API key (`FRED_API_KEY`). Alternative: the U.S. Treasury daily Treasury bill rates (no key). Attribution: "Source: Board of Governors of the Federal Reserve System via FRED".

## 4. Data integrity checks (Phase 2)

| Check | Applies to | Severity |
|---|---|---|
| Duplicate fact with **different value** for same concept/period/unit across filings | facts | warning (restatement) or error (same filing) |
| Balance sheet identity: assets ≈ liabilities + equity (tolerance 0.5%) | normalized | warning |
| Gross profit ≈ revenue − cost of revenue, when all are reported | normalized | warning |
| Period sanity: end > start; quarterly duration 80–100 days; annual 350–380 | facts | error → excluded |
| Unit / currency consistent within a company's line item | normalized | error → `conflict` status |
| Price ≤ 0, high < low, close outside [low, high] | prices | error → excluded |
| Daily return magnitude > 50% without a split record | prices | warning |
| Missing trading days vs exchange calendar | prices | info |
| Staleness: latest price older than 3 trading days; latest filing older than expected cadence + 45 days | freshness | warning |

Results go to `validation_result` and are surfaced on the **Data Sources** page and as badges next to affected values.

## Open decisions

1. **Price provider for development:** Tiingo (recommended) or Alpha Vantage. Owner must create the account and key; the key is stored only in the environment.
2. **Deployment visibility:** private (owner only), or a public portfolio demo. A public demo needs a provider license that permits display, or must restrict itself to SEC-derived fundamentals.
3. **SEC contact string** for `SEC_USER_AGENT`.
4. **Network access** for cloud development sessions: `data.sec.gov`, `www.sec.gov`, the chosen price provider's API host, and `api.stlouisfed.org` are currently **blocked** in the audit environment.

## Sources consulted (2026-12-09)
* SEC — [Accessing EDGAR Data](https://www.sec.gov/os/accessing-edgar-data); [EDGAR API documentation](https://www.sec.gov/edgar/sec-api-documentation); [Developer resources](https://www.sec.gov/developer); [Rate control limits announcement](https://www.sec.gov/filergroup/announcements-old/new-rate-control-limits)
* Alpha Vantage — [Support / free key](https://www.alphavantage.co/support/); [Premium](https://www.alphavantage.co/premium); secondary: [Airbyte connector docs](https://docs.airbyte.com/integrations/sources/alpha-vantage), [Macroption](https://www.macroption.com/alpha-vantage-api-limits/)
* Tiingo — [IEX/EOD product page](https://api.tiingo.com/products/iex-api); [Documentation](https://api.tiingo.com/documentation); [Developer appendix](https://www.tiingo.com/documentation/appendix/developers)
* yfinance — [Project README](https://raw.githubusercontent.com/ranaroussi/yfinance/main/README.md); [PyPI](https://pypi.org/project/yfinance/0.2.49)
