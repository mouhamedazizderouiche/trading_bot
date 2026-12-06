from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class MarketCandleRecord(Base):
    """PostgreSQL persistence representation of a completed market candle."""

    __tablename__ = "market_candles"

    __table_args__ = (
        UniqueConstraint(
            "instrument",
            "timeframe",
            "source",
            "timestamp",
            name="uq_market_candles_stream_timestamp",
        ),
        CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_market_candles_instrument_format",
        ),
        CheckConstraint(
            "timeframe IN ('1m', '5m', '15m', '30m', '1h', '4h', '1d')",
            name="ck_market_candles_timeframe",
        ),
        CheckConstraint(
            "source = btrim(source) "
            "AND length(source) BETWEEN 1 AND 64 "
            "AND source !~ '[[:cntrl:]]'",
            name="ck_market_candles_source",
        ),
        CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0",
            name="ck_market_candles_positive_prices",
        ),
        CheckConstraint(
            "high >= GREATEST(open, close, low)",
            name="ck_market_candles_high_consistency",
        ),
        CheckConstraint(
            "low <= LEAST(open, close, high)",
            name="ck_market_candles_low_consistency",
        ),
        CheckConstraint(
            "volume >= 0",
            name="ck_market_candles_nonnegative_volume",
        ),
        CheckConstraint(
            "is_complete IS TRUE",
            name="ck_market_candles_complete_only",
        ),
        CheckConstraint(
            "broker_epoch_raw IS NULL OR broker_epoch_raw > 0",
            name="ck_market_candles_broker_epoch_raw_positive",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    instrument: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    timeframe: Mapped[str] = mapped_column(
        String(5),
        nullable=False,
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    open: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )
    high: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )
    low: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )
    close: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )
    volume: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    is_complete: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("TRUE"),
    )
    broker_epoch_raw: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    broker_server_tz: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
