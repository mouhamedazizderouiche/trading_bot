import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.infrastructure.database.base import Base

import app.domains.portfolio.models
import app.domains.authentication.models
import app.domains.strategy.models
import app.domains.market_data.models
import app.domains.execution.models


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def is_production():
    return os.getenv("APP_ENV", "").lower() == "production"


def run_migrations_offline():
    if is_production():
        raise RuntimeError(
            "Offline migrations are disabled in production because "
            "database identity and role assumptions cannot be verified."
        )

    url = os.environ["DATABASE_URL"]

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online():
    connectable = create_async_engine(
        os.environ["DATABASE_URL"],
        poolclass=pool.NullPool,
    )

    try:
        async with connectable.connect() as connection:
            if is_production():
                result = await connection.exec_driver_sql(
                    "SELECT session_user"
                )
                session_user = result.scalar_one()

                if session_user != "xau_migrator":
                    raise RuntimeError(
                        "Production migrations must authenticate as "
                        "xau_migrator; refusing to continue."
                    )

                await connection.exec_driver_sql(
                    "SET ROLE xau_owner"
                )
                await connection.commit()

                result = await connection.exec_driver_sql(
                    "SELECT current_user, session_user"
                )
                current_user, session_user = result.one()

                if (
                    current_user != "xau_owner"
                    or session_user != "xau_migrator"
                ):
                    raise RuntimeError(
                        "Production migration role verification failed."
                    )

                await connection.commit()

            await connection.run_sync(do_run_migrations)

    finally:
        await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
