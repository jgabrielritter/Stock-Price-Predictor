"""CSV: one long table that holds every table of the report.

Each line is one value: the table it belongs to, its row (number and label), its column (key
and label), the exact value as the API returns it, a unit, and a note (why a value is missing,
or a flag such as "restated"). The report details, sources, methodology and limitations are
tables too, so the file is complete on its own and loads into any tool without parsing
sections.
"""

from __future__ import annotations

import csv
import io

from app.reports.document import ReportDocument
from app.reports.formatting import machine, safe_text, unit_of

HEADER = ("table", "row", "row_label", "column", "column_label", "value", "unit", "note")


def render_csv(doc: ReportDocument) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(HEADER)
    for table in doc.all_tables():
        if len(table.columns) < 2:
            continue
        for number, row in enumerate(table.rows, start=1):
            label = safe_text(machine(row[0].value))
            for column, cell in zip(table.columns[1:], row[1:], strict=True):
                value = machine(cell.value)
                if isinstance(cell.value, str):
                    value = safe_text(value)
                writer.writerow(
                    (
                        table.key,
                        number,
                        label,
                        column.key,
                        safe_text(column.label),
                        value,
                        unit_of(cell, column),
                        safe_text(cell.note or ""),
                    )
                )
    return out.getvalue().encode("utf-8")
