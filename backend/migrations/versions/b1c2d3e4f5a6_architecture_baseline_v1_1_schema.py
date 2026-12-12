"""Architecture Baseline v1.1 schema: 13 new tables, 3 modified tables, append-only triggers."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Retire conflicting ad-hoc tables (paper_trades, bot_execution_traces, legacy trading_sessions)
    op.execute("DROP TABLE IF EXISTS bot_execution_traces CASCADE")
    op.execute("DROP TABLE IF EXISTS paper_trades CASCADE")
    op.execute("DROP TABLE IF EXISTS trading_sessions CASCADE")

    # Add margin_mode & symbol_spec to mt5_account_snapshots for real hedging/spec telemetry
    op.add_column(
        "mt5_account_snapshots",
        sa.Column("margin_mode", sa.String(length=16), nullable=False, server_default="unknown"),
    )
    op.add_column(
        "mt5_account_snapshots",
        sa.Column("symbol_spec", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # 2. Create 13 new v1.1 tables
    op.create_table(
        "mt5_accounts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("trading_account_id", sa.Integer(), sa.ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("login", sa.BigInteger(), nullable=False),
        sa.Column("server", sa.String(length=128), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("margin_mode", sa.String(length=16), nullable=False),
        sa.Column("trade_mode", sa.String(length=16), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("login", "server", name="uq_mt5_accounts_login_server"),
        sa.CheckConstraint("margin_mode IN ('hedging', 'netting')", name="ck_mt5_accounts_margin_mode"),
        sa.CheckConstraint("trade_mode IN ('demo', 'contest', 'real')", name="ck_mt5_accounts_trade_mode"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_mt5_accounts_currency"),
    )

    op.create_table(
        "risk_profiles",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("risk_per_trade_fraction", sa.Numeric(20, 8), nullable=False),
        sa.Column("max_session_loss_fraction", sa.Numeric(20, 8), nullable=False),
        sa.Column("max_trades_per_session", sa.Integer(), nullable=False),
        sa.Column("max_concurrent_positions", sa.Integer(), nullable=False),
        sa.Column("max_slippage_points", sa.Numeric(20, 8), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "version", name="uq_risk_profiles_name_version"),
        sa.CheckConstraint("name IN ('conservative', 'balanced', 'aggressive')", name="ck_risk_profiles_name"),
        sa.CheckConstraint("risk_per_trade_fraction > 0 AND risk_per_trade_fraction <= 0.1", name="ck_risk_profiles_rpt"),
        sa.CheckConstraint("max_session_loss_fraction > 0 AND max_session_loss_fraction <= 0.5", name="ck_risk_profiles_msl"),
        sa.CheckConstraint("max_trades_per_session >= 1 AND max_concurrent_positions >= 1", name="ck_risk_profiles_counts"),
        sa.CheckConstraint("max_slippage_points >= 0 AND cooldown_seconds >= 0", name="ck_risk_profiles_slip_cool"),
    )

    op.create_table(
        "trading_sessions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("strategy_version_id", sa.Integer(), sa.ForeignKey("strategy_versions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("risk_profile_id", sa.BigInteger(), sa.ForeignKey("risk_profiles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("scheduled_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("late_start_tolerance_sec", sa.Integer(), server_default=sa.text("300"), nullable=False),
        sa.Column("budget_amount", sa.Numeric(20, 8), nullable=False),
        sa.Column("budget_currency", sa.String(length=3), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("end_policy", sa.String(length=32), nullable=False),
        sa.Column("grace_period_sec", sa.Integer(), server_default=sa.text("3600"), nullable=False),
        sa.Column("config_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("magic_number", sa.BigInteger(), nullable=False),
        sa.Column("consent_recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consent_text_version", sa.String(length=32), nullable=False),
        sa.Column("consent_actor", sa.String(length=64), nullable=False),
        sa.Column("end_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mt5_account_id", "magic_number", name="uq_trading_sessions_account_magic"),
        sa.CheckConstraint("mode IN ('mode1_own_strategy', 'mode2_platform_managed')", name="ck_trading_sessions_mode"),
        sa.CheckConstraint(
            "state IN ('CONFIGURED','SCHEDULED','RUNNING','CLOSING','COMPLETED','CANCELLED','HALTED','RECONCILING','CLOSE_FAILED')",
            name="ck_trading_sessions_state",
        ),
        sa.CheckConstraint("end_policy IN ('close_all', 'stop_opening_manage_to_exit')", name="ck_trading_sessions_end_policy"),
        sa.CheckConstraint("mode <> 'mode2_platform_managed' OR end_policy = 'close_all'", name="ck_trading_sessions_mode2_close_all"),
        sa.CheckConstraint("budget_amount >= 100", name="ck_trading_sessions_budget_min"),
        sa.CheckConstraint("budget_currency ~ '^[A-Z]{3}$'", name="ck_trading_sessions_currency"),
        sa.CheckConstraint("scheduled_end_at > scheduled_start_at", name="ck_trading_sessions_window"),
    )
    op.create_index(
        "uq_trading_sessions_reserving_account",
        "trading_sessions",
        ["mt5_account_id"],
        unique=True,
        postgresql_where=sa.text(
            "state IN ('SCHEDULED','RUNNING','CLOSING','HALTED','RECONCILING','CLOSE_FAILED')"
        ),
    )

    op.create_table(
        "session_transitions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("from_state", sa.String(length=24), nullable=True),
        sa.Column("to_state", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("broker_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_session_transitions_session_time", "session_transitions", ["session_id", "occurred_at"])

    op.create_table(
        "kill_flags",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("set_by", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleared_by", sa.String(length=64), nullable=True),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("scope IN ('platform', 'session')", name="ck_kill_flags_scope"),
        sa.CheckConstraint("kind IN ('stop_bot', 'emergency_stop')", name="ck_kill_flags_kind"),
        sa.CheckConstraint(
            "(scope = 'platform' AND session_id IS NULL) OR (scope = 'session' AND session_id IS NOT NULL)",
            name="ck_kill_flags_scope_session",
        ),
    )
    op.create_index(
        "uq_kill_flags_platform_kind",
        "kill_flags",
        ["kind"],
        unique=True,
        postgresql_where=sa.text("scope = 'platform'"),
    )
    op.create_index(
        "uq_kill_flags_session_kind",
        "kill_flags",
        ["session_id", "kind"],
        unique=True,
        postgresql_where=sa.text("scope = 'session'"),
    )

    op.create_table(
        "order_intents",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("parent_intent_id", sa.BigInteger(), sa.ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mt5_request_id", sa.BigInteger(), nullable=True),
        sa.Column("mt5_order_ticket", sa.BigInteger(), nullable=True),
        sa.Column("mt5_deal_ticket", sa.BigInteger(), nullable=True),
        sa.Column("mt5_position_id", sa.BigInteger(), nullable=True),
        sa.Column("mt5_retcode", sa.Integer(), nullable=True),
        sa.Column("raw_response_redacted", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_order_intents_idempotency_key"),
        sa.CheckConstraint("kind IN ('open', 'close', 'modify_sl', 'cancel')", name="ck_order_intents_kind"),
        sa.CheckConstraint(
            "status IN ('INTENT_RECORDED','SENDING','ACCEPTED','REJECTED','UNKNOWN','FILLED','PARTIAL','POSITION_RECONCILED','CLOSE_REQUESTED','CLOSED','EXPIRED')",
            name="ck_order_intents_status",
        ),
    )
    op.create_index("ix_order_intents_session_status", "order_intents", ["session_id", "status"])
    op.create_index("ix_order_intents_account_status", "order_intents", ["mt5_account_id", "status"])

    op.create_table(
        "intent_transitions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("intent_id", sa.BigInteger(), sa.ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("broker_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mt5_retcode", sa.Integer(), nullable=True),
        sa.Column("raw_response_redacted", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intent_transitions_intent_time", "intent_transitions", ["intent_id", "occurred_at"])

    op.create_table(
        "cost_estimates",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("total_cost_per_lot", sa.Numeric(20, 8), nullable=False),
        sa.Column("commission_per_lot", sa.Numeric(20, 8), nullable=False),
        sa.Column("commission_source", sa.String(length=32), nullable=False),
        sa.Column("commission_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("commission_confidence", sa.String(length=24), nullable=False),
        sa.Column("commission_mode", sa.String(length=16), nullable=False),
        sa.Column("slippage_per_lot", sa.Numeric(20, 8), nullable=False),
        sa.Column("slippage_source", sa.String(length=32), nullable=False),
        sa.Column("slippage_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("slippage_confidence", sa.String(length=24), nullable=False),
        sa.Column("conversion_rate", sa.Numeric(20, 8), nullable=False),
        sa.Column("conversion_rate_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("kind IN ('entry', 'exit')", name="ck_cost_estimates_kind"),
        sa.CheckConstraint("commission_mode IN ('open', 'close', 'both')", name="ck_cost_estimates_comm_mode"),
        sa.CheckConstraint("status IN ('VERIFIED', 'ESTIMATE_UNVERIFIED', 'UNRELIABLE')", name="ck_cost_estimates_status"),
        sa.CheckConstraint("total_cost_per_lot >= 0 AND commission_per_lot >= 0 AND slippage_per_lot >= 0 AND conversion_rate > 0", name="ck_cost_estimates_non_neg"),
    )

    op.create_table(
        "broker_deals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("deal_ticket", sa.BigInteger(), nullable=False),
        sa.Column("order_ticket", sa.BigInteger(), nullable=True),
        sa.Column("mt5_position_id", sa.BigInteger(), nullable=True),
        sa.Column("magic_number", sa.BigInteger(), nullable=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("volume", sa.Numeric(20, 8), nullable=False),
        sa.Column("price", sa.Numeric(20, 8), nullable=False),
        sa.Column("commission", sa.Numeric(20, 8), nullable=False),
        sa.Column("swap", sa.Numeric(20, 8), nullable=False),
        sa.Column("profit", sa.Numeric(20, 8), nullable=False),
        sa.Column("fee", sa.Numeric(20, 8), server_default=sa.text("0"), nullable=False),
        sa.Column("broker_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_deal_redacted", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mt5_account_id", "deal_ticket", name="uq_broker_deals_account_ticket"),
        sa.CheckConstraint("entry_type IN ('IN', 'OUT', 'INOUT', 'OUT_BY')", name="ck_broker_deals_entry_type"),
        sa.CheckConstraint("volume > 0 AND price > 0", name="ck_broker_deals_pos_vol_price"),
    )
    op.create_index("ix_broker_deals_session", "broker_deals", ["session_id", "broker_timestamp"])

    op.create_table(
        "position_cost_allocations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("position_id", sa.Integer(), sa.ForeignKey("positions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("broker_deal_id", sa.BigInteger(), sa.ForeignKey("broker_deals.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("entry_cost_allocated", sa.Numeric(20, 8), nullable=False),
        sa.Column("exit_cost_allocated", sa.Numeric(20, 8), nullable=False),
        sa.Column("closed_volume", sa.Numeric(20, 8), nullable=False),
        sa.Column("remaining_volume", sa.Numeric(20, 8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id", "broker_deal_id", name="uq_position_cost_alloc_pos_deal"),
    )

    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("trigger_reason", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("inputs_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("outcome IN ('in_progress', 'clean', 'discrepancies_found', 'failed')", name="ck_reconciliation_runs_outcome"),
    )

    op.create_table(
        "discrepancies",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("reconciliation_run_id", sa.BigInteger(), sa.ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("position_id", sa.Integer(), sa.ForeignKey("positions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("intent_id", sa.BigInteger(), sa.ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("kind", sa.String(length=48), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('open', 'resolved', 'escalated')", name="ck_discrepancies_status"),
        sa.CheckConstraint("severity IN ('warning', 'critical')", name="ck_discrepancies_severity"),
    )

    op.create_table(
        "worker_heartbeats",
        sa.Column("mt5_account_id", sa.BigInteger(), sa.ForeignKey("mt5_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("queue_depth", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("mt5_account_id"),
        sa.CheckConstraint("queue_depth >= 0", name="ck_worker_heartbeats_queue_depth"),
    )

    # 3. Modify 3 existing tables: positions, position_events, strategy_signals
    op.drop_constraint("ck_positions_stop_direction", "positions", type_="check")
    op.create_check_constraint(
        "ck_positions_original_stop_direction",
        "positions",
        "(side = 'buy' AND original_stop_loss < entry_price) OR (side = 'sell' AND original_stop_loss > entry_price)",
    )
    op.create_check_constraint(
        "ck_positions_monotonic_stop",
        "positions",
        "(side = 'buy' AND current_stop_loss >= original_stop_loss) OR (side = 'sell' AND current_stop_loss <= original_stop_loss)",
    )
    op.add_column("positions", sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True))
    op.add_column("positions", sa.Column("mt5_position_id", sa.BigInteger(), nullable=True))
    op.add_column("positions", sa.Column("opening_intent_id", sa.BigInteger(), sa.ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True))
    op.add_column("positions", sa.Column("close_reason", sa.String(length=48), nullable=True))
    op.add_column("positions", sa.Column("protection_status", sa.String(length=16), server_default="unverified", nullable=False))
    op.add_column("positions", sa.Column("entry_cost_estimate_id", sa.BigInteger(), sa.ForeignKey("cost_estimates.id", ondelete="RESTRICT"), nullable=True))
    op.add_column("positions", sa.Column("exit_cost_estimate_id", sa.BigInteger(), sa.ForeignKey("cost_estimates.id", ondelete="RESTRICT"), nullable=True))
    op.add_column("positions", sa.Column("actual_entry_cost", sa.Numeric(20, 8), nullable=True))
    op.add_column("positions", sa.Column("actual_exit_cost", sa.Numeric(20, 8), nullable=True))
    op.create_check_constraint(
        "ck_positions_protection_status",
        "positions",
        "protection_status IN ('unverified', 'confirmed')",
    )

    op.drop_constraint("ck_position_events_type", "position_events", type_="check")
    op.drop_constraint("ck_position_events_payload", "position_events", type_="check")
    op.drop_constraint("ck_position_events_realized_pnl_type", "position_events", type_="check")
    op.create_check_constraint(
        "ck_position_events_type",
        "position_events",
        "event_type IN ('opened','partially_closed','stop_loss_changed','closed','broker_sl_hit','broker_tp_hit','reconciled','discrepancy','cost_update')",
    )
    op.add_column("position_events", sa.Column("source", sa.String(length=16), server_default="platform", nullable=False))
    op.add_column("position_events", sa.Column("deal_ticket", sa.BigInteger(), nullable=True))
    op.add_column("position_events", sa.Column("intent_id", sa.BigInteger(), sa.ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True))
    op.create_check_constraint(
        "ck_position_events_source",
        "position_events",
        "source IN ('platform', 'broker')",
    )

    # strategy_signals: generalize SMA columns to JSONB indicators + proposed_stop_loss + reason
    op.add_column(
        "strategy_signals",
        sa.Column("indicators", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("strategy_signals", sa.Column("proposed_stop_loss", sa.Numeric(20, 8), nullable=True))
    op.execute(
        """
        UPDATE strategy_signals
        SET indicators = jsonb_build_object(
            'fast_sma', fast_sma,
            'slow_sma', slow_sma,
            'previous_fast_sma', previous_fast_sma,
            'previous_slow_sma', previous_slow_sma
        )
        """
    )
    op.drop_constraint("ck_strategy_signals_positive_averages", "strategy_signals", type_="check")
    op.drop_column("strategy_signals", "fast_sma")
    op.drop_column("strategy_signals", "slow_sma")
    op.drop_column("strategy_signals", "previous_fast_sma")
    op.drop_column("strategy_signals", "previous_slow_sma")
    op.create_check_constraint(
        "ck_strategy_signals_proposed_stop_positive",
        "strategy_signals",
        "proposed_stop_loss IS NULL OR proposed_stop_loss > 0",
    )

    # 4. Append-only immutability triggers
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_append_only_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Table % is append-only; UPDATE and DELETE are forbidden', TG_TABLE_NAME;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table_name in (
        "session_transitions",
        "intent_transitions",
        "cost_estimates",
        "broker_deals",
        "position_cost_allocations",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table_name}_append_only
            BEFORE UPDATE OR DELETE ON {table_name}
            FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
            """
        )

    # 5. Seed v1 risk_profiles and platform-scope kill_flags
    op.execute(
        """
        INSERT INTO risk_profiles (
            name, version, risk_per_trade_fraction, max_session_loss_fraction,
            max_trades_per_session, max_concurrent_positions, max_slippage_points, cooldown_seconds, is_active
        ) VALUES
            ('conservative', 1, 0.005, 0.02, 5,  1, 0.50, 120, true),
            ('balanced',     1, 0.010, 0.03, 10, 1, 0.80, 60,  true),
            ('aggressive',   1, 0.015, 0.05, 20, 2, 1.20, 30,  true);
        """
    )
    op.execute(
        """
        INSERT INTO kill_flags (scope, session_id, kind, is_active) VALUES
            ('platform', NULL, 'stop_bot', false),
            ('platform', NULL, 'emergency_stop', false);
        """
    )


