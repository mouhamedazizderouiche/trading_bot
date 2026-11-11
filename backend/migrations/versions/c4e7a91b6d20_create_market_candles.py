"""create completed market candle storage

Revision ID: c4e7a91b6d20
Revises: a91d4e6c8b20
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e7a91b6d20"
down_revision: Union[str, Sequence[str], None] = "a91d4e6c8b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "market_candles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("timeframe", sa.String(length=5), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("high", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("low", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("close", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("volume", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column(
            "is_complete",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.UniqueConstraint(
            "instrument",
            "timeframe",
            "source",
            "timestamp",
            name="uq_market_candles_stream_timestamp",
        ),
        sa.CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_market_candles_instrument_format",
        ),
        sa.CheckConstraint(
            "timeframe IN ('1m', '5m', '15m', '30m', '1h', '4h', '1d')",
            name="ck_market_candles_timeframe",
        ),
        sa.CheckConstraint(
            "source = btrim(source) "
            "AND length(source) BETWEEN 1 AND 64 "
            "AND source !~ '[[:cntrl:]]'",
            name="ck_market_candles_source",
        ),
        sa.CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0",
            name="ck_market_candles_positive_prices",
        ),
        sa.CheckConstraint(
            "high >= GREATEST(open, close, low)",
            name="ck_market_candles_high_consistency",
        ),
        sa.CheckConstraint(
            "low <= LEAST(open, close, high)",
            name="ck_market_candles_low_consistency",
        ),
        sa.CheckConstraint(
            "volume >= 0",
            name="ck_market_candles_nonnegative_volume",
        ),
        sa.CheckConstraint(
            "is_complete IS TRUE",
            name="ck_market_candles_complete_only",
        ),
    )


def downgrade() -> None:
    op.drop_table("market_candles")
