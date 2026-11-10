"""enforce portfolio currency invariants

Revision ID: c8d41f6a2b90
Revises: 2af76ff22cec
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d41f6a2b90"
down_revision: Union[str, Sequence[str], None] = "2af76ff22cec"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_trading_accounts_currency_format",
        "trading_accounts",
        "currency ~ '^[A-Z]{3}$'",
    )

    op.create_check_constraint(
        "ck_ledger_entries_currency_format",
        "ledger_entries",
        "currency ~ '^[A-Z]{3}$'",
    )

    op.execute("""
        CREATE FUNCTION validate_ledger_account_currency()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        DECLARE
            account_currency VARCHAR(3);
        BEGIN
            SELECT currency
            INTO account_currency
            FROM trading_accounts
            WHERE id = NEW.account_id
            FOR SHARE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Trading account does not exist'
                    USING ERRCODE = '23503';
            END IF;

            IF NEW.currency <> account_currency THEN
                RAISE EXCEPTION
                    'Ledger currency must match trading account currency'
                    USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)

    op.execute("""
        CREATE TRIGGER trg_validate_ledger_currency
        BEFORE INSERT ON ledger_entries
        FOR EACH ROW
        EXECUTE FUNCTION validate_ledger_account_currency();
    """)

    # Account currency is immutable from creation.
    # This avoids snapshot-related races with concurrent ledger inserts.
    op.execute("""
        CREATE FUNCTION prevent_account_currency_change()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.currency IS DISTINCT FROM OLD.currency THEN
                RAISE EXCEPTION
                    'Account currency is immutable; create a new account instead'
                    USING ERRCODE = '55000';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)

    op.execute("""
        CREATE TRIGGER trg_prevent_account_currency_change
        BEFORE UPDATE OF currency ON trading_accounts
        FOR EACH ROW
        EXECUTE FUNCTION prevent_account_currency_change();
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_account_currency_change "
        "ON trading_accounts"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_validate_ledger_currency "
        "ON ledger_entries"
    )

    op.execute(
        "DROP FUNCTION IF EXISTS prevent_account_currency_change()"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS validate_ledger_account_currency()"
    )

    op.drop_constraint(
        "ck_ledger_entries_currency_format",
        "ledger_entries",
        type_="check",
    )
    op.drop_constraint(
        "ck_trading_accounts_currency_format",
        "trading_accounts",
        type_="check",
    )
