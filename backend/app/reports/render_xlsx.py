"""Excel: one sheet per table, numbers stored as numbers with display formats.

Values are written as numbers, so a spreadsheet can recompute from them; the number format only
changes how they look (a ratio of 0.1234 shows as 12.34%, revenue in millions). A missing value
shows its reason in grey italics; a flagged value keeps the number and carries the flag as a
cell comment. Text is always written as text: a name or note that starts with "=" never becomes
a formula.
"""

from __future__ import annotations

import io
import re
from datetime import UTC, datetime

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.reports.document import Cell, Column, Kind, ReportDocument, Table
from app.reports.formatting import display, is_number, kind_of, scale_notes

FORMATS: dict[Kind, str] = {
    "integer": "#,##0",
    "money": "#,##0.00",
    "money_millions": '#,##0.0,,"M"',
    "per_share": "#,##0.00",
    "shares": "#,##0.######",
    "percent": "0.00%",
    "multiple": '0.00"x"',
    "number": "0.######",
    "date": "yyyy-mm-dd",
}
HEADER_FONT = Font(bold=True)
NOTE_FONT = Font(italic=True, color="666666")
INVALID_TITLE = re.compile(r"[\[\]:*?/\\]")
MAX_WIDTH = 60


def _text(value: str) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", value)


def _sheet_title(title: str, taken: set[str]) -> str:
    base = INVALID_TITLE.sub(" ", title).strip()[:31] or "Sheet"
    name, n = base, 2
    while name.lower() in taken:
        suffix = f" ({n})"
        name, n = base[: 31 - len(suffix)] + suffix, n + 1
    taken.add(name.lower())
    return name


def _write(ws: Worksheet, row: int, col: int, cell: Cell, column: Column) -> int:
    """Write one value; return the width it needs."""
    target = ws.cell(row=row, column=col)
    value = cell.value
    if cell.withheld or value is None:
        if cell.note:
            target.value = _text(cell.note)
            target.data_type = "s"
            target.font = NOTE_FONT
        return len(cell.note or "")
    if isinstance(value, str):
        target.value = _text(value)
        target.data_type = "s"  # never a formula, whatever the text starts with
        if len(value) > MAX_WIDTH:
            target.alignment = Alignment(wrap_text=True, vertical="top")
    elif isinstance(value, bool):
        target.value = value
    elif is_number(value):
        target.value = float(value)
        target.number_format = FORMATS.get(kind_of(cell, column), "General")
    elif isinstance(value, datetime):
        target.value = value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
        target.number_format = "yyyy-mm-dd hh:mm"
    else:
        target.value = value
        target.number_format = FORMATS["date"]
    if cell.note:
        target.comment = Comment(_text(cell.note), "FinSight")
    return len(display(cell, column))


def _sheet(ws: Worksheet, table: Table) -> None:
    widths = [len(c.label) for c in table.columns]
    for col, column in enumerate(table.columns, start=1):
        header = ws.cell(row=1, column=col, value=_text(column.label))
        header.data_type = "s"
        header.font = HEADER_FONT
    for r, row in enumerate(table.rows, start=2):
        for col, (column, cell) in enumerate(zip(table.columns, row, strict=True), start=1):
            widths[col - 1] = max(widths[col - 1], _write(ws, r, col, cell, column))
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = min(MAX_WIDTH, max(8, width + 2))
    ws.freeze_panes = "A2"
    if table.rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(table.columns))}{len(table.rows) + 1}"
    else:
        empty = ws.cell(row=2, column=1, value="No rows.")
        empty.font = NOTE_FONT
    line = len(table.rows) + 3
    for note in [*scale_notes(table), *table.notes]:
        target = ws.cell(row=line, column=1, value=_text(note))
        target.data_type = "s"
        target.font = NOTE_FONT
        line += 1


def render_xlsx(doc: ReportDocument) -> bytes:
    wb = Workbook()
    taken: set[str] = set()
    appendix = doc.appendix_tables()
    report, rest = appendix[0], appendix[1:]
    first = wb.active if isinstance(wb.active, Worksheet) else wb.create_sheet()
    first.title = _sheet_title(report.title, taken)
    _sheet(first, report)
    for table in [*doc.tables, *rest]:
        _sheet(wb.create_sheet(_sheet_title(table.title, taken)), table)
    generated = doc.generated_at.astimezone(UTC).replace(tzinfo=None)
    wb.properties.creator = "FinSight"
    wb.properties.title = _text(doc.title)
    wb.properties.subject = _text(doc.subtitle)
    wb.properties.created = generated
    wb.properties.modified = generated
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
