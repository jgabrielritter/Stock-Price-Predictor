# SEC fixtures (SYNTHETIC)

Every JSON file in this directory is **synthetic test data**. The file names start with
`SYNTHETIC_` and each document carries a top-level `_fixture` notice.

* The JSON **structure** follows the official SEC EDGAR responses
  (<https://www.sec.gov/edgar/sec-api-documentation>): `submissions/CIK##########.json`,
  `api/xbrl/companyfacts/CIK##########.json` and `files/company_tickers_exchange.json`.
* The companies, CIKs (`999000000x`), tickers, accession numbers and amounts are **invented**.
  They are not copies of real SEC responses, were not retrieved from SEC, and must never be
  presented as company data or as evidence of a live SEC ingestion.
* They are only read by the test suite, through an in-memory HTTP transport
  (`tests/sec_helpers.py`). Production code has no path that loads them.

Regenerate them with `uv run python tests/fixtures/sec/generate_fixtures.py` (from `backend/`).
The generator documents which edge case each fact exercises.

| File | Scenario |
|---|---|
| `SYNTHETIC_*_CIK9990000001.json` | September 52/53-week fiscal year; quarterly and year-to-date facts; Q4 and Q2/Q3 derivation; 10-K/A restatement; comparative periods; an exact duplicate; unmapped, excluded and non-standard-unit concepts; an older filing absent from submissions |
| `SYNTHETIC_*_CIK9990000002.json` | December fiscal year ending 2021-01-02; pre-ASC 606 concept; conflicting values in one filing; a EUR fact; current assets above total assets; one structurally invalid fact |
| `SYNTHETIC_*_CIK9990000004.json` | Forecasting: 28 quarters (2018–2024) of seasonal revenue and net income on a December fiscal year; 10-Qs with year-to-date facts and 10-Ks with only annual figures (so Q4 is derived); a net loss quarter; the FY2022 10-K restates FY2021 revenue by +6,000,000, so derived FY2021 Q4 changes after it was first filed (point-in-time backtests) |
| `SYNTHETIC_submissions_CIK9990000003.json` | Company with no companyfacts (the test transport answers 404) |
| `SYNTHETIC_company_tickers_exchange.json` | Ticker map, including a ticker not confirmed by submissions and one malformed row |
