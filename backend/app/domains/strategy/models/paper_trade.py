from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class PaperTradeRecord(Base):
    """PostgreSQL persistence model for simulated S3-E paper trades (strictly read-only)."""

    __tablename__ = "paper_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="s3_e_long_only_h4_ai_metalabel")
    instrument: Mapped[str] = mapped_column(String(20), nullable=False, default="XAUUSD")
    side: Mapped[str] = mapped_column(String(8), nullable=False, default="BUY")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN")  # OPEN | CLOSED

    entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 5), nullable=False)
    stop_loss: Mapped[Decimal] = mapped_column(Numeric(18, 5), nullable=False)
    trailing_stop: Mapped[Decimal] = mapped_column(Numeric(18, 5), nullable=False)
    initial_risk_pts: Mapped[Decimal] = mapped_column(Numeric(18, 5), nullable=False)
    lots: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    risk_usd: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    ai_win_prob: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)

    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 5), nullable=True)
    exit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    realized_pnl_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    realized_r: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
