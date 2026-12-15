"""The demo price generator: deterministic, weekdays only, never in the future, never real."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.demo.synthetic import (
    BENCHMARK,
    SECURITIES,
    SOURCE_CODE,
    TRADING_DAYS,
    DemoPriceProvider,
    default_end,
    generate,
    weekdays_ending,
)

END = date(2026, 12, 11)  # a Friday


def test_same_end_date_gives_the_same_prices() -> None:
    assert generate(END) == generate(END)


def test_the_price_path_does_not_depend_on_the_end_date() -> None:
    later = generate(date(2026, 12, 14))
    earlier = generate(END)
    for symbol in earlier:
        assert [close for _, close in earlier[symbol]] == [close for _, close in later[symbol]]


def test_every_security_gets_one_close_per_weekday_ending_on_the_end_date() -> None:
    series = generate(END)
    assert set(series) == {s.symbol for s in SECURITIES}
    for closes in series.values():
        days = [day for day, _ in closes]
        assert len(days) == TRADING_DAYS
        assert days == sorted(set(days))
        assert days[-1] == END
        assert all(day.weekday() < 5 for day in days)
        assert all(close > 0 for _, close in closes)


def test_first_close_is_the_configured_start_price() -> None:
    series = generate(END)
    for security in SECURITIES:
        assert series[security.symbol][0][1] == Decimal(security.start_price)


def test_symbols_are_invented_and_labelled_synthetic() -> None:
    for security in SECURITIES:
        assert security.symbol.startswith("DEMO-")
        assert "(SYNTHETIC)" in security.name
    assert BENCHMARK in {s.symbol for s in SECURITIES}


def test_default_end_is_the_last_weekday_before_today() -> None:
    assert default_end(date(2026, 12, 15)) == date(2026, 12, 14)  # Tuesday -> Monday
    assert default_end(date(2026, 12, 14)) == date(2026, 12, 11)  # Monday -> Friday
    assert default_end(date(2026, 12, 13)) == date(2026, 12, 11)  # Sunday -> Friday


def test_weekdays_ending_skips_weekends() -> None:
    assert weekdays_ending(date(2026, 12, 14), 3) == [
        date(2026, 12, 10),
        date(2026, 12, 11),
        date(2026, 12, 14),
    ]


def test_provider_filters_by_date_and_reports_no_requests() -> None:
    provider = DemoPriceProvider(END)
    assert provider.source_code == SOURCE_CODE
    frame = provider.daily_prices("DEMO-VALUE", date(2026, 12, 7), date(2026, 12, 9))
    assert [bar.price_date for bar in frame.bars] == [
        date(2026, 12, 7),
        date(2026, 12, 8),
        date(2026, 12, 9),
    ]
    assert all(bar.close == bar.adj_close for bar in frame.bars)
    assert frame.currency == "USD"
    assert provider.requests_made == 0
    assert provider.close_on("DEMO-VALUE", date(2026, 12, 8)) == frame.bars[1].close
    assert provider.dates()[-1] == END
