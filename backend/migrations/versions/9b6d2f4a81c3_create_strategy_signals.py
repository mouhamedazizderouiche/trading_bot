"""create persisted strategy signals

Revision ID: 9b6d2f4a81c3
Revises: f4a8d2c91b60
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9b6d2f4a81c3"
down_revision: Union[str, Sequence[str], None] = "f4a8d2c91b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "strategy_signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("strategy_version_id", sa.Integer(), nullable=False),
        sa.Column("candle_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=4), nullable=False),
        sa.Column("fast_sma", sa.Numeric(38, 16), nullable=False),
        sa.Column("slow_sma", sa.Numeric(38, 16), nullable=False),
        sa.Column("previous_fast_sma", sa.Numeric(38, 16), nullable=False),
        sa.Column("previous_slow_sma", sa.Numeric(38, 16), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('BUY', 'SELL', 'HOLD')",
            name="ck_strategy_signals_action",
        ),
        sa.CheckConstraint(
            "fast_sma > 0 AND slow_sma > 0 "
            "AND previous_fast_sma > 0 AND previous_slow_sma > 0",
            name="ck_strategy_signals_positive_averages",
        ),
        sa.UniqueConstraint(
            "strategy_version_id",
            "candle_id",
            name="uq_strategy_signals_version_candle",
        ),
        sa.ForeignKeyConstraint(
            ["strategy_version_id"],
            ["strategy_versions.id"],
            name="fk_strategy_signals_strategy_version_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candle_id"],
            ["market_candles.id"],
            name="fk_strategy_signals_candle_id",
            ondelete="RESTRICT",
        ),
    )

    op.create_index(
        "ix_strategy_signals_candle_id",
        "strategy_signals",
        ["candle_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_strategy_signals_candle_id",
        table_name="strategy_signals",
    )
    op.drop_table("strategy_signals")
