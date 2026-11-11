import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.candle_record import MarketCandleRecord
from app.domains.market_data.services.candle_ingestion import (
    CandleConflictError,
    CandleOutOfOrderError,
    ingest_candle,
)


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing ingestion integration tests."
    )

test_url = base_url.set(database="xau_trading_test")

engine = create_async_engine(
    test_url,
    pool_pre_ping=True,
    poolclass=NullPool,
)

TestSession = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
)


class PostgreSQLCandleIngestionTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.source = f"ingest-it-{uuid4().hex}"
        self.timestamp = datetime(
            2026, 1, 1, 12, 0, tzinfo=timezone.utc
        )

    def make_candle(
        self,
        *,
        timestamp=None,
        close=Decimal("2350.25000000"),
    ):
        return MarketCandle(
            instrument="XAUUSD",
            timeframe="1m",
            timestamp=timestamp or self.timestamp,
            open=Decimal("2350.00000000"),
            high=max(Decimal("2351.00000000"), close),
            low=Decimal("2349.00000000"),
            close=close,
            volume=Decimal("12.50000000"),
            source=self.source,
            is_complete=True,
        )

    async def find_candle(self, timestamp):
        async with TestSession() as session:
            statement = select(MarketCandleRecord).where(
                MarketCandleRecord.instrument == "XAUUSD",
                MarketCandleRecord.timeframe == "1m",
                MarketCandleRecord.source == self.source,
                MarketCandleRecord.timestamp == timestamp,
            )
            return await session.scalar(statement)

    async def test_insert_and_identical_retry_are_idempotent(self):
        candle = self.make_candle()

        async with TestSession() as session:
            async with session.begin():
                record, inserted = await ingest_candle(session, candle)
                record_id = record.id

                isolation = await session.scalar(
                    text("SHOW transaction_isolation")
                )

                self.assertTrue(inserted)
                self.assertEqual(isolation, "read committed")

        async with TestSession() as session:
            async with session.begin():
                retry_record, inserted = await ingest_candle(
                    session, candle
                )

                self.assertFalse(inserted)
                self.assertEqual(retry_record.id, record_id)

        persisted = await self.find_candle(self.timestamp)
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.id, record_id)

    async def test_conflicting_retry_is_rejected(self):
        async with TestSession() as session:
            async with session.begin():
                await ingest_candle(session, self.make_candle())

        conflicting = self.make_candle(
            close=Decimal("2350.75000000")
        )

        async with TestSession() as session:
            with self.assertRaises(CandleConflictError):
                async with session.begin():
                    await ingest_candle(session, conflicting)

        persisted = await self.find_candle(self.timestamp)
        self.assertIsNotNone(persisted)
        self.assertEqual(
            persisted.close,
            Decimal("2350.25000000"),
        )

    async def test_older_candle_is_rejected(self):
        newer_time = self.timestamp + timedelta(minutes=2)

        async with TestSession() as session:
            async with session.begin():
                await ingest_candle(
                    session,
                    self.make_candle(timestamp=newer_time),
                )

        async with TestSession() as session:
            with self.assertRaises(CandleOutOfOrderError):
                async with session.begin():
                    await ingest_candle(
                        session,
                        self.make_candle(timestamp=self.timestamp),
                    )

        self.assertIsNotNone(await self.find_candle(newer_time))
        self.assertIsNone(await self.find_candle(self.timestamp))

    async def test_rollback_does_not_persist_candle(self):
        with self.assertRaisesRegex(RuntimeError, "force rollback"):
            async with TestSession() as session:
                async with session.begin():
                    await ingest_candle(
                        session,
                        self.make_candle(),
                    )
                    raise RuntimeError("force rollback")

        self.assertIsNone(await self.find_candle(self.timestamp))

    async def test_transaction_is_required(self):
        async with TestSession() as session:
            with self.assertRaisesRegex(
                RuntimeError, "active transaction"
            ):
                await ingest_candle(session, self.make_candle())

    async def test_concurrent_older_candle_waits_for_newer_commit(self):
        newer_time = self.timestamp + timedelta(minutes=2)
        lock_held = asyncio.Event()
        release_lock = asyncio.Event()
        waiter_started = asyncio.Event()

        async def insert_newer_and_hold_lock():
            async with TestSession() as session:
                async with session.begin():
                    await ingest_candle(
                        session,
                        self.make_candle(timestamp=newer_time),
                    )
                    lock_held.set()
                    await release_lock.wait()

        async def insert_older():
            await lock_held.wait()

            async with TestSession() as session:
                async with session.begin():
                    waiter_started.set()
                    await ingest_candle(
                        session,
                        self.make_candle(timestamp=self.timestamp),
                    )

        first_task = asyncio.create_task(insert_newer_and_hold_lock())
        second_task = None

        try:
            await asyncio.wait_for(lock_held.wait(), timeout=5)

            second_task = asyncio.create_task(insert_older())
            await asyncio.wait_for(waiter_started.wait(), timeout=5)

            deadline = asyncio.get_running_loop().time() + 5
            waiting = False

            while asyncio.get_running_loop().time() < deadline:
                async with TestSession() as observer:
                    waiting = await observer.scalar(
                        text("""
                            SELECT EXISTS (
                                SELECT 1
                                FROM pg_stat_activity
                                WHERE wait_event_type = 'Lock'
                                  AND wait_event = 'advisory'
                                  AND state = 'active'
                            )
                        """)
                    )

                if waiting:
                    break

                await asyncio.sleep(0.02)

            self.assertTrue(
                waiting,
                "Second transaction never entered advisory-lock wait",
            )

            release_lock.set()
            await asyncio.wait_for(first_task, timeout=5)

            with self.assertRaises(CandleOutOfOrderError):
                await asyncio.wait_for(second_task, timeout=5)

        finally:
            release_lock.set()

            tasks = [first_task]
            if second_task is not None:
                tasks.append(second_task)

            await asyncio.gather(*tasks, return_exceptions=True)

        self.assertIsNotNone(await self.find_candle(newer_time))
        self.assertIsNone(await self.find_candle(self.timestamp))


if __name__ == "__main__":
    unittest.main()
