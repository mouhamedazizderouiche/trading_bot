import asyncio
import os
import unittest
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.strategy.models import StrategyVersion
from app.domains.strategy.services import (
    StrategyNotFoundError,
    StrategyValidationError,
    create_strategy,
    create_strategy_version,
    get_strategy,
    get_strategy_version,
    list_strategy_versions,
    update_strategy_status,
)


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing to run integration tests."
    )

engine = create_async_engine(
    base_url.set(database="xau_trading_test"),
    pool_pre_ping=True,
    poolclass=NullPool,
)

TestSession = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
)


class PostgreSQLStrategyTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.key = uuid4().hex

        async with TestSession() as session:
            async with session.begin():
                strategy = await create_strategy(
                    session,
                    name=f"Integration strategy {self.key[:12]}",
                    description="Strategy integration test",
                )
                self.strategy_id = strategy.id

    async def test_strategy_creation_and_normalization(self):
        async with TestSession() as session:
            strategy = await get_strategy(
                session,
                strategy_id=self.strategy_id,
            )
            self.assertEqual(strategy.status, "draft")
            self.assertEqual(strategy.name, f"Integration strategy {self.key[:12]}")

        async with TestSession() as session:
            async with session.begin():
                strategy = await create_strategy(
                    session,
                    name="  Normalized strategy  ",
                )
                strategy_id = strategy.id

        async with TestSession() as session:
            strategy = await get_strategy(session, strategy_id=strategy_id)
            self.assertEqual(strategy.name, "Normalized strategy")

    async def test_empty_name_is_rejected(self):
        async with TestSession() as session:
            with self.assertRaises(StrategyValidationError):
                await create_strategy(session, name="   ")

    async def test_missing_strategy_is_rejected(self):
        async with TestSession() as session:
            with self.assertRaises(StrategyNotFoundError):
                await get_strategy(session, strategy_id=2_147_483_647)

    async def test_versions_are_sequential_and_preserve_history(self):
        async with TestSession() as session:
            async with session.begin():
                first = await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument=" xauusd ",
                    timeframe="M15",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 5,
                        "slow_period": 20,
                    },
                )
                self.assertEqual(first.version, 1)
                self.assertEqual(first.instrument, "XAUUSD")

        async with TestSession() as session:
            async with session.begin():
                second = await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAUUSD",
                    timeframe="H1",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 10,
                        "slow_period": 30,
                    },
                )
                self.assertEqual(second.version, 2)

        async with TestSession() as session:
            versions = await list_strategy_versions(
                session,
                strategy_id=self.strategy_id,
            )
            self.assertEqual([v.version for v in versions], [2, 1])
            self.assertEqual(versions[1].timeframe, "15m")
            self.assertEqual(
                versions[1].configuration,
                {
                    "type": "moving_average_crossover",
                    "fast_period": 5,
                    "slow_period": 20,
                },
            )

    async def test_exact_version_lookup(self):
        async with TestSession() as session:
            async with session.begin():
                await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAUUSD",
                    timeframe="M5",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 5,
                    },
                )

        async with TestSession() as session:
            version = await get_strategy_version(
                session,
                strategy_id=self.strategy_id,
                version=1,
            )
            self.assertEqual(version.version, 1)
            self.assertEqual(
                version.configuration,
                {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 5,
                },
            )

    async def test_invalid_configuration_is_rejected(self):
        invalid_configurations = [
            [],
            "not-an-object",
            {"value": float("nan")},
            {"value": object()},
            {},
            {"type": "unsupported", "fast_period": 2, "slow_period": 5},
            {
                "type": "moving_average_crossover",
                "fast_period": True,
                "slow_period": 5,
            },
            {
                "type": "moving_average_crossover",
                "fast_period": 2.0,
                "slow_period": 5,
            },
            {
                "type": "moving_average_crossover",
                "fast_period": 5,
                "slow_period": 5,
            },
            {
                "type": "moving_average_crossover",
                "fast_period": 0,
                "slow_period": 5,
            },
            {
                "type": "moving_average_crossover",
                "fast_period": 2,
                "slow_period": 10001,
            },
            {
                "type": "moving_average_crossover",
                "fast_period": 2,
                "slow_period": 5,
                "unexpected": True,
            },
        ]

        for configuration in invalid_configurations:
            with self.subTest(configuration=type(configuration).__name__):
                async with TestSession() as session:
                    with self.assertRaises(StrategyValidationError):
                        async with session.begin():
                            await create_strategy_version(
                                session,
                                strategy_id=self.strategy_id,
                                instrument="XAUUSD",
                                timeframe="M5",
                                configuration=configuration,
                            )

    async def test_invalid_instrument_is_rejected(self):
        async with TestSession() as session:
            with self.assertRaises(StrategyValidationError):
                await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAU/USD",
                    timeframe="M5",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 5,
                    },
                )

    async def test_archived_strategy_rejects_new_versions(self):
        async with TestSession() as session:
            async with session.begin():
                await update_strategy_status(
                    session,
                    strategy_id=self.strategy_id,
                    status="archived",
                )

        async with TestSession() as session:
            with self.assertRaises(StrategyValidationError):
                async with session.begin():
                    await create_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        instrument="XAUUSD",
                        timeframe="M5",
                        configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 5,
                    },
                    )

    async def test_status_normalization(self):
        async with TestSession() as session:
            async with session.begin():
                strategy = await update_strategy_status(
                    session,
                    strategy_id=self.strategy_id,
                    status=" ACTIVE ",
                )
                self.assertEqual(strategy.status, "active")

    async def test_concurrent_version_creation(self):
        async def create_version(timeframe):
            async with TestSession() as session:
                async with session.begin():
                    version = await create_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        instrument="XAUUSD",
                        timeframe=timeframe,
                        configuration={
                            "type": "moving_average_crossover",
                            "fast_period": 2,
                            "slow_period": 5,
                        },
                    )
                    return version.version

        numbers = await asyncio.gather(
            create_version("M1"),
            create_version("M5"),
            create_version("M15"),
            create_version("H1"),
        )

        self.assertEqual(sorted(numbers), [1, 2, 3, 4])

        async with TestSession() as session:
            versions = await list_strategy_versions(
                session,
                strategy_id=self.strategy_id,
            )
            self.assertEqual(len(versions), 4)

    async def test_database_blocks_version_update(self):
        async with TestSession() as session:
            async with session.begin():
                version = await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAUUSD",
                    timeframe="M5",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 5,
                    },
                )
                version_id = version.id

        async with TestSession() as session:
            with self.assertRaises(DBAPIError):
                async with session.begin():
                    await session.execute(
                        text(
                            "UPDATE strategy_versions "
                            "SET timeframe = '1h' WHERE id = :id"
                        ),
                        {"id": version_id},
                    )

        async with TestSession() as session:
            persisted = await session.get(StrategyVersion, version_id)
            self.assertEqual(persisted.timeframe, "5m")

    async def test_database_blocks_version_delete(self):
        async with TestSession() as session:
            async with session.begin():
                version = await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAUUSD",
                    timeframe="M5",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 5,
                    },
                )
                version_id = version.id

        async with TestSession() as session:
            with self.assertRaises(DBAPIError):
                async with session.begin():
                    await session.execute(
                        text("DELETE FROM strategy_versions WHERE id = :id"),
                        {"id": version_id},
                    )

        async with TestSession() as session:
            persisted = await session.get(StrategyVersion, version_id)
            self.assertIsNotNone(persisted)


if __name__ == "__main__":
    unittest.main()
