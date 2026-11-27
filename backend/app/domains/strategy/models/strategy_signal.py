from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class StrategySignalRecord(Base):
    """Immutable evaluation result linked to one version and one candle."""

    __tablename__ = "strategy_signals"

    __table_args__ = (
        UniqueConstraint(
            "strategy_version_id",
            "candle_id",
            name="uq_strategy_signals_version_candle",
        ),
        CheckConstraint(
            "action IN ('BUY', 'SELL', 'HOLD')",
            name="ck_strategy_signals_action",
        ),
        CheckConstraint(
            "fast_sma > 0 AND slow_sma > 0 "
            "AND previous_fast_sma > 0 AND previous_slow_sma > 0",
            name="ck_strategy_signals_positive_averages",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    strategy_version_id: Mapped[int] = mapped_column(
        ForeignKey(
            "strategy_versions.id",
            name="fk_strategy_signals_strategy_version_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    candle_id: Mapped[int] = mapped_column(
        ForeignKey(
            "market_candles.id",
            name="fk_strategy_signals_candle_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    action: Mapped[str] = mapped_column(
        String(4),
        nullable=False,
    )

    fast_sma: Mapped[Decimal] = mapped_column(
        Numeric(38, 16),
        nullable=False,
    )

    slow_sma: Mapped[Decimal] = mapped_column(
        Numeric(38, 16),
        nullable=False,
    )

    previous_fast_sma: Mapped[Decimal] = mapped_column(
        Numeric(38, 16),
        nullable=False,
    )

    previous_slow_sma: Mapped[Decimal] = mapped_column(
        Numeric(38, 16),
        nullable=False,
    )

    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
