import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.repositories import add_candle
from app.domains.strategy.models import StrategySignalRecord
from app.domains.strategy.services import (
    StrategyValidationError,
    create_strategy,
    create_strategy_version,
    evaluate_strategy_version,
    update_strategy_status,
)
from app.domains.strategy.services.signal_evaluator import (
    StrategyEvaluationError,
)


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing signal integration tests."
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


class PostgreSQLStrategySignalTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.key = uuid4().hex
        self.source = f"signal-it-{self.key}"
        self.timestamp = datetime(
            2026, 1, 1, 12, 0, tzinfo=timezone.utc
        )

        async with TestSession() as session:
            async with session.begin():
                strategy = await create_strategy(
                    session,
                    name=f"Signal integration {self.key[:12]}",
                )
                self.strategy_id = strategy.id

                version = await create_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    instrument="XAUUSD",
                    timeframe="M1",
                    configuration={
                        "type": "moving_average_crossover",
                        "fast_period": 2,
                        "slow_period": 3,
                    },
                )
                self.version_id = version.id

                await update_strategy_status(
                    session,
                    strategy_id=self.strategy_id,
                    status="active",
                )

    async def seed_candles(self, closes, *, source=None):
        selected_source = source or self.source

        async with TestSession() as session:
            async with session.begin():
                for index, close in enumerate(closes):
                    price = Decimal(str(close))

                    candle = MarketCandle(
                        instrument="XAUUSD",
                        timeframe="1m",
                        timestamp=self.timestamp + timedelta(minutes=index),
                        open=price,
                        high=price,
                        low=price,
                        close=price,
                        volume=Decimal("1"),
                        source=selected_source,
                        is_complete=True,
                    )

                    await add_candle(session, candle)

    async def evaluate(self, *, source=None):
        async with TestSession() as session:
            async with session.begin():
                signal = await evaluate_strategy_version(
                    session,
                    strategy_id=self.strategy_id,
                    version=1,
                    source=source or self.source,
                )

                return (
                    signal.id,
                    signal.action,
                    signal.candle_id,
                    signal.fast_sma,
                    signal.slow_sma,
                )

    async def test_bullish_crossover_persists_buy_signal(self):
        await self.seed_candles([10, 9, 8, 9, 12])

        signal_id, action, candle_id, fast_sma, slow_sma = (
            await self.evaluate()
        )

        self.assertGreater(signal_id, 0)
        self.assertGreater(candle_id, 0)
        self.assertEqual(action, "BUY")
        self.assertGreater(fast_sma, slow_sma)

        async with TestSession() as session:
            persisted = await session.get(
                StrategySignalRecord,
                signal_id,
            )
            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.strategy_version_id, self.version_id)
            self.assertEqual(persisted.candle_id, candle_id)

    async def test_bearish_crossover_persists_sell_signal(self):
        await self.seed_candles([8, 9, 10, 9, 6])

        _, action, _, fast_sma, slow_sma = await self.evaluate()

        self.assertEqual(action, "SELL")
        self.assertLess(fast_sma, slow_sma)

    async def test_no_crossover_persists_hold_signal(self):
        await self.seed_candles([10, 11, 12, 13])

        _, action, _, fast_sma, slow_sma = await self.evaluate()

        self.assertEqual(action, "HOLD")
        self.assertGreater(fast_sma, slow_sma)

    async def test_repeated_evaluation_is_idempotent(self):
        await self.seed_candles([10, 9, 8, 9, 12])

        first = await self.evaluate()
        second = await self.evaluate()

        self.assertEqual(first, second)

        async with TestSession() as session:
            from sqlalchemy import select, func

            count = await session.scalar(
                select(func.count())
                .select_from(StrategySignalRecord)
                .where(
                    StrategySignalRecord.strategy_version_id == self.version_id,
                    StrategySignalRecord.candle_id == first[2],
                )
            )

            self.assertEqual(count, 1)

    async def test_source_isolation_prevents_cross_stream_evaluation(self):
        await self.seed_candles(
            [10, 9, 8, 9, 12],
            source=f"other-{self.key}",
        )

        async with TestSession() as session:
            with self.assertRaises(StrategyEvaluationError):
                async with session.begin():
                    await evaluate_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        version=1,
                        source=self.source,
                    )

    async def test_insufficient_candle_history_is_rejected(self):
        await self.seed_candles([10, 11, 12])

        async with TestSession() as session:
            with self.assertRaises(StrategyEvaluationError):
                async with session.begin():
                    await evaluate_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        version=1,
                        source=self.source,
                    )

    async def test_inactive_strategy_cannot_be_evaluated(self):
        await self.seed_candles([10, 9, 8, 9, 12])

        async with TestSession() as session:
            async with session.begin():
                await update_strategy_status(
                    session,
                    strategy_id=self.strategy_id,
                    status="paused",
                )

        async with TestSession() as session:
            with self.assertRaises(StrategyValidationError):
                async with session.begin():
                    await evaluate_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        version=1,
                        source=self.source,
                    )

    async def test_invalid_source_identifier_is_rejected(self):
        async with TestSession() as session:
            with self.assertRaises(StrategyValidationError):
                async with session.begin():
                    await evaluate_strategy_version(
                        session,
                        strategy_id=self.strategy_id,
                        version=1,
                        source="invalid/source",
                    )


if __name__ == "__main__":
    unittest.main()
