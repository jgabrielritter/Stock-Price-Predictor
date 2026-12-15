"""PDF: a readable document with the same tables, formatted, and the appendix.

Landscape US Letter, standard Helvetica. Long series (daily values, backtest records) are left
out and the PDF says where to find them. All text goes through ``_para``, which escapes markup,
so an owner's note cannot inject formatting, and replaces characters the standard fonts lack.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import UTC
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.reports import document as d
from app.reports.formatting import NUMERIC_KINDS, display, kind_of, scale_notes

PAGE = landscape(letter)
MARGIN = 0.5 * inch
WIDTH = PAGE[0] - 2 * MARGIN
GRID = colors.HexColor("#d0d4da")
HEAD = colors.HexColor("#eef1f5")
MUTED = colors.HexColor("#5b6472")

# Characters outside the standard fonts' encoding (WinAnsi), with readable replacements.
REPLACEMENTS = {
    "≈": "~",
    "≤": "<=",
    "≥": ">=",
    "−": "-",
    "Σ": "sum ",
    "²": "^2",
    "→": "->",
    "×": "x",
    "√": "sqrt",
    "σ": "sigma",
    "μ": "mu",
    "β": "beta",
    "ρ": "rho",
}

_base = getSampleStyleSheet()
TITLE = ParagraphStyle("title", parent=_base["Title"], fontSize=18, leading=22, alignment=0)
SUBTITLE = ParagraphStyle("subtitle", parent=_base["Normal"], fontSize=10, textColor=MUTED)
H2 = ParagraphStyle("h2", parent=_base["Heading2"], fontSize=12, leading=15, spaceBefore=10)
BODY = ParagraphStyle("body", parent=_base["Normal"], fontSize=8.5, leading=11)
NOTE = ParagraphStyle("note", parent=BODY, fontSize=7, leading=9, textColor=MUTED)


def _clean(text: str) -> str:
    for old, new in REPLACEMENTS.items():
        text = text.replace(old, new)
    return "".join(ch if ord(ch) < 256 or ch in "–—‘’“”…€" else "?" for ch in text)


def _para(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(_clean(text)), style)


def _cell_style(size: float, right: bool) -> ParagraphStyle:
    return ParagraphStyle(
        f"cell{size}{right}",
        parent=BODY,
        fontSize=size,
        leading=size + 2,
        alignment=TA_RIGHT if right else 0,
    )


def _cell(cell: d.Cell, column: d.Column, size: float) -> Paragraph:
    numeric = kind_of(cell, column) in NUMERIC_KINDS
    style = _cell_style(size, numeric)
    text = escape(_clean(display(cell, column)))
    if cell.value is None or cell.withheld:
        return Paragraph(f'<font color="#5b6472"><i>{text}</i></font>', style)
    if cell.note:
        note = escape(_clean(cell.note))
        text += f'<br/><font size="{size - 1.5}" color="#5b6472">{note}</font>'
    return Paragraph(text, style)


def _widths(table: d.Table, size: float) -> list[float]:
    """Share the page width by the longest text in each column, within bounds."""
    char = size * 0.64  # Helvetica averages about 0.5 em; capitals and bold run wider
    wanted = []
    for i, column in enumerate(table.columns):
        longest = max([len(column.label)] + [len(display(r[i], column)) for r in table.rows])
        wanted.append(min(longest, 48) * char + 10)
    if sum(wanted) <= WIDTH:
        return wanted
    # Every column keeps up to a minimum; the rest of the page is shared by what each wants
    # beyond it, so the table never runs off the page.
    floor = min(60.0, WIDTH / len(wanted))
    base = [min(w, floor) for w in wanted]
    extra = [w - b for w, b in zip(wanted, base, strict=True)]
    scale = (WIDTH - sum(base)) / sum(extra)
    return [b + e * scale for b, e in zip(base, extra, strict=True)]


def _table(table: d.Table) -> list[Flowable]:
    size = 7.5 if len(table.columns) <= 8 else 6.5
    parts: list[Flowable] = [_para(table.title, H2)]
    if not table.rows:
        parts.append(_para("No rows.", NOTE))
        return parts
    header = [
        Paragraph(f"<b>{escape(_clean(c.label))}</b>", _cell_style(size, c.kind in NUMERIC_KINDS))
        for c in table.columns
    ]
    rows = [header] + [
        [_cell(cell, column, size) for column, cell in zip(table.columns, row, strict=True)]
        for row in table.rows
    ]
    grid = Table(rows, colWidths=_widths(table, size), repeatRows=1, hAlign="LEFT")
    grid.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, GRID),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    parts.append(grid)
    for note in [*scale_notes(table), *table.notes]:
        parts.append(_para(note, NOTE))
    return parts


def _key_values(pairs: Sequence[tuple[str, str]]) -> Table:
    rows = [[_para(k, BODY), _para(v, BODY)] for k, v in pairs]
    grid = Table(rows, colWidths=[2.4 * inch, WIDTH - 2.4 * inch], hAlign="LEFT")
    grid.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, GRID),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return grid


def render_pdf(doc: d.ReportDocument) -> bytes:
    generated = doc.generated_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    footer = _clean(f"FinSight · {doc.title} · generated {generated}")

    def decorate(canvas: Canvas, _doc: object) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, MARGIN / 2, footer[:150])
        canvas.drawRightString(PAGE[0] - MARGIN, MARGIN / 2, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    story: list[Flowable] = [
        _para(doc.title, TITLE),
        _para(doc.subtitle, SUBTITLE),
        Spacer(1, 6),
        _para(doc.statement, BODY),
        Spacer(1, 6),
        _key_values(
            [
                ("Generated", generated),
                ("Data as of", doc.data_as_of.isoformat() if doc.data_as_of else "Not stated"),
                ("Methodology version", doc.methodology_version or "Not versioned"),
                *doc.meta,
            ]
        ),
    ]
    for notice in doc.notices:
        story.append(_para(notice, NOTE))
    omitted = []
    for table in doc.tables:
        if table.in_pdf:
            story.extend(_table(table))
        else:
            omitted.append(f"{table.title}: {len(table.rows)} rows")
    if omitted:
        story.append(
            _para(
                "In the CSV and Excel versions only: " + "; ".join(omitted) + ".",
                NOTE,
            )
        )

    story.append(PageBreak())
    story.append(_para("Appendix: sources, methodology and limitations", TITLE))
    appendix = {t.key: t for t in doc.appendix_tables()}
    story.extend(_table(appendix["sources"]))
    story.append(_para("Methodology", H2))
    for topic, text in doc.methodology:
        story.append(KeepTogether([_para(topic, BODY), _para(text, NOTE), Spacer(1, 3)]))
    if doc.notices or doc.limitations:
        story.append(_para("Limitations and notices", H2))
        for text in [*doc.notices, *doc.limitations]:
            story.append(_para(f"- {text}", BODY))

    out = io.BytesIO()
    template = SimpleDocTemplate(
        out,
        pagesize=PAGE,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=_clean(doc.title),
        subject=_clean(doc.subtitle),
        author="FinSight",
        creator="FinSight",
        invariant=1,
    )
    template.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return out.getvalue()
