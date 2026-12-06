"""Create trading_sessions and bot_execution_traces tables (Baseline v1.1 demo scope)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3a4b5c6d7e8"
down_revision: Union[str, Sequence[str], None] = "e2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trading_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("mode", sa.String(length=24), nullable=False),
        sa.Column("risk_profile", sa.String(length=24), nullable=False),
        sa.Column("budget_usd", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("risk_per_trade_pct", sa.Numeric(precision=6, scale=3), nullable=False),
        sa.Column("max_session_loss_pct", sa.Numeric(precision=6, scale=3), nullable=False),
        sa.Column("end_policy", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("kill_flag", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("scheduled_start", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=64), nullable=True),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_sessions_state", "trading_sessions", ["state"])

    op.create_table(
        "bot_execution_traces",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["trading_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bot_execution_traces_session_ts", "bot_execution_traces", ["session_id", "timestamp"])


def downgrade() -> None:
    op.drop_index("ix_bot_execution_traces_session_ts", table_name="bot_execution_traces")
    op.drop_table("bot_execution_traces")
    op.drop_index("ix_trading_sessions_state", table_name="trading_sessions")
    op.drop_table("trading_sessions")
