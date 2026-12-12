from datetime import datetime
from decimal import Decimal
from typing import Any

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
from sqlalchemy.dialects.postgresql import JSONB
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
            "proposed_stop_loss IS NULL OR proposed_stop_loss > 0",
            name="ck_strategy_signals_proposed_stop_positive",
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

    indicators: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    proposed_stop_loss: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 8),
        nullable=True,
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

    def _indicator_decimal(self, key: str) -> Decimal | None:
        raw = (self.indicators or {}).get(key)
        if raw is None:
            return None
        return Decimal(str(raw))

    def _set_indicator_decimal(self, key: str, value: Decimal | None) -> None:
        current = dict(self.indicators or {})
        if value is None:
            current.pop(key, None)
        else:
            current[key] = str(value)
        self.indicators = current

    @property
    def fast_sma(self) -> Decimal | None:
        return self._indicator_decimal("fast_sma")

    @fast_sma.setter
    def fast_sma(self, value: Decimal | None) -> None:
        self._set_indicator_decimal("fast_sma", value)

    @property
    def slow_sma(self) -> Decimal | None:
        return self._indicator_decimal("slow_sma")

    @slow_sma.setter
    def slow_sma(self, value: Decimal | None) -> None:
        self._set_indicator_decimal("slow_sma", value)

    @property
    def previous_fast_sma(self) -> Decimal | None:
        return self._indicator_decimal("previous_fast_sma")

    @previous_fast_sma.setter
    def previous_fast_sma(self, value: Decimal | None) -> None:
        self._set_indicator_decimal("previous_fast_sma", value)

    @property
    def previous_slow_sma(self) -> Decimal | None:
        return self._indicator_decimal("previous_slow_sma")

    @previous_slow_sma.setter
    def previous_slow_sma(self, value: Decimal | None) -> None:
        self._set_indicator_decimal("previous_slow_sma", value)
