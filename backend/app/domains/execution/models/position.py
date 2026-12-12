from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class Position(Base):
    """Mutable current state of one trading position."""

    __tablename__ = "positions"

    __table_args__ = (
        CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_positions_instrument_format",
        ),
        CheckConstraint(
            "side IN ('buy', 'sell')",
            name="ck_positions_side",
        ),
        CheckConstraint(
            "status IN ('open', 'partially_closed', 'closed')",
            name="ck_positions_status",
        ),
        CheckConstraint(
            "quote_currency ~ '^[A-Z]{3}$' "
            "AND account_currency ~ '^[A-Z]{3}$'",
            name="ck_positions_currency_format",
        ),
        CheckConstraint(
            "contract_size > 0 "
            "AND quote_to_account_rate > 0 "
            "AND estimated_costs_per_lot >= 0",
            name="ck_positions_contract_and_conversion",
        ),
        CheckConstraint(
            "original_volume > 0 "
            "AND remaining_volume >= 0 "
            "AND remaining_volume <= original_volume",
            name="ck_positions_volume_bounds",
        ),
        CheckConstraint(
            "entry_price > 0 "
            "AND original_stop_loss > 0 "
            "AND current_stop_loss > 0",
            name="ck_positions_prices_positive",
        ),
        CheckConstraint(
            "(side = 'buy' AND original_stop_loss < entry_price) OR "
            "(side = 'sell' AND original_stop_loss > entry_price)",
            name="ck_positions_original_stop_direction",
        ),
        CheckConstraint(
            "(side = 'buy' AND current_stop_loss >= original_stop_loss) OR "
            "(side = 'sell' AND current_stop_loss <= original_stop_loss)",
            name="ck_positions_monotonic_stop",
        ),
        CheckConstraint(
            "initial_risk_amount > 0 AND remaining_risk_amount >= 0",
            name="ck_positions_risk_and_pnl",
        ),
        CheckConstraint(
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
        CheckConstraint(
            "status <> 'closed' OR remaining_risk_amount = 0",
            name="ck_positions_closed_risk_zero",
        ),
        CheckConstraint(
            "(status = 'open' AND remaining_volume = original_volume "
            "AND closed_at IS NULL) OR "
            "(status = 'partially_closed' AND remaining_volume > 0 "
            "AND remaining_volume < original_volume "
            "AND closed_at IS NULL) OR "
            "(status = 'closed' AND remaining_volume = 0 "
            "AND closed_at IS NOT NULL)",
            name="ck_positions_status_consistency",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    account_id: Mapped[int] = mapped_column(
        ForeignKey(
            "trading_accounts.id",
            name="fk_positions_account_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    strategy_version_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "strategy_versions.id",
            name="fk_positions_strategy_version_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )

    instrument: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    side: Mapped[str] = mapped_column(
        String(4),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="open",
        server_default="open",
    )

    quote_currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    account_currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    contract_size: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    quote_to_account_rate: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    estimated_costs_per_lot: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    original_volume: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    remaining_volume: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    entry_price: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    original_stop_loss: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    current_stop_loss: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    initial_risk_amount: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    remaining_risk_amount: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    realized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )

    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )