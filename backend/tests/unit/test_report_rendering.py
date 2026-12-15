"""Report formatting, export policy and renderers, without a database."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import openpyxl
import pypdf
import pytest

from app.reports.document import Cell, Column, ReportDocument, SourceUse, Table
from app.reports.formatting import display, machine, safe_text, scale_notes, unit_of
from app.reports.policy import ExportPolicy
from app.reports.render_csv import render_csv
from app.reports.render_pdf import WIDTH, _widths, render_pdf
from app.reports.render_xlsx import render_xlsx

GENERATED = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)


def doc_with(table: Table) -> ReportDocument:
    doc = ReportDocument(
        report_type="portfolio",
        title="SYNTHETIC report",
        subtitle="Unit test",
        generated_at=GENERATED,
        data_as_of=date(2026, 12, 14),
        methodology_version=None,
        statement="Test statement.",
        meta=[("Owner text", "=1+1")],
    )
    doc.tables.append(table)
    return doc


@pytest.mark.parametrize(
    ("value", "kind", "expected"),
    [
        (Decimal("1234.5"), "money", "1,234.50"),
        (Decimal("-0.5"), "money", "-0.50"),
        (123_456_789, "money_millions", "123.5"),
        (0.12345, "percent", "12.35%"),
        (Decimal("1.5"), "multiple", "1.50x"),
        (Decimal("20"), "shares", "20"),
        (Decimal("2.5"), "shares", "2.5"),
        (1234567, "integer", "1,234,567"),
        (0.000123, "number", "0.000123"),
        (0.0, "number", "0"),
        (2500.123, "number", "2,500.12"),
        (date(2024, 3, 31), "date", "2024-03-31"),
        (True, "boolean", "Yes"),
        ("text", "text", "text"),
    ],
)
def test_display_formats_by_kind(value: object, kind: str, expected: str) -> None:
    assert display(Cell(value, kind=kind), Column("c", "C")) == expected  # type: ignore[arg-type]


def test_missing_and_withheld_values_show_their_note() -> None:
    column = Column("c", "C", "money", "USD")
    assert display(Cell(None, note="Not reported"), column) == "Not reported"
    assert display(Cell(None), column) == ""
    withheld = Cell(None, note="Withheld (Tiingo licence)", withheld=True)
    assert display(withheld, column) == "Withheld (Tiingo licence)"


def test_machine_values_are_exact_and_never_scientific() -> None:
    assert machine(Decimal("0E-10")) == "0.0000000000"
    assert machine(Decimal("1.2E-7")) == "0.00000012"
    assert machine(0.1 + 0.2) == "0.30000000000000004"
    assert machine(float("nan")) == ""
    assert machine(False) == "false"
    assert machine(datetime(2026, 1, 2, 3, 4, tzinfo=UTC)) == "2026-01-02T03:04:00+00:00"


@pytest.mark.parametrize("text", ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
def test_text_that_spreadsheets_read_as_formulas_is_quoted(text: str) -> None:
    assert safe_text(text) == "'" + text
    assert safe_text("Revenue") == "Revenue"


def test_units_follow_the_cell_kind() -> None:
    column = Column("p", "FY2024", "money_millions", "USD")
    assert unit_of(Cell(1, kind="per_share"), column) == "USD/share"
    assert unit_of(Cell(1, kind="shares"), column) == "shares"
    assert unit_of(Cell(1, kind="percent"), column) == "fraction"
    assert unit_of(Cell(1), column) == "USD"


def test_scale_notes_name_the_currency_only_when_millions_are_shown() -> None:
    table = Table("t", "T", [Column("a", "A"), Column("b", "B", "money_millions", "USD")])
    table.add("x", None)
    assert scale_notes(table) == []
    table.add("y", 5_000_000)
    assert scale_notes(table) == ["Currency amounts in USD millions. The CSV has the exact values."]


def test_rows_must_match_the_columns() -> None:
    table = Table("t", "T", [Column("a", "A"), Column("b", "B")])
    with pytest.raises(ValueError, match="2 columns"):
        table.add("only one")


def _policy() -> ExportPolicy:
    return ExportPolicy(
        {
            "sec_edgar": SourceUse(
                "sec_edgar", "SEC EDGAR", "Source: SEC", None, False, True, None
            ),
            "price_csv_import": SourceUse("price_csv_import", "CSV", None, None, True, True, None),
            "tiingo": SourceUse(
                "tiingo", "Tiingo", "Source: Tiingo", None, False, False, "Tiingo forbids it."
            ),
        }
    )


def test_the_policy_withholds_only_non_redistributable_raw_values() -> None:
    policy = _policy()
    assert policy.raw(Decimal("10"), "price_csv_import") == Cell(Decimal("10"))
    withheld = policy.raw(Decimal("11"), "tiingo")
    assert withheld.value is None and withheld.withheld
    assert withheld.note == "Withheld (Tiingo licence)"
    assert policy.raw(None, "tiingo") == Cell(None)  # nothing to withhold
    policy.raw(Decimal("12"), "tiingo")
    assert policy.notices() == ["2 raw value(s) withheld. Tiingo forbids it."]
    assert [s.code for s in policy.used_sources()] == ["price_csv_import", "tiingo"]


def test_an_unregistered_source_is_treated_as_not_redistributable() -> None:
    policy = _policy()
    assert policy.raw(Decimal("1"), "mystery").withheld
    assert policy.used_sources()[0].raw_values_allowed is False


def _hostile_table() -> Table:
    table = Table(
        "holdings",
        "Holdings",
        [Column("symbol", "Symbol"), Column("value", "Value", "money", "USD")],
    )
    table.add('=HYPERLINK("http://evil.test")', Cell(Decimal("5.5"), note="+flag"))
    table.add("<b>&amp;</b>", Cell(None, note="Withheld (Tiingo licence)", withheld=True))
    return table


def test_csv_is_one_long_table_with_safe_text() -> None:
    rows = list(csv.DictReader(io.StringIO(render_csv(doc_with(_hostile_table())).decode())))
    holdings = [r for r in rows if r["table"] == "holdings"]
    assert holdings[0] == {
        "table": "holdings",
        "row": "1",
        "row_label": '\'=HYPERLINK("http://evil.test")',
        "column": "value",
        "column_label": "Value",
        "value": "5.5",
        "unit": "USD",
        "note": "'+flag",
    }
    assert holdings[1]["value"] == "" and holdings[1]["note"].startswith("Withheld")
    cover = {r["row_label"]: r["value"] for r in rows if r["table"] == "report"}
    assert cover["Owner text"] == "'=1+1"
    assert cover["Generated at (UTC)"] == "2026-12-15 09:30:00"


def test_xlsx_stores_numbers_with_formats_and_text_never_as_formulas() -> None:
    content = render_xlsx(doc_with(_hostile_table()))
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        sheets = [n for n in archive.namelist() if n.startswith("xl/worksheets/sheet")]
        assert not any(b"<f>" in archive.read(n) for n in sheets)
    wb = openpyxl.load_workbook(io.BytesIO(content))
    assert wb.sheetnames == [
        "Report",
        "Holdings",
        "Sources",
        "Methodology",
        "Limitations and notices",
    ]
    ws = wb["Holdings"]
    assert ws["A2"].value == '=HYPERLINK("http://evil.test")' and ws["A2"].data_type == "s"
    assert ws["B2"].value == 5.5 and ws["B2"].number_format == "#,##0.00"
    assert ws["B2"].comment is not None and ws["B2"].comment.text == "+flag"
    assert ws["B3"].value == "Withheld (Tiingo licence)" and ws["B3"].font.i
    assert wb.properties.creator == "FinSight"


def test_pdf_escapes_markup_and_is_reproducible() -> None:
    doc = doc_with(_hostile_table())
    first = render_pdf(doc)
    assert render_pdf(doc) == first
    text = " ".join(
        " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(first)).pages).split()
    )
    assert "<b>&amp;</b>" in text
    assert '=HYPERLINK("http://evil.test")' in text
    assert "Withheld (Tiingo licence)" in text


def test_wide_tables_fit_the_page() -> None:
    table = Table(
        "wide",
        "Wide",
        [Column(f"c{i}", f"Column number {i}", "money", "USD") for i in range(20)],
    )
    table.add(*[Decimal("123456789.12")] * 20)
    widths = _widths(table, 6.5)
    assert sum(widths) == pytest.approx(WIDTH)
    narrow = Table("n", "N", [Column("a", "A"), Column("b", "B")])
    narrow.add("x", "y")
    assert sum(_widths(narrow, 7.5)) < WIDTH
