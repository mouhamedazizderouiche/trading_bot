from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class MarketQuoteRecord(Base):
    __tablename__ = "market_quotes"

    __table_args__ = (
        UniqueConstraint(
            "instrument",
            "source",
            "timestamp",
            name="uq_market_quotes_stream_timestamp",
        ),
        CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_market_quotes_instrument_format",
        ),
        CheckConstraint(
            "source = btrim(source) "
            "AND length(source) BETWEEN 1 AND 64 "
            "AND source !~ '[[:cntrl:]]'",
            name="ck_market_quotes_source",
        ),
        CheckConstraint(
            "bid > 0 AND bid < 1000000000000 "
            "AND ask > 0 AND ask < 1000000000000",
            name="ck_market_quotes_prices_finite_positive",
        ),
        CheckConstraint(
            "ask >= bid",
            name="ck_market_quotes_spread",
        ),
        CheckConstraint(
            "sequence IS NULL OR sequence > 0",
            name="ck_market_quotes_sequence_positive",
        ),
        CheckConstraint(
            "broker_epoch_raw IS NULL OR broker_epoch_raw > 0",
            name="ck_market_quotes_broker_epoch_raw_positive",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    instrument: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    bid: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    ask: Mapped[Decimal] = mapped_column(
        Numeric(20, 8),
        nullable=False,
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    sequence: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    broker_epoch_raw: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    broker_server_tz: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
