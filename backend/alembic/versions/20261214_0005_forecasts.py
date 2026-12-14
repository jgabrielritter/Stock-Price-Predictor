"""Forecast runs, points and evaluations (Phase 6).

Adds ``forecast_runs`` (one stored run of one model for one target, with its as-of date,
training window, inputs, backtest, baseline verdict and limitations), ``forecast_points`` (the
forecast paths of the model and its baselines, intervals and scenarios) and
``forecast_evaluations`` (out-of-sample metrics per series). Forecasts are estimates; nothing
here is a reported fact. No rows are inserted.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("cik", sa.Text(), nullable=True),
        sa.Column("security_id", sa.BigInteger(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("frequency", sa.Text(), nullable=False),
        sa.Column("horizon", sa.SmallInteger(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("train_start", sa.Date(), nullable=False),
        sa.Column("train_end", sa.Date(), nullable=False),
        sa.Column("observations", sa.Integer(), nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("assumptions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("verdict_detail", sa.Text(), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("backtest", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(target = 'log_return' AND security_id IS NOT NULL AND cik IS NULL) OR (target <> 'log_return' AND cik IS NOT NULL AND security_id IS NULL)",
            name=op.f("ck_forecast_runs_subject_matches_target"),
        ),
        sa.CheckConstraint(
            "frequency IN ('quarterly', 'daily')", name=op.f("ck_forecast_runs_frequency_allowed")
        ),
        sa.CheckConstraint(
            "target IN ('revenue', 'net_income', 'log_return')",
            name=op.f("ck_forecast_runs_target_allowed"),
        ),
        sa.CheckConstraint(
            "verdict IN ('beats_baselines', 'does_not_beat_baseline', 'not_enough_evaluation')",
            name=op.f("ck_forecast_runs_verdict_allowed"),
        ),
        sa.CheckConstraint("horizon >= 1", name=op.f("ck_forecast_runs_horizon_positive")),
        sa.CheckConstraint(
            "train_start <= train_end AND train_end <= as_of",
            name=op.f("ck_forecast_runs_window_order"),
        ),
        sa.ForeignKeyConstraint(
            ["cik"],
            ["companies.cik"],
            name=op.f("fk_forecast_runs_cik_companies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["securities.id"],
            name=op.f("fk_forecast_runs_security_id_securities"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecast_runs")),
    )
    op.create_index("ix_forecast_runs_cik", "forecast_runs", ["cik"], unique=False)
    op.create_index("ix_forecast_runs_security_id", "forecast_runs", ["security_id"], unique=False)
    op.create_table(
        "forecast_evaluations",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("series", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("forecasts", sa.Integer(), nullable=False),
        sa.Column("origins", sa.Integer(), nullable=False),
        sa.Column("mae", sa.Double(), nullable=True),
        sa.Column("rmse", sa.Double(), nullable=True),
        sa.Column("bias", sa.Double(), nullable=True),
        sa.Column("mase", sa.Double(), nullable=True),
        sa.Column("mape", sa.Double(), nullable=True),
        sa.Column("mape_note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "forecasts >= 0 AND origins >= 0", name=op.f("ck_forecast_evaluations_counts_valid")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["forecast_runs.id"],
            name=op.f("fk_forecast_evaluations_run_id_forecast_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", "series", name=op.f("pk_forecast_evaluations")),
    )
    op.create_table(
        "forecast_points",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("series", sa.Text(), nullable=False),
        sa.Column("scenario", sa.Text(), nullable=False),
        sa.Column("step", sa.SmallInteger(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("target_label", sa.Text(), nullable=False),
        sa.Column("target_period_end", sa.Date(), nullable=True),
        sa.Column("point", sa.Double(), nullable=False),
        sa.Column("lower", sa.Double(), nullable=True),
        sa.Column("upper", sa.Double(), nullable=True),
        sa.CheckConstraint(
            "scenario IN ('base', 'bull', 'bear')", name=op.f("ck_forecast_points_scenario_allowed")
        ),
        sa.CheckConstraint(
            "(lower IS NULL AND upper IS NULL) OR lower <= upper",
            name=op.f("ck_forecast_points_interval_ordered"),
        ),
        sa.CheckConstraint("step >= 1", name=op.f("ck_forecast_points_step_positive")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["forecast_runs.id"],
            name=op.f("fk_forecast_points_run_id_forecast_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "run_id", "series", "scenario", "step", name=op.f("pk_forecast_points")
        ),
    )


def downgrade() -> None:
    op.drop_table("forecast_points")
    op.drop_table("forecast_evaluations")
    op.drop_index("ix_forecast_runs_security_id", table_name="forecast_runs")
    op.drop_index("ix_forecast_runs_cik", table_name="forecast_runs")
    op.drop_table("forecast_runs")
