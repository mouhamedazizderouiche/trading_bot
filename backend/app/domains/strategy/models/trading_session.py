from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class TradingSessionRecord(Base):
    """Demo/Simulation trading session following Architecture Baseline v1.1."""

    __tablename__ = "trading_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="s3_e_long_only_h4_ai_metalabel")
    instrument: Mapped[str] = mapped_column(String(20), nullable=False, default="XAUUSD")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="MODE_2_PLATFORM")
    risk_profile: Mapped[str] = mapped_column(String(24), nullable=False, default="Balanced")
    budget_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("10000.00"))
    risk_per_trade_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=Decimal("1.000"))
    max_session_loss_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=Decimal("3.000"))
    end_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="CLOSE_ALL")

    state: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    kill_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class BotExecutionTraceRecord(Base):
    """Append-only live AI bot execution trace for real-time shared-screen inspection."""

    __tablename__ = "bot_execution_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("trading_sessions.id", ondelete="CASCADE"), nullable=True
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    stage: Mapped[str] = mapped_column(String(32), nullable=False)  # MARKET_SCAN | AI_META | SESSION_GATE | RISK_ENGINE | EXECUTION | RECONCILE | SESSION_LIFECYCLE
    decision: Mapped[str] = mapped_column(String(32), nullable=False)  # PASS | BLOCK | HOLD | OPENED | TRAIL_UPDATED | CLOSED | STARTED | COMPLETED | EMERGENCY_STOP
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
