"""SEC document parsers, exercised with SYNTHETIC fixtures and hand-built documents."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.ingestion.sec.client import decode_json
from app.ingestion.sec.parsers import (
    ParseError,
    canonical_decimal,
    fact_key,
    normalize_cik,
    parse_company_tickers_exchange,
    parse_companyfacts,
    parse_submissions,
)
from tests.sec_helpers import DEVICES, INDUSTRIAL, fixture_bytes


def load(name: str) -> Any:
    return decode_json(fixture_bytes(name), name, 200)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("320193", "0000320193"),
        (320193, "0000320193"),
        ("CIK0000320193", "0000320193"),
        ("cik320193", "0000320193"),
        (" 0000320193 ", "0000320193"),
        ("9990000001", "9990000001"),
    ],
)
def test_normalize_cik_accepts_common_forms(raw: str | int, expected: str) -> None:
    assert normalize_cik(raw) == expected


@pytest.mark.parametrize("raw", ["", "0", "0000000000", "12345678901", "AAPL", "12-34", "-5"])
def test_normalize_cik_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_cik(raw)


def test_canonical_decimal_ignores_trailing_zeros_and_sign_of_zero() -> None:
    assert canonical_decimal(Decimal("1.50")) == canonical_decimal(Decimal("1.5")) == "1.5"
    assert canonical_decimal(Decimal("1E+3")) == "1000"
    assert canonical_decimal(Decimal("-0.00")) == "0"


def test_fact_key_is_deterministic_and_value_sensitive() -> None:
    args = (
        "9990000001",
        "us-gaap",
        "Assets",
        "USD",
        None,
        date(2024, 9, 28),
        "0009990000-24-000010",
    )
    assert fact_key(*args, Decimal("100.0")) == fact_key(*args, Decimal("100"))
    assert fact_key(*args, Decimal("100")) != fact_key(*args, Decimal("101"))


def test_ticker_map_parses_rows_and_counts_rejects() -> None:
    records, rejected = parse_company_tickers_exchange(
        load("SYNTHETIC_company_tickers_exchange.json")
    )
    tickers = {r.ticker: r for r in records}
    assert rejected == 1
    assert tickers["FXDV"].cik == DEVICES
    assert "FXDW" in tickers  # a second class listed only in the ticker map
    assert all(len(r.cik) == 10 for r in records)


def test_ticker_map_rejects_unexpected_layout() -> None:
    with pytest.raises(ParseError):
        parse_company_tickers_exchange({"fields": ["cik", "name"], "data": []})
    with pytest.raises(ParseError):
        parse_company_tickers_exchange([])


def test_ticker_map_skips_exact_duplicates() -> None:
    doc = {
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [[1, "A Co", "aaa", "NYSE"], [1, "A Co", "AAA", "NYSE"], [2, "", "BBB", None]],
    }
    records, rejected = parse_company_tickers_exchange(doc)
    assert [r.ticker for r in records] == ["AAA"]
    assert rejected == 1


def test_submissions_profile_and_filings() -> None:
    parsed = parse_submissions(load(f"SYNTHETIC_submissions_CIK{DEVICES}.json"), DEVICES)
    assert parsed.profile.cik == DEVICES
    assert parsed.profile.fiscal_year_end == "0928"
    assert parsed.profile.tickers
    assert parsed.profile.former_names
    forms = {f.form for f in parsed.filings}
    assert {"10-K", "10-Q", "10-K/A"} <= forms
    amendment = next(f for f in parsed.filings if f.form == "10-K/A")
    assert amendment.is_amendment
    assert all(len(f.accession_number) == 20 for f in parsed.filings)


def test_submissions_rejects_wrong_cik() -> None:
    with pytest.raises(ParseError):
        parse_submissions(load(f"SYNTHETIC_submissions_CIK{DEVICES}.json"), INDUSTRIAL)


def test_submissions_counts_malformed_filing_rows() -> None:
    data = load(f"SYNTHETIC_submissions_CIK{DEVICES}.json")
    recent = data["filings"]["recent"]
    recent["accessionNumber"][0] = "not-an-accession"
    parsed = parse_submissions(data, DEVICES)
    assert parsed.rejected_filings == 1


def test_companyfacts_parses_exact_decimals_and_keeps_unknown_fields() -> None:
    parsed = parse_companyfacts(load(f"SYNTHETIC_companyfacts_CIK{DEVICES}.json"), DEVICES)
    assert parsed.duplicates == 1
    assert parsed.rejected == []
    assert {"us-gaap", "dei"} <= set(parsed.taxonomies)
    eps = [f for f in parsed.facts if f.concept == "EarningsPerShareDiluted"]
    assert eps
    assert all(isinstance(f.value, Decimal) for f in eps)
    assert {f.unit for f in eps} == {"USD/shares"}
    assets = [f for f in parsed.facts if f.concept == "Assets"]
    assert all(f.period_type == "instant" for f in assets)
    # Concepts outside the mapping registry are still parsed (never silently dropped).
    assert any(f.concept == "AccountsPayableCurrent" for f in parsed.facts)
    assert any(f.unit == "Store" for f in parsed.facts)


def test_companyfacts_rejects_bad_rows_with_reasons() -> None:
    parsed = parse_companyfacts(load(f"SYNTHETIC_companyfacts_CIK{INDUSTRIAL}.json"), INDUSTRIAL)
    assert [r.reason for r in parsed.rejected] == ["invalid_accession_number"]


def _facts_doc(item: dict[str, Any], unit: str = "USD") -> dict[str, Any]:
    return {
        "cik": 1,
        "entityName": "Synthetic",
        "facts": {"us-gaap": {"Assets": {"label": "Assets", "units": {unit: [item]}}}},
    }


GOOD = {
    "end": "2024-12-31",
    "val": 10,
    "accn": "0000000001-25-000001",
    "fy": 2024,
    "fp": "FY",
    "form": "10-K",
    "filed": "2025-02-01",
}


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"end": "2024-13-01"}, "invalid_end_date"),
        ({"start": "garbage"}, "invalid_start_date"),
        ({"start": "2025-01-31"}, "start_after_end"),
        ({"val": None}, "missing_value"),
        ({"val": "ten"}, "unparseable_value"),
        ({"accn": "123"}, "invalid_accession_number"),
        ({"form": ""}, "missing_form"),
        ({"filed": "yesterday"}, "invalid_filed_date"),
    ],
)
def test_companyfacts_rejection_reasons(change: dict[str, Any], reason: str) -> None:
    item = {**GOOD, **change}
    parsed = parse_companyfacts(_facts_doc(item), "0000000001")
    assert parsed.facts == []
    assert [r.reason for r in parsed.rejected] == [reason]
    assert parsed.rejected[0].raw["accn"] == item["accn"]


def test_companyfacts_preserves_extra_fields_and_frame() -> None:
    item = {**GOOD, "frame": "CY2024Q4I", "segment": {"axis": "x"}}
    parsed = parse_companyfacts(_facts_doc(item), "0000000001")
    fact = parsed.facts[0]
    assert fact.frame == "CY2024Q4I"
    assert fact.extra == {"segment": {"axis": "x"}}


def test_companyfacts_structure_errors() -> None:
    with pytest.raises(ParseError):
        parse_companyfacts({"cik": 1}, "0000000001")
    with pytest.raises(ParseError):
        parse_companyfacts(_facts_doc(GOOD), "0000000002")


def test_decimal_parsing_avoids_float_rounding() -> None:
    data = decode_json(json.dumps({"v": 0.1}).encode(), "u", 200)
    assert data["v"] == Decimal("0.1")
