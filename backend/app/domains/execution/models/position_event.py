from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class PositionEvent(Base):
    """Audit record for one position lifecycle operation."""

    __tablename__ = "position_events"

    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_position_events_idempotency_key",
        ),
        CheckConstraint(
            "event_type IN "
            "('opened', 'partially_closed', 'stop_loss_changed', 'closed')",
            name="ck_position_events_type",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 1 AND 100 "
            "AND idempotency_key = btrim(idempotency_key)",
            name="ck_position_events_idempotency_key",
        ),
        CheckConstraint(
            "commission <= 0",
            name="ck_position_events_financial_values",
        ),
        CheckConstraint(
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
        CheckConstraint(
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
        CheckConstraint(
            "(event_type IN ('opened', 'stop_loss_changed') "
            "AND realized_pnl = 0) OR "
            "(event_type IN ('partially_closed', 'closed'))",
            name="ck_position_events_realized_pnl_type",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    position_id: Mapped[int] = mapped_column(
        ForeignKey(
            "positions.id",
            name="fk_position_events_position_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    volume: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 8),
        nullable=True,
    )

    execution_price: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 8),
        nullable=True,
    )

    realized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    commission: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    swap: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    stop_loss_before: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 8),
        nullable=True,
    )

    stop_loss_after: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 8),
        nullable=True,
    )

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )