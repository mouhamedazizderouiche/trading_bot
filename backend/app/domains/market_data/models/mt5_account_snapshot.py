from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, JSON, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class MT5AccountSnapshotRecord(Base):
    """Read-only broker account & open-positions snapshot reported by MetaTrader 5."""

    __tablename__ = "mt5_account_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    login: Mapped[int] = mapped_column(BigInteger, nullable=False)
    server: Mapped[str] = mapped_column(String(128), nullable=False)
    trade_mode: Mapped[str] = mapped_column(String(24), nullable=False)  # DEMO | CONTEST | REAL | UNKNOWN
    margin_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    leverage: Mapped[int] = mapped_column(Integer, nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    equity: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    margin: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    margin_free: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    profit: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    open_positions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    symbol_spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="mt5_bridge")
