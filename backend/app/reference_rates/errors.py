"""Typed reference-rate errors. Provider HTTP failures reuse the market-data error types."""

from __future__ import annotations

from app.market_data.errors import MarketDataError


class RateFileError(MarketDataError):
    """A rate CSV file is malformed. Nothing from the file is stored."""

    def __init__(self, problems: list[str]) -> None:
        shown = problems[:20]
        more = len(problems) - len(shown)
        summary = "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
        super().__init__(f"The rate file was rejected: {summary}")
        self.problems = problems
