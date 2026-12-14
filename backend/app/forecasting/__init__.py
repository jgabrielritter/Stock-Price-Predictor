"""Forecasting (docs/FINANCIAL_METHODOLOGY.md §6). Pure Python, no numerical libraries.

* ``linear``: a small dense solver and ridge regression with training-only standardization.
* ``levels``: quarterly level forecasters for company fundamentals (seasonal naive baselines,
  additive Holt-Winters, ridge on seasonal-difference lags).
* ``returns``: H-day log-return forecasters for securities (zero return, historical mean,
  ridge on trailing-return features).
* ``evaluation``: walk-forward backtests, error metrics, the baseline verdict and empirical
  intervals.
* ``scenarios``: user-stated growth assumptions applied to a base path, and one-way
  sensitivity.

Nothing here reads the database; the service layer supplies point-in-time inputs.
"""
