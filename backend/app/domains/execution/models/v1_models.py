"""Architecture Baseline v1.1 SQLAlchemy ORM models for MT5 execution, sessions, kill switch & reconciliation."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class MT5AccountRecord(Base):
    __tablename__ = "mt5_accounts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trading_account_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True
    )
    login: Mapped[int] = mapped_column(BigInteger, nullable=False)
    server: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    margin_mode: Mapped[str] = mapped_column(String(16), nullable=False)  # hedging | netting
    trade_mode: Mapped[str] = mapped_column(String(16), nullable=False)  # demo | contest | real
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RiskProfileRecord(Base):
    __tablename__ = "risk_profiles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_per_trade_fraction: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    max_session_loss_fraction: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    max_trades_per_session: Mapped[int] = mapped_column(Integer, nullable=False)
    max_concurrent_positions: Mapped[int] = mapped_column(Integer, nullable=False)
    max_slippage_points: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TradingSessionV1Record(Base):
    __tablename__ = "trading_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument: Mapped[str] = mapped_column(String(20), nullable=False)
    strategy_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("strategy_versions.id", ondelete="RESTRICT"), nullable=True
    )
    risk_profile_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("risk_profiles.id", ondelete="RESTRICT"), nullable=False
    )
    scheduled_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    late_start_tolerance_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    budget_amount: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    budget_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    end_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    grace_period_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    magic_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    consent_recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consent_text_version: Mapped[str] = mapped_column(String(32), nullable=False)
    consent_actor: Mapped[str] = mapped_column(String(64), nullable=False)
    end_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SessionTransitionRecord(Base):
    __tablename__ = "session_transitions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=False
    )
    from_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_state: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    broker_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KillFlagRecord(Base):
    __tablename__ = "kill_flags"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)  # platform | session
    session_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # stop_bot | emergency_stop
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    set_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cleared_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrderIntentRecord(Base):
    __tablename__ = "order_intents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=False
    )
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # open | close | modify_sl | cancel
    parent_intent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    mt5_request_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_order_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_deal_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_position_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_retcode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_response_redacted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class IntentTransitionRecord(Base):
    __tablename__ = "intent_transitions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    intent_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    broker_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mt5_retcode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_response_redacted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class CostEstimateRecord(Base):
    __tablename__ = "cost_estimates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    instrument: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    total_cost_per_lot: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    commission_per_lot: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    commission_source: Mapped[str] = mapped_column(String(32), nullable=False)
    commission_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    commission_confidence: Mapped[str] = mapped_column(String(24), nullable=False)
    commission_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    slippage_per_lot: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    slippage_source: Mapped[str] = mapped_column(String(32), nullable=False)
    slippage_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    slippage_confidence: Mapped[str] = mapped_column(String(24), nullable=False)
    conversion_rate: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    conversion_rate_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BrokerDealRecord(Base):
    __tablename__ = "broker_deals"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True
    )
    deal_ticket: Mapped[int] = mapped_column(BigInteger, nullable=False)
    order_ticket: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mt5_position_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    magic_number: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    instrument: Mapped[str] = mapped_column(String(20), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    commission: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    swap: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    profit: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False, default=Decimal("0"))
    broker_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_deal_redacted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PositionCostAllocationRecord(Base):
    __tablename__ = "position_cost_allocations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    position_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="RESTRICT"), nullable=False
    )
    broker_deal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("broker_deals.id", ondelete="RESTRICT"), nullable=False
    )
    entry_cost_allocated: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    exit_cost_allocated: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    closed_volume: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    remaining_volume: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ReconciliationRunRecord(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True
    )
    trigger_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    inputs_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class DiscrepancyRecord(Base):
    __tablename__ = "discrepancies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reconciliation_run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("reconciliation_runs.id", ondelete="RESTRICT"), nullable=False
    )
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("trading_sessions.id", ondelete="RESTRICT"), nullable=True
    )
    position_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="RESTRICT"), nullable=True
    )
    intent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("order_intents.id", ondelete="RESTRICT"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkerHeartbeatRecord(Base):
    __tablename__ = "worker_heartbeats"

    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="CASCADE"), primary_key=True
    )
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    queue_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)


class AccountDailyRiskStateRecord(Base):
    """Persistent cross-session daily account loss cap & lock state scoped by (mt5_account_id, trading_day)."""

    __tablename__ = "account_daily_risk_states"
    __table_args__ = (
        UniqueConstraint("mt5_account_id", "trading_day", name="uq_account_daily_risk_acct_day"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mt5_account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("mt5_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    trading_day: Mapped[date] = mapped_column(Date, nullable=False)
    reset_timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    window_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_reset_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    daily_loss_limit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    realized_net_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False, default=Decimal("0"))
    floating_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False, default=Decimal("0"))
    total_net_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False, default=Decimal("0"))
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    lock_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reconciled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
