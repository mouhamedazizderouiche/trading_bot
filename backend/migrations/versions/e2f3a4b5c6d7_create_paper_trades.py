"""Create paper_trades table for read-only S3-E live paper trading."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2f3a4b5c6d7"
down_revision: Union[str, Sequence[str], None] = "d1a2b3c4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_trades",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=18, scale=5), nullable=False),
        sa.Column("stop_loss", sa.Numeric(precision=18, scale=5), nullable=False),
        sa.Column("trailing_stop", sa.Numeric(precision=18, scale=5), nullable=False),
        sa.Column("initial_risk_pts", sa.Numeric(precision=18, scale=5), nullable=False),
        sa.Column("lots", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("risk_usd", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("ai_win_prob", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column("entry_time", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("exit_price", sa.Numeric(precision=18, scale=5), nullable=True),
        sa.Column("exit_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_reason", sa.String(length=64), nullable=True),
        sa.Column("realized_pnl_usd", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("realized_r", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_paper_trades_status_entry_time", "paper_trades", ["status", "entry_time"])


def downgrade() -> None:
    op.drop_index("ix_paper_trades_status_entry_time", table_name="paper_trades")
    op.drop_table("paper_trades")
