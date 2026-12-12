"""P0 Account-Level Daily Loss Cap: add account_daily_risk_states table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "account_daily_risk_states",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "mt5_account_id",
            sa.BigInteger(),
            sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("trading_day", sa.Date(), nullable=False),
        sa.Column("reset_timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("window_start_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_reset_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("daily_loss_limit_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("realized_net_pnl", sa.Numeric(20, 8), nullable=False, server_default="0"),
        sa.Column("floating_pnl", sa.Numeric(20, 8), nullable=False, server_default="0"),
        sa.Column("total_net_pnl", sa.Numeric(20, 8), nullable=False, server_default="0"),
        sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("lock_reason", sa.Text(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mt5_account_id", "trading_day", name="uq_account_daily_risk_acct_day"),
        sa.CheckConstraint("daily_loss_limit_amount > 0", name="ck_account_daily_risk_limit_pos"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_account_daily_risk_currency"),
        sa.CheckConstraint("next_reset_utc > window_start_utc", name="ck_account_daily_risk_window"),
    )
    op.create_index(
        "ix_account_daily_risk_acct_locked",
        "account_daily_risk_states",
        ["mt5_account_id", "is_locked"],
    )


def downgrade() -> None:
    op.drop_index("ix_account_daily_risk_acct_locked", table_name="account_daily_risk_states")
    op.drop_table("account_daily_risk_states")
