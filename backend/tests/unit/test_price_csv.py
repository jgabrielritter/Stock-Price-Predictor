"""CSV price file parsing. All prices are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.market_data.csv_prices import CsvImportRequest, CsvPriceProvider, parse_price_csv
from app.market_data.errors import PriceFileError

REQUEST = CsvImportRequest(symbol="synth-a", currency="usd")


def problems(content: str) -> list[str]:
    with pytest.raises(PriceFileError) as excinfo:
        parse_price_csv(content, REQUEST)
    return excinfo.value.problems


def test_parses_required_and_optional_columns_exactly() -> None:
    frame = parse_price_csv(
        "﻿Date,Adj Close,Close,Volume,High,Low,Open,Dividend,Split-Ratio\n"
        "2024-01-03,10.10,10.25,1200,10.50,10.00,10.05,,\n"
        "2024-01-02,10.00,10.15,,10.20,9.90,,0.25,2\n",
        REQUEST,
    )
    assert frame.symbol == "SYNTH-A"
    assert frame.currency == "USD"
    first, second = frame.bars
    assert first.price_date == date(2024, 1, 2)  # sorted by date
    assert first.close == Decimal("10.15")
    assert first.open is None  # empty cell means "not supplied", never zero
    assert first.volume is None
    assert first.dividend == Decimal("0.25")
    assert first.split_ratio == Decimal("2")
    assert second.adj_close == Decimal("10.10")
    assert second.volume == 1200


def test_only_date_and_close_are_required() -> None:
    frame = parse_price_csv("date,close\n2024-01-02,5\n", REQUEST)
    assert frame.bars[0].close == Decimal("5")
    assert frame.bars[0].high is None


def test_unknown_and_missing_columns_reject_the_file() -> None:
    found = problems("date,price,closing\n2024-01-02,1,1\n")
    assert "line 1: unknown column 'price'" in found
    assert "line 1: unknown column 'closing'" in found
    assert "line 1: required column 'close' is missing" in found


def test_duplicate_column_is_rejected() -> None:
    assert "line 1: column 'adj_close' appears more than once" in problems(
        "date,close,adj_close,adjusted close\n2024-01-02,1,1,1\n"
    )


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ('2024-01-02,"1,234.50"', "close '1,234.50' is not a plain decimal number"),
        ("2024-01-02,NaN", "close 'NaN' is not a plain decimal number"),
        ("2024-01-02,1e3", "close '1e3' is not a plain decimal number"),
        ("2024-01-02,$10", "close '$10' is not a plain decimal number"),
        ("2024-01-02,", "close is empty"),
        ("02/01/2024,10", "date '02/01/2024' is not YYYY-MM-DD"),
        ("2024-02-30,10", "date '2024-02-30' does not exist"),
    ],
)
def test_malformed_values_are_reported_with_line_numbers(row: str, expected: str) -> None:
    assert problems(f"date,close\n{row}\n") == [f"line 2: {expected}"]


def test_fractional_volume_and_wrong_value_count() -> None:
    found = problems("date,close,volume\n2024-01-02,1,1.5\n2024-01-03,1\n")
    assert found == [
        "line 2: volume '1.5' is not a whole number",
        "line 3: expected 3 values, found 2",
    ]


def test_duplicate_dates_are_rejected_not_merged() -> None:
    assert problems("date,close\n2024-01-02,1\n2024-01-02,2\n") == [
        "line 3: date 2024-01-02 already appears on line 2"
    ]


def test_every_problem_is_reported_and_nothing_is_kept() -> None:
    found = problems("date,close\n2024-01-02,x\n2024-01-03,1\n2024-13-01,1\n")
    assert len(found) == 2


def test_empty_file_and_header_only() -> None:
    assert problems("") == ["the file is empty"]
    assert problems("date,close\n\n") == ["the file has a header but no price rows"]


def test_negative_price_is_not_a_format_error() -> None:
    # Impossible values are excluded by validation, which records why.
    frame = parse_price_csv("date,close\n2024-01-02,-1\n", REQUEST)
    assert frame.bars[0].close == Decimal("-1")


def test_currency_and_symbol_are_never_guessed() -> None:
    with pytest.raises(ValueError, match="three-letter"):
        parse_price_csv("date,close\n2024-01-02,1\n", CsvImportRequest("SYNTH-A", "dollars"))
    with pytest.raises(ValueError, match="symbol"):
        parse_price_csv("date,close\n2024-01-02,1\n", CsvImportRequest("bad symbol!", "USD"))


def test_non_utf8_bytes_are_rejected() -> None:
    with pytest.raises(PriceFileError, match="UTF-8"):
        parse_price_csv(b"date,close\n2024-01-02,\xff\n", REQUEST)


def test_provider_filters_by_date_and_checks_symbol() -> None:
    frame = parse_price_csv("date,close\n2024-01-02,1\n2024-01-03,2\n2024-01-04,3\n", REQUEST)
    provider = CsvPriceProvider(frame)
    subset = provider.daily_prices("SYNTH-A", date(2024, 1, 3), date(2024, 1, 3))
    assert [bar.close for bar in subset.bars] == [Decimal("2")]
    with pytest.raises(ValueError):
        provider.daily_prices("SYNTH-B", None, None)
