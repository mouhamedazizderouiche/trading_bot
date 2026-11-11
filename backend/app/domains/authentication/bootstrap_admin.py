import asyncio
import getpass
import os
import sys

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.domains.authentication.models import AdminCredential
from app.domains.authentication.services.password_policy import (
    normalize_username,
    validate_password,
)
from app.domains.authentication.services.security import hash_password
from app.infrastructure.database.session import AsyncSessionLocal, DATABASE_URL


_ALLOWED_HOSTS = {"db", "localhost", "127.0.0.1", "::1"}
_ADVISORY_LOCK_KEY = 2026111001



def validate_database_target() -> str:
    if os.environ.get("APP_ENV", "").strip().lower() == "production":
        raise RuntimeError("Administrator bootstrap is disabled in production.")

    url = make_url(DATABASE_URL)

    if url.drivername != "postgresql+asyncpg":
        raise RuntimeError("Only the configured PostgreSQL async driver is supported.")

    if url.host not in _ALLOWED_HOSTS:
        raise RuntimeError("Refusing to provision against a non-local database host.")

    database = url.database

    if not database:
        raise RuntimeError("Database name is missing.")

    normalized = database.lower()

    if (
        normalized in {"postgres", "template0", "template1"}
        or normalized == "test"
        or normalized.startswith("test_")
        or normalized.endswith("_test")
        or "_test_" in normalized
    ):
        raise RuntimeError("Refusing to provision an administrator in a test/system database.")

    return database


def validate_username(username: str) -> str:
    return normalize_username(username)


async def provision_admin(username: str, password: str) -> None:
    password_hash = hash_password(password)

    async with AsyncSessionLocal() as session:
        async with session.begin():
            # Serialize bootstrap attempts, including when the table is empty.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:lock_key)"),
                {"lock_key": _ADVISORY_LOCK_KEY},
            )

            result = await session.execute(
                select(AdminCredential).where(AdminCredential.id == 1)
            )

            if result.scalar_one_or_none() is not None:
                raise RuntimeError(
                    "An administrator already exists. Bootstrap is permanently closed."
                )

            session.add(
                AdminCredential(
                    id=1,
                    username=username,
                    password_hash=password_hash,
                )
            )

            await session.flush()


async def main() -> int:
    try:
        database = validate_database_target()

        print("\nXAU Trading Platform - Initial Administrator Setup")
        print("--------------------------------------------------")
        print(f"Database: {database}")
        print("Host:     local PostgreSQL service")
        print("\nThis operation creates the installation's only administrator.")
        print("It cannot overwrite or reset an existing administrator.")

        confirmation = input(
            f"\nType the exact database name '{database}' to continue: "
        ).strip()

        if confirmation != database:
            print("Database confirmation did not match. No changes made.")
            return 1

        username = validate_username(
            input("\nAdministrator username: ")
        )

        password = getpass.getpass("Administrator password (hidden): ")
        confirmation_password = getpass.getpass("Confirm password (hidden): ")

        if password != confirmation_password:
            print("Passwords do not match. No changes made.")
            return 1

        validate_password(password, username)

        await provision_admin(username, password)

        print("\nAdministrator successfully created.")
        print("You can now sign in using the credentials you just configured.")
        return 0

    except (ValueError, RuntimeError) as exc:
        print(f"\nSetup refused: {exc}")
        return 1

    except SQLAlchemyError:
        print(
            "\nDatabase operation failed. Verify that migrations are applied "
            "and the configured database is available."
        )
        return 1

    except KeyboardInterrupt:
        print("\nSetup cancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))