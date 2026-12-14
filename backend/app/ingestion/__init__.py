"""Data ingestion jobs.

IMPLEMENTED_INGESTION lists data-source codes with a working ingestion job. The data-sources
API reports "not_implemented" for any registered source not in this set, so the UI never
implies that data can be collected when it cannot. Phase 2 adds SEC EDGAR (``ingestion/sec``);
Phase 4 adds the price sources (``app/market_data``).
"""

IMPLEMENTED_INGESTION: frozenset[str] = frozenset({"sec_edgar", "price_csv_import", "tiingo"})
