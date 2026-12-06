"""add nullable broker_epoch_raw and broker_server_tz audit columns to market_candles and market_quotes

Revision ID: d1a2b3c4e5f6
Revises: 9b6d2f4a81c3
Create Date: 2026-12-06
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1a2b3c4e5f6"
down_revision: Union[str, Sequence[str], None] = "9b6d2f4a81c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "market_candles",
        sa.Column("broker_epoch_raw", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "market_candles",
        sa.Column("broker_server_tz", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_market_candles_broker_epoch_raw_positive",
        "market_candles",
        "broker_epoch_raw IS NULL OR broker_epoch_raw > 0",
    )

    op.add_column(
        "market_quotes",
        sa.Column("broker_epoch_raw", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "market_quotes",
        sa.Column("broker_server_tz", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_market_quotes_broker_epoch_raw_positive",
        "market_quotes",
        "broker_epoch_raw IS NULL OR broker_epoch_raw > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_market_quotes_broker_epoch_raw_positive",
        "market_quotes",
        type_="check",
    )
    op.drop_column("market_quotes", "broker_server_tz")
    op.drop_column("market_quotes", "broker_epoch_raw")

    op.drop_constraint(
        "ck_market_candles_broker_epoch_raw_positive",
        "market_candles",
        type_="check",
    )
    op.drop_column("market_candles", "broker_server_tz")
    op.drop_column("market_candles", "broker_epoch_raw")
