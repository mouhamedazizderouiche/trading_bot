"""add administrator token version

Revision ID: a91d4e6c8b20
Revises: 27cea313c7ba
Create Date: 2026-11-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a91d4e6c8b20"
down_revision: Union[str, Sequence[str], None] = "27cea313c7ba"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "admin_credentials",
        sa.Column(
            "token_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_check_constraint(
        "ck_admin_credentials_token_version_nonnegative",
        "admin_credentials",
        "token_version >= 0",
    )


def downgrade() -> None:
    op.drop_column("admin_credentials", "token_version")
