"""Generated reports (Phase 7).

Adds ``generated_reports``: each exported file (CSV, Excel or PDF) stored as produced, with its
parameters, data-as-of date, methodology and generator versions, any notices about withheld
values, and a SHA-256 the database checks against the stored bytes. No rows are inserted.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "generated_reports",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("report_type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("file_format", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_as_of", sa.Date(), nullable=True),
        sa.Column("methodology_version", sa.Text(), nullable=True),
        sa.Column("generator_version", sa.Text(), nullable=False),
        sa.Column("local_only", sa.Boolean(), nullable=False),
        sa.Column(
            "notices", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "file_format IN ('csv', 'xlsx', 'pdf')",
            name=op.f("ck_generated_reports_file_format_allowed"),
        ),
        sa.CheckConstraint(
            "report_type IN ('company_summary', 'comparison', 'portfolio', 'security_risk', 'portfolio_risk', 'forecast')",
            name=op.f("ck_generated_reports_report_type_allowed"),
        ),
        sa.CheckConstraint(
            "sha256 = encode(sha256(content), 'hex')",
            name=op.f("ck_generated_reports_sha256_matches_content"),
        ),
        sa.CheckConstraint(
            "size_bytes = octet_length(content)",
            name=op.f("ck_generated_reports_size_matches_content"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_generated_reports")),
    )
    op.create_index(
        "ix_generated_reports_created_at", "generated_reports", ["created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_generated_reports_created_at", table_name="generated_reports")
    op.drop_table("generated_reports")
