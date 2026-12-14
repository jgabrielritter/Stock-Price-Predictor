"""Market data: price providers, validation and the run-tracked import pipeline (Phase 4).

Providers implement ``MarketDataProvider`` (``provider.py``). Two exist:

* ``csv_prices``: prices the owner supplies as a CSV file (data source ``price_csv_import``).
* ``tiingo``: Tiingo end-of-day prices (data source ``tiingo``). Refuses to run until
  ``MARKET_DATA_PROVIDER=tiingo`` and ``TIINGO_API_KEY`` are set.

Nothing in FinSight assumes prices exist: every reader handles a security with no prices.
"""
