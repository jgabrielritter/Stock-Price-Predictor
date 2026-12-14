"""Rate CSV parsing with SYNTHETIC values."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.reference_rates.csv_rates import MAX_FILE_BYTES, CsvRateProvider, parse_rate_csv
from app.reference_rates.errors import RateFileError
from tests.rate_helpers import SYNTHETIC_SERIES, rate_csv, synthetic_rates

ROWS = synthetic_rates(date(2024, 1, 2), ["5.2400", "5.25", None, "5.1"])


def test_values_are_exact_and_blank_or_dot_is_missing_never_zero() -> None:
    text = rate_csv(ROWS).replace("2024-01-05,\n", "2024-01-05,.\n")
    frame = parse_rate_csv(text, SYNTHETIC_SERIES.lower())
    assert frame.series_code == SYNTHETIC_SERIES
    values = [(o.obs_date, o.value_percent) for o in frame.observations]
    assert values == [
        (date(2024, 1, 2), Decimal("5.2400")),
        (date(2024, 1, 3), Decimal("5.25")),
        (date(2024, 1, 4), None),
        (date(2024, 1, 5), Decimal("5.1")),
    ]


@pytest.mark.parametrize(
    "header", ["date,value", "DATE,Rate", "observation_date,SYNTHRF", "value_percent,date"]
)
def test_accepted_headers_including_a_fred_download(header: str) -> None:
    rows = "\n".join(
        ",".join(reversed(line.split(","))) if header.startswith("value") else line
        for line in ["2024-01-02,5.24", "2024-01-03,5.25"]
    )
    frame = parse_rate_csv(f"﻿{header}\n{rows}\n", SYNTHETIC_SERIES)
    assert [o.value_percent for o in frame.observations] == [Decimal("5.24"), Decimal("5.25")]


def test_rows_are_sorted() -> None:
    frame = parse_rate_csv("date,value\n2024-01-03,5.25\n2024-01-02,5.24\n", SYNTHETIC_SERIES)
    assert [o.obs_date.day for o in frame.observations] == [2, 3]


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "the file is empty"),
        ("date\n2024-01-02\n", "a value column is required"),
        ("date,value,extra\n", "unknown column 'extra'"),
        ("date,rate,value\n", "more than one value column"),
        ("date,value\n", "no rate rows"),
        ("date,value\n2024-13-01,5\n", "does not exist"),
        ("date,value\n01/02/2024,5\n", "is not YYYY-MM-DD"),
        ("date,value\n2024-01-02,5%\n", "is not a plain decimal"),
        ("date,value\n2024-01-02,0.05e2\n", "is not a plain decimal"),
        ("date,value\n2024-01-02,NaN\n", "is not a plain decimal"),
        ("date,value\n2024-01-02,5,1\n", "expected 2 values"),
        ("date,value\n2024-01-02,5\n2024-01-02,6\n", "already appears on line 2"),
    ],
)
def test_malformed_files_are_rejected_whole(text: str, problem: str) -> None:
    with pytest.raises(RateFileError, match=problem):
        parse_rate_csv(text, SYNTHETIC_SERIES)


def test_every_problem_is_listed_with_its_line() -> None:
    with pytest.raises(RateFileError) as raised:
        parse_rate_csv("date,value\nbad,5\n2024-01-03,x\n", SYNTHETIC_SERIES)
    assert raised.value.problems == [
        "line 2: date 'bad' is not YYYY-MM-DD",
        "line 3: value 'x' is not a plain decimal number",
    ]


def test_oversized_and_non_utf8_files_are_rejected() -> None:
    with pytest.raises(RateFileError, match="larger than"):
        parse_rate_csv(b"x" * (MAX_FILE_BYTES + 1), SYNTHETIC_SERIES)
    with pytest.raises(RateFileError, match="not UTF-8"):
        parse_rate_csv(b"date,value\n\xff\n", SYNTHETIC_SERIES)


def test_bad_series_code_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="series code"):
        parse_rate_csv("date,value\n2024-01-02,5\n", "bad series!")


def test_provider_filters_by_range_and_checks_the_series() -> None:
    provider = CsvRateProvider(parse_rate_csv(rate_csv(ROWS), SYNTHETIC_SERIES))
    frame = provider.observations(SYNTHETIC_SERIES, date(2024, 1, 3), date(2024, 1, 4))
    assert [o.obs_date.day for o in frame.observations] == [3, 4]
    with pytest.raises(ValueError, match="different series"):
        provider.observations("DTB3", None, None)
