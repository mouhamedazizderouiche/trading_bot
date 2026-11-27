"""create persistent market quote storage

Revision ID: f4a8d2c91b60
Revises: e7f2c9a41d60
Create Date: 2026-11-12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f4a8d2c91b60"
down_revision: Union[str, Sequence[str], None] = "e7f2c9a41d60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "market_quotes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("bid", sa.Numeric(20, 8), nullable=False),
        sa.Column("ask", sa.Numeric(20, 8), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint(
            "instrument",
            "source",
            "timestamp",
            name="uq_market_quotes_stream_timestamp",
        ),
        sa.CheckConstraint(
            "instrument ~ '^[A-Z0-9_]{3,20}$'",
            name="ck_market_quotes_instrument_format",
        ),
        sa.CheckConstraint(
            "source = btrim(source) "
            "AND length(source) BETWEEN 1 AND 64 "
            "AND source !~ '[[:cntrl:]]'",
            name="ck_market_quotes_source",
        ),
        sa.CheckConstraint(
            "bid > 0 AND bid < 1000000000000 "
            "AND ask > 0 AND ask < 1000000000000",
            name="ck_market_quotes_prices_finite_positive",
        ),
        sa.CheckConstraint(
            "ask >= bid",
            name="ck_market_quotes_spread",
        ),
        sa.CheckConstraint(
            "sequence IS NULL OR sequence > 0",
            name="ck_market_quotes_sequence_positive",
        ),
    )


def downgrade() -> None:
    op.drop_table("market_quotes")
