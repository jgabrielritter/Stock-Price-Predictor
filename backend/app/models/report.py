"""Generated reports (Phase 7): the exact file that was produced, with how it was produced.

A report is a snapshot. The stored bytes are what was downloaded, and ``sha256`` (checked by the
database against the bytes) lets anyone confirm a file they hold is that report. The
parameters, the data-as-of date and the methodology and generator versions say how to produce
it again; regenerating later can give different values if the data changed since.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    LargeBinary,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Base

REPORT_TYPES = (
    "company_summary",
    "comparison",
    "portfolio",
    "security_risk",
    "portfolio_risk",
    "forecast",
)
FORMATS = ("csv", "xlsx", "pdf")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class GeneratedReport(Base):
    __tablename__ = "generated_reports"
    __table_args__ = (
        CheckConstraint(_in("report_type", REPORT_TYPES), name="report_type_allowed"),
        CheckConstraint(_in("file_format", FORMATS), name="file_format_allowed"),
        CheckConstraint("size_bytes = octet_length(content)", name="size_matches_content"),
        CheckConstraint("sha256 = encode(sha256(content), 'hex')", name="sha256_matches_content"),
        Index("ix_generated_reports_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    report_type: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    file_format: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text)
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_as_of: Mapped[date | None] = mapped_column(Date)
    methodology_version: Mapped[str | None] = mapped_column(Text)
    generator_version: Mapped[str] = mapped_column(Text)
    local_only: Mapped[bool] = mapped_column(Boolean)
    notices: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
