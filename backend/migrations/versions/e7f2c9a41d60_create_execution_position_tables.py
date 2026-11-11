"""create execution position tables

Revision ID: e7f2c9a41d60
Revises: c4e7a91b6d20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7f2c9a41d60"
down_revision: Union[str, Sequence[str], None] = "c4e7a91b6d20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "positions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("strategy_version_id", sa.Integer(), nullable=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'open'"),
            nullable=False,
        ),
        sa.Column("quote_currency", sa.String(length=3), nullable=False),
        sa.Column("account_currency", sa.String(length=3), nullable=False),
        sa.Column("contract_size", sa.Numeric(20, 8), nullable=False),
        sa.Column("quote_to_account_rate", sa.Numeric(20, 8), nullable=False),
        sa.Column("estimated_costs_per_lot", sa.Numeric(20, 8), nullable=False),
        sa.Column("original_volume", sa.Numeric(20, 8), nullable=False),
        sa.Column("remaining_volume", sa.Numeric(20, 8), nullable=False),
        sa.Column("entry_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("original_stop_loss", sa.Numeric(20, 8), nullable=False),
        sa.Column("current_stop_loss", sa.Numeric(20, 8), nullable=False),
        sa.Column("initial_risk_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column("remaining_risk_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column(
            "realized_pnl",
            sa.Numeric(20, 8),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_positions_instrument_format",
        ),
        sa.CheckConstraint(
            "side IN ('buy', 'sell')",
            name="ck_positions_side",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'partially_closed', 'closed')",
            name="ck_positions_status",
        ),
        sa.CheckConstraint(
            "quote_currency ~ '^[A-Z]{3}$' "
            "AND account_currency ~ '^[A-Z]{3}$'",
            name="ck_positions_currency_format",
        ),
        sa.CheckConstraint(
            "contract_size > 0 "
            "AND quote_to_account_rate > 0 "
            "AND estimated_costs_per_lot >= 0",
            name="ck_positions_contract_and_conversion",
        ),
        sa.CheckConstraint(
            "original_volume > 0 "
            "AND remaining_volume >= 0 "
            "AND remaining_volume <= original_volume",
            name="ck_positions_volume_bounds",
        ),
        sa.CheckConstraint(
            "entry_price > 0 "
            "AND original_stop_loss > 0 "
            "AND current_stop_loss > 0",
            name="ck_positions_prices_positive",
        ),
        sa.CheckConstraint(
            "(side = 'buy' AND original_stop_loss < entry_price "
            "AND current_stop_loss < entry_price) OR "
            "(side = 'sell' AND original_stop_loss > entry_price "
            "AND current_stop_loss > entry_price)",
            name="ck_positions_stop_direction",
        ),
        sa.CheckConstraint(
            "initial_risk_amount > 0 AND remaining_risk_amount >= 0",
            name="ck_positions_risk_and_pnl",
        ),
        sa.CheckConstraint(
            "contract_size > -1000000000000 AND contract_size < 1000000000000 "
            "AND quote_to_account_rate > -1000000000000 "
            "AND quote_to_account_rate < 1000000000000 "
            "AND estimated_costs_per_lot > -1000000000000 "
            "AND estimated_costs_per_lot < 1000000000000 "
            "AND original_volume > -1000000000000 "
            "AND original_volume < 1000000000000 "
            "AND remaining_volume > -1000000000000 "
            "AND remaining_volume < 1000000000000 "
            "AND entry_price > -1000000000000 "
            "AND entry_price < 1000000000000 "
            "AND original_stop_loss > -1000000000000 "
            "AND original_stop_loss < 1000000000000 "
            "AND current_stop_loss > -1000000000000 "
            "AND current_stop_loss < 1000000000000 "
            "AND initial_risk_amount > -1000000000000 "
            "AND initial_risk_amount < 1000000000000 "
            "AND remaining_risk_amount > -1000000000000 "
            "AND remaining_risk_amount < 1000000000000 "
            "AND realized_pnl > -1000000000000 "
            "AND realized_pnl < 1000000000000",
            name="ck_positions_numeric_finite",
        ),
        sa.CheckConstraint(
            "status <> 'closed' OR remaining_risk_amount = 0",
            name="ck_positions_closed_risk_zero",
        ),
        sa.CheckConstraint(
            "(status = 'open' AND remaining_volume = original_volume "
            "AND closed_at IS NULL) OR "
            "(status = 'partially_closed' AND remaining_volume > 0 "
            "AND remaining_volume < original_volume "
            "AND closed_at IS NULL) OR "
            "(status = 'closed' AND remaining_volume = 0 "
            "AND closed_at IS NOT NULL)",
            name="ck_positions_status_consistency",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name="fk_positions_account_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["strategy_version_id"],
            ["strategy_versions.id"],
            name="fk_positions_strategy_version_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_positions_account_id",
        "positions",
        ["account_id"],
        unique=False,
    )
    op.create_index(
        "ix_positions_strategy_version_id",
        "positions",
        ["strategy_version_id"],
        unique=False,
    )

    op.create_table(
        "position_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("position_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("volume", sa.Numeric(20, 8), nullable=True),
        sa.Column("execution_price", sa.Numeric(20, 8), nullable=True),
        sa.Column(
            "realized_pnl",
            sa.Numeric(20, 8),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "commission",
            sa.Numeric(20, 8),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "swap",
            sa.Numeric(20, 8),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("stop_loss_before", sa.Numeric(20, 8), nullable=True),
        sa.Column("stop_loss_after", sa.Numeric(20, 8), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN "
            "('opened', 'partially_closed', 'stop_loss_changed', 'closed')",
            name="ck_position_events_type",
        ),
        sa.CheckConstraint(
            "length(idempotency_key) BETWEEN 1 AND 100 "
            "AND idempotency_key = btrim(idempotency_key)",
            name="ck_position_events_idempotency_key",
        ),
        sa.CheckConstraint(
            "commission <= 0",
            name="ck_position_events_financial_values",
        ),
        sa.CheckConstraint(
            "(volume IS NULL OR "
            "(volume > -1000000000000 AND volume < 1000000000000)) "
            "AND (execution_price IS NULL OR "
            "(execution_price > -1000000000000 "
            "AND execution_price < 1000000000000)) "
            "AND realized_pnl > -1000000000000 "
            "AND realized_pnl < 1000000000000 "
            "AND commission > -1000000000000 "
            "AND commission < 1000000000000 "
            "AND swap > -1000000000000 "
            "AND swap < 1000000000000 "
            "AND (stop_loss_before IS NULL OR "
            "(stop_loss_before > -1000000000000 "
            "AND stop_loss_before < 1000000000000)) "
            "AND (stop_loss_after IS NULL OR "
            "(stop_loss_after > -1000000000000 "
            "AND stop_loss_after < 1000000000000))",
            name="ck_position_events_numeric_finite",
        ),
        sa.CheckConstraint(
            "(event_type = 'opened' "
            "AND volume IS NOT NULL AND volume > 0 "
            "AND execution_price IS NOT NULL AND execution_price > 0 "
            "AND stop_loss_before IS NULL "
            "AND stop_loss_after IS NOT NULL AND stop_loss_after > 0) OR "
            "(event_type IN ('partially_closed', 'closed') "
            "AND volume IS NOT NULL AND volume > 0 "
            "AND execution_price IS NOT NULL AND execution_price > 0 "
            "AND stop_loss_before IS NULL AND stop_loss_after IS NULL) OR "
            "(event_type = 'stop_loss_changed' "
            "AND volume IS NULL AND execution_price IS NULL "
            "AND stop_loss_before IS NOT NULL AND stop_loss_before > 0 "
            "AND stop_loss_after IS NOT NULL AND stop_loss_after > 0)",
            name="ck_position_events_payload",
        ),
        sa.CheckConstraint(
            "(event_type IN ('opened', 'stop_loss_changed') "
            "AND realized_pnl = 0) OR "
            "(event_type IN ('partially_closed', 'closed'))",
            name="ck_position_events_realized_pnl_type",
        ),
        sa.ForeignKeyConstraint(
            ["position_id"],
            ["positions.id"],
            name="fk_position_events_position_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_position_events_idempotency_key",
        ),
    )

    op.create_index(
        "ix_position_events_position_id",
        "position_events",
        ["position_id"],
        unique=False,
    )

    # Position events are immutable audit records.
    op.execute("""
        CREATE FUNCTION prevent_position_event_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Position events are immutable; record a new event instead'
                USING ERRCODE = '55000';
        END;
        $$;
    """)

    op.execute("""
        CREATE TRIGGER trg_prevent_position_event_mutation
        BEFORE UPDATE OR DELETE ON position_events
        FOR EACH ROW
        EXECUTE FUNCTION prevent_position_event_mutation();
    """)

    op.execute("""
        CREATE TRIGGER trg_prevent_position_event_truncate
        BEFORE TRUNCATE ON position_events
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_position_event_mutation();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER IF EXISTS trg_prevent_position_event_truncate
        ON position_events
    """)

    op.execute("""
        DROP TRIGGER IF EXISTS trg_prevent_position_event_mutation
        ON position_events
    """)
    op.execute(
        "DROP FUNCTION IF EXISTS prevent_position_event_mutation()"
    )

    op.drop_index(
        "ix_position_events_position_id",
        table_name="position_events",
    )
    op.drop_table("position_events")

    op.drop_index(
        "ix_positions_strategy_version_id",
        table_name="positions",
    )
    op.drop_index(
        "ix_positions_account_id",
        table_name="positions",
    )
    op.drop_table("positions")
