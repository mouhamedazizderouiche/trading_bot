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

from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.models.quote_record import MarketQuoteRecord
from app.domains.market_data.services.quote_ingestion import (
    QuoteConflictError,
    QuoteOutOfOrderError,
    ingest_quote,
)


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing quote ingestion tests."
    )

test_url = base_url.set(database="xau_trading_test")

engine = create_async_engine(
    test_url,
    pool_pre_ping=True,
    poolclass=NullPool,
)

TestSession = async_sessionmaker(bind=engine, expire_on_commit=False)


class PostgreSQLQuoteIngestionTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.source = f"quote-ingest-{uuid4().hex}"
        self.timestamp = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)

    def make_quote(self, *, seconds=0, bid="2650.00000000",
                   ask="2650.10000000", sequence=None):
        return MarketQuote(
            instrument="XAUUSD",
            bid=Decimal(bid),
            ask=Decimal(ask),
            timestamp=self.timestamp + timedelta(seconds=seconds),
            source=self.source,
            sequence=sequence,
        )

    async def find_quote(self, timestamp):
        async with TestSession() as session:
            statement = select(MarketQuoteRecord).where(
                MarketQuoteRecord.instrument == "XAUUSD",
                MarketQuoteRecord.source == self.source,
                MarketQuoteRecord.timestamp == timestamp,
            )
            return await session.scalar(statement)

    async def test_insert_and_identical_retry_are_idempotent(self):
        quote = self.make_quote(sequence=10)

        async with TestSession() as session:
            async with session.begin():
                record, inserted = await ingest_quote(session, quote)
                record_id = record.id
                isolation = await session.scalar(
                    text("SHOW transaction_isolation")
                )
                self.assertTrue(inserted)
                self.assertEqual(isolation, "read committed")

        async with TestSession() as session:
            async with session.begin():
                retry, inserted = await ingest_quote(session, quote)
                self.assertFalse(inserted)
                self.assertEqual(retry.id, record_id)

        self.assertIsNotNone(await self.find_quote(self.timestamp))

    async def test_conflicting_retry_is_rejected(self):
        async with TestSession() as session:
            async with session.begin():
                await ingest_quote(session, self.make_quote())

        conflicting = self.make_quote(bid="2650.05000000")

        async with TestSession() as session:
            with self.assertRaises(QuoteConflictError):
                async with session.begin():
                    await ingest_quote(session, conflicting)

        persisted = await self.find_quote(self.timestamp)
        self.assertEqual(persisted.bid, Decimal("2650.00000000"))

    async def test_older_timestamp_is_rejected(self):
        async with TestSession() as session:
            async with session.begin():
                await ingest_quote(session, self.make_quote(seconds=2))

        async with TestSession() as session:
            with self.assertRaises(QuoteOutOfOrderError):
                async with session.begin():
                    await ingest_quote(session, self.make_quote(seconds=1))

        self.assertIsNone(
            await self.find_quote(self.timestamp + timedelta(seconds=1))
        )

    async def test_non_increasing_sequence_is_rejected(self):
        async with TestSession() as session:
            async with session.begin():
                await ingest_quote(
                    session, self.make_quote(seconds=1, sequence=20)
                )

        async with TestSession() as session:
            with self.assertRaises(QuoteOutOfOrderError):
                async with session.begin():
                    await ingest_quote(
                        session, self.make_quote(seconds=2, sequence=20)
                    )

    async def test_sequence_presence_cannot_change(self):
        async with TestSession() as session:
            async with session.begin():
                await ingest_quote(session, self.make_quote(sequence=1))

        async with TestSession() as session:
            with self.assertRaises(QuoteOutOfOrderError):
                async with session.begin():
                    await ingest_quote(session, self.make_quote(seconds=1))

    async def test_rollback_does_not_persist_quote(self):
        with self.assertRaisesRegex(RuntimeError, "force rollback"):
            async with TestSession() as session:
                async with session.begin():
                    await ingest_quote(session, self.make_quote())
                    raise RuntimeError("force rollback")

        self.assertIsNone(await self.find_quote(self.timestamp))

    async def test_transaction_is_required(self):
        async with TestSession() as session:
            with self.assertRaisesRegex(RuntimeError, "active transaction"):
                await ingest_quote(session, self.make_quote())

    async def test_concurrent_older_quote_waits_for_newer_commit(self):
        lock_held = asyncio.Event()
        release_lock = asyncio.Event()
        waiter_started = asyncio.Event()

        async def insert_newer_and_hold_lock():
            async with TestSession() as session:
                async with session.begin():
                    await ingest_quote(
                        session, self.make_quote(seconds=2)
                    )
                    lock_held.set()
                    await release_lock.wait()

        async def insert_older():
            await lock_held.wait()
            async with TestSession() as session:
                async with session.begin():
                    waiter_started.set()
                    await ingest_quote(session, self.make_quote(seconds=1))

        first = asyncio.create_task(insert_newer_and_hold_lock())
        second = None

        try:
            await asyncio.wait_for(lock_held.wait(), timeout=5)
            second = asyncio.create_task(insert_older())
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

            self.assertTrue(waiting, "Second transaction did not wait for advisory lock")
            release_lock.set()
            await asyncio.wait_for(first, timeout=5)

            with self.assertRaises(QuoteOutOfOrderError):
                await asyncio.wait_for(second, timeout=5)

        finally:
            release_lock.set()
            tasks = [first]
            if second is not None:
                tasks.append(second)
            await asyncio.gather(*tasks, return_exceptions=True)

        self.assertIsNotNone(
            await self.find_quote(self.timestamp + timedelta(seconds=2))
        )
        self.assertIsNone(await self.find_quote(self.timestamp + timedelta(seconds=1)))


if __name__ == "__main__":
    unittest.main()
