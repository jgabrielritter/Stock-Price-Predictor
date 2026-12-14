"""Reference rates for risk analytics.

Adds ``reference_rate_observations`` (the risk-free rate series behind Sharpe ratios and beta),
lets ingestion_runs record rate imports and refreshes, lets validation_results point at a rate
observation, and registers two rate sources:

* ``rate_csv_import``: a rate series the owner supplies as a CSV file. Enabled. Labelled
  user-provided everywhere it is shown; FinSight does not verify it against the publisher.
* ``fred``: FRED series observations (DTB3, the 3-month Treasury bill secondary-market rate).
  The adapter exists, but refresh refuses to run until FRED_API_KEY is set (the key lives only
  in the environment).

No rates are inserted by this migration.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

OLD_RUN_TYPES = (
    "run_type IS NULL OR run_type IN ('company_ingest', 'metadata_refresh', "
    "'facts_refresh', 'reprocess', 'ticker_map_refresh', 'price_import', 'price_refresh')"
)
NEW_RUN_TYPES = (
    "run_type IS NULL OR run_type IN ('company_ingest', 'metadata_refresh', "
    "'facts_refresh', 'reprocess', 'ticker_map_refresh', 'price_import', 'price_refresh', "
    "'rate_import', 'rate_refresh')"
)
OLD_SUBJECT_TYPES = (
    "subject_type IS NULL OR subject_type IN ('company', 'filing', 'raw_fact', "
    "'normalized_fact', 'source_document', 'security', 'market_price')"
)
NEW_SUBJECT_TYPES = (
    "subject_type IS NULL OR subject_type IN ('company', 'filing', 'raw_fact', "
    "'normalized_fact', 'source_document', 'security', 'market_price', 'reference_rate')"
)
SOURCES = "('rate_csv_import', 'fred')"


revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reference_rate_observations",
        sa.Column("series_code", sa.Text(), nullable=False),
        sa.Column("obs_date", sa.Date(), nullable=False),
        sa.Column("data_source_id", sa.SmallInteger(), nullable=False),
        sa.Column("value_percent", sa.Numeric(precision=9, scale=4), nullable=False),
        sa.Column("validation_status", sa.Text(), server_default="valid", nullable=False),
        sa.Column("ingestion_run_id", sa.BigInteger(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "series_code ~ '^[A-Z0-9_]{1,32}$'",
            name=op.f("ck_reference_rate_observations_series_code_format"),
        ),
        sa.CheckConstraint(
            "validation_status IN ('valid', 'warning')",
            name=op.f("ck_reference_rate_observations_validation_status_allowed"),
        ),
        sa.CheckConstraint(
            "value_percent BETWEEN -5 AND 30",
            name=op.f("ck_reference_rate_observations_value_plausible"),
        ),
        sa.ForeignKeyConstraint(
            ["data_source_id"],
            ["data_sources.id"],
            name=op.f("fk_reference_rate_observations_data_source_id_data_sources"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ingestion_run_id"],
            ["ingestion_runs.id"],
            name=op.f("fk_reference_rate_observations_ingestion_run_id_ingestion_runs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "series_code",
            "obs_date",
            "data_source_id",
            name=op.f("pk_reference_rate_observations"),
        ),
    )
    op.create_index(
        "ix_reference_rate_observations_source_date",
        "reference_rate_observations",
        ["data_source_id", "obs_date"],
        unique=False,
    )

    op.drop_constraint(op.f("ck_ingestion_runs_run_type_allowed"), "ingestion_runs", type_="check")
    op.create_check_constraint(
        op.f("ck_ingestion_runs_run_type_allowed"), "ingestion_runs", NEW_RUN_TYPES
    )
    op.drop_constraint(
        op.f("ck_validation_results_subject_type_allowed"), "validation_results", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_validation_results_subject_type_allowed"), "validation_results", NEW_SUBJECT_TYPES
    )

    data_sources = sa.table(
        "data_sources",
        sa.column("code", sa.Text),
        sa.column("provider", sa.Text),
        sa.column("source_name", sa.Text),
        sa.column("source_type", sa.Text),
        sa.column("enabled", sa.Boolean),
        sa.column("configuration", postgresql.JSONB),
    )
    # Reference metadata only. Credentials are never stored here.
    op.bulk_insert(
        data_sources,
        [
            {
                "code": "rate_csv_import",
                "provider": "Project owner (CSV file)",
                "source_name": "User-provided rate CSV",
                "source_type": "reference_rates",
                "enabled": True,
                "configuration": {
                    "implemented_phase": 5,
                    "user_provided": True,
                    "datasets": ["daily_rates"],
                    "units": "Percent per year, as supplied",
                    "license_summary": (
                        "Rates typed or exported by the owner. FinSight cannot check where "
                        "they came from or whether they are correct; the owner is responsible "
                        "for having the right to use them."
                    ),
                    "attribution": "User-provided rates (not verified by FinSight)",
                    "redistribution_allowed": False,
                },
            },
            {
                "code": "fred",
                "provider": "Federal Reserve Bank of St. Louis",
                "source_name": "FRED (Federal Reserve Economic Data)",
                "source_type": "reference_rates",
                "enabled": True,
                "configuration": {
                    "implemented_phase": 5,
                    "user_provided": False,
                    "datasets": ["DTB3"],
                    "series": {
                        "DTB3": (
                            "3-Month Treasury Bill Secondary Market Rate, Discount Basis "
                            "(percent, daily, not seasonally adjusted)"
                        )
                    },
                    "units": "Percent per year",
                    "base_urls": ["https://api.stlouisfed.org"],
                    "documentation_url": (
                        "https://fred.stlouisfed.org/docs/api/fred/series_observations.html"
                    ),
                    "required_settings": ["FRED_API_KEY"],
                    "license_summary": (
                        "FRED API terms of use apply. DTB3 is published by the Board of "
                        "Governors of the Federal Reserve System; cite the source when showing "
                        "it. Some FRED series carry third-party copyrights; DTB3 does not."
                    ),
                    "attribution": (
                        "Source: Board of Governors of the Federal Reserve System via FRED"
                    ),
                    "redistribution_allowed": False,
                },
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM ingestion_runs WHERE data_source_id IN "
        f"(SELECT id FROM data_sources WHERE code IN {SOURCES}) "
        "OR run_type IN ('rate_import', 'rate_refresh')"
    )
    op.execute("DELETE FROM validation_results WHERE subject_type = 'reference_rate'")
    op.drop_index(
        "ix_reference_rate_observations_source_date", table_name="reference_rate_observations"
    )
    op.drop_table("reference_rate_observations")
    op.execute(f"DELETE FROM data_sources WHERE code IN {SOURCES}")
    op.drop_constraint(
        op.f("ck_validation_results_subject_type_allowed"), "validation_results", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_validation_results_subject_type_allowed"), "validation_results", OLD_SUBJECT_TYPES
    )
    op.drop_constraint(op.f("ck_ingestion_runs_run_type_allowed"), "ingestion_runs", type_="check")
    op.create_check_constraint(
        op.f("ck_ingestion_runs_run_type_allowed"), "ingestion_runs", OLD_RUN_TYPES
    )
