"""Create mt5_account_snapshots table for real read-only MT5 broker account telemetry."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "f3a4b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mt5_account_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("login", sa.BigInteger(), nullable=False),
        sa.Column("server", sa.String(length=128), nullable=False),
        sa.Column("trade_mode", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("leverage", sa.Integer(), nullable=False),
        sa.Column("balance", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("equity", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("margin", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("margin_free", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("profit", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("open_positions", sa.JSON(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mt5_account_snapshots_reported_at", "mt5_account_snapshots", ["reported_at"])


def downgrade() -> None:
    op.drop_index("ix_mt5_account_snapshots_reported_at", table_name="mt5_account_snapshots")
    op.drop_table("mt5_account_snapshots")
