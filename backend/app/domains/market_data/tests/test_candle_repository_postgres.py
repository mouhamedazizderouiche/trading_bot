import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.repositories import (
    add_candle,
    get_candle,
    list_candles,
)


# Never allow integration tests to connect to the development database.
base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing to run integration tests."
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


class PostgreSQLCandleRepositoryTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.key = uuid4().hex
        self.source = f"it-{self.key}"
        self.timestamp = datetime(
            2026, 1, 1, 12, 0, tzinfo=timezone.utc
        )

    def make_candle(
        self,
        *,
        timestamp=None,
        source=None,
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
            source=source or self.source,
            is_complete=True,
        )

    async def test_candle_is_persisted_with_decimal_precision(self):
        candle = self.make_candle()

        async with TestSession() as session:
            record = await add_candle(session, candle)
            await session.commit()
            record_id = record.id

        async with TestSession() as session:
            from app.domains.market_data.models.candle_record import (
                MarketCandleRecord,
            )

            persisted = await session.get(MarketCandleRecord, record_id)

            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.instrument, "XAUUSD")
            self.assertEqual(persisted.timeframe, "1m")
            self.assertEqual(persisted.timestamp, self.timestamp)
            self.assertEqual(persisted.open, Decimal("2350.00000000"))
            self.assertEqual(persisted.high, Decimal("2351.00000000"))
            self.assertEqual(persisted.low, Decimal("2349.00000000"))
            self.assertEqual(persisted.close, Decimal("2350.25000000"))
            self.assertEqual(persisted.volume, Decimal("12.50000000"))
            self.assertEqual(persisted.source, self.source)
            self.assertIs(persisted.is_complete, True)

    async def test_exact_lookup_uses_complete_stream_key(self):
        first = self.make_candle()
        second_source = f"other-{self.key}"

        async with TestSession() as session:
            await add_candle(session, first)
            await add_candle(
                session,
                self.make_candle(source=second_source),
            )
            await session.commit()

        async with TestSession() as session:
            found = await get_candle(
                session,
                instrument="XAUUSD",
                timeframe="1m",
                source=self.source,
                timestamp=self.timestamp,
            )
            other = await get_candle(
                session,
                instrument="XAUUSD",
                timeframe="1m",
                source=second_source,
                timestamp=self.timestamp,
            )
            missing = await get_candle(
                session,
                instrument="XAUUSD",
                timeframe="1m",
                source=f"missing-{self.key}",
                timestamp=self.timestamp,
            )

            self.assertIsNotNone(found)
            self.assertIsNotNone(other)
            self.assertNotEqual(found.id, other.id)
            self.assertIsNone(missing)

    async def test_list_is_chronological_and_respects_range_and_limit(self):
        timestamps = [
            self.timestamp + timedelta(minutes=minute)
            for minute in (3, 1, 2, 4)
        ]

        async with TestSession() as session:
            for timestamp in timestamps:
                await add_candle(
                    session,
                    self.make_candle(timestamp=timestamp),
                )
            await session.commit()

        async with TestSession() as session:
            records = await list_candles(
                session,
                instrument="XAUUSD",
                timeframe="1m",
                source=self.source,
                start=self.timestamp + timedelta(minutes=1),
                end=self.timestamp + timedelta(minutes=4),
                limit=2,
            )

            self.assertEqual(
                [record.timestamp for record in records],
                [
                    self.timestamp + timedelta(minutes=1),
                    self.timestamp + timedelta(minutes=2),
                ],
            )

    async def test_duplicate_stream_timestamp_is_rejected(self):
        async with TestSession() as session:
            await add_candle(session, self.make_candle())
            await session.commit()

        async with TestSession() as session:
            with self.assertRaises(IntegrityError):
                await add_candle(session, self.make_candle())

            await session.rollback()

    async def test_invalid_range_and_limit_are_rejected(self):
        async with TestSession() as session:
            with self.assertRaises(ValueError):
                await list_candles(
                    session,
                    instrument="XAUUSD",
                    timeframe="1m",
                    source=self.source,
                    start=self.timestamp,
                    end=self.timestamp,
                )

            for invalid_limit in (0, -1, 5001, True, 1.5):
                with self.subTest(limit=invalid_limit):
                    with self.assertRaises(ValueError):
                        await list_candles(
                            session,
                            instrument="XAUUSD",
                            timeframe="1m",
                            source=self.source,
                            limit=invalid_limit,
                        )

    async def test_database_rejects_incomplete_candle(self):
        async with TestSession() as session:
            with self.assertRaises(DBAPIError):
                await session.execute(
                    text("""
                        INSERT INTO market_candles (
                            instrument,
                            timeframe,
                            timestamp,
                            open,
                            high,
                            low,
                            close,
                            volume,
                            source,
                            is_complete
                        )
                        VALUES (
                            'XAUUSD',
                            '1m',
                            :timestamp,
                            2350.0,
                            2351.0,
                            2349.0,
                            2350.5,
                            1.0,
                            :source,
                            FALSE
                        )
                    """),
                    {
                        "timestamp": self.timestamp,
                        "source": self.source,
                    },
                )

            await session.rollback()


if __name__ == "__main__":
    unittest.main()