def downgrade() -> None:
    for table_name in (
        "position_cost_allocations",
        "broker_deals",
        "cost_estimates",
        "intent_transitions",
        "session_transitions",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_append_only ON {table_name}")
    op.execute("DROP FUNCTION IF EXISTS prevent_append_only_mutation()")

    op.drop_constraint("ck_strategy_signals_proposed_stop_positive", "strategy_signals", type_="check")
    op.add_column("strategy_signals", sa.Column("fast_sma", sa.Numeric(20, 8), nullable=False, server_default="1"))
    op.add_column("strategy_signals", sa.Column("slow_sma", sa.Numeric(20, 8), nullable=False, server_default="1"))
    op.add_column("strategy_signals", sa.Column("previous_fast_sma", sa.Numeric(20, 8), nullable=False, server_default="1"))
    op.add_column("strategy_signals", sa.Column("previous_slow_sma", sa.Numeric(20, 8), nullable=False, server_default="1"))
    op.create_check_constraint(
        "ck_strategy_signals_positive_averages",
        "strategy_signals",
        "fast_sma > 0 AND slow_sma > 0 AND previous_fast_sma > 0 AND previous_slow_sma > 0",
    )
    op.drop_column("strategy_signals", "proposed_stop_loss")
    op.drop_column("strategy_signals", "indicators")

    op.drop_constraint("ck_position_events_source", "position_events", type_="check")
    op.drop_column("position_events", "intent_id")
    op.drop_column("position_events", "deal_ticket")
    op.drop_column("position_events", "source")
    op.drop_constraint("ck_position_events_type", "position_events", type_="check")
    op.create_check_constraint(
        "ck_position_events_type",
        "position_events",
        "event_type IN ('opened', 'partially_closed', 'stop_loss_changed', 'closed')",
    )

    op.drop_constraint("ck_positions_protection_status", "positions", type_="check")
    for col in (
        "actual_exit_cost",
        "actual_entry_cost",
        "exit_cost_estimate_id",
        "entry_cost_estimate_id",
        "protection_status",
        "close_reason",
        "opening_intent_id",
        "mt5_position_id",
        "session_id",
    ):
        op.drop_column("positions", col)
    op.drop_constraint("ck_positions_monotonic_stop", "positions", type_="check")
    op.drop_constraint("ck_positions_original_stop_direction", "positions", type_="check")
    op.create_check_constraint(
        "ck_positions_stop_direction",
        "positions",
        "(side = 'buy' AND original_stop_loss < entry_price AND current_stop_loss < entry_price) OR (side = 'sell' AND original_stop_loss > entry_price AND current_stop_loss > entry_price)",
    )

    for tbl in (
        "worker_heartbeats",
        "discrepancies",
        "reconciliation_runs",
        "position_cost_allocations",
        "broker_deals",
        "cost_estimates",
        "intent_transitions",
        "order_intents",
        "kill_flags",
        "session_transitions",
        "trading_sessions",
        "risk_profiles",
        "mt5_accounts",
    ):
        op.drop_table(tbl)

    op.drop_column("mt5_account_snapshots", "symbol_spec")
    op.drop_column("mt5_account_snapshots", "margin_mode")
