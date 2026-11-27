import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.repositories.quote_repository import (
    add_quote,
    get_latest_quote,
)


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing quote integration tests."
    )

test_url = base_url.set(database="xau_trading_test")

engine = create_async_engine(
    test_url,
    pool_pre_ping=True,
    poolclass=NullPool,
)

TestSession = async_sessionmaker(bind=engine, expire_on_commit=False)


class PostgreSQLQuoteRepositoryTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.source = f"quote-repo-{uuid4().hex}"
        self.timestamp = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)

    def make_quote(self, *, timestamp=None, bid="2650.12345678",
                   ask="2650.22345678", sequence=None, source=None):
        return MarketQuote(
            instrument="XAUUSD",
            bid=Decimal(bid),
            ask=Decimal(ask),
            timestamp=timestamp or self.timestamp,
            source=source or self.source,
            sequence=sequence,
        )

    async def test_persists_decimal_precision_and_all_fields(self):
        quote = self.make_quote(sequence=101)

        async with TestSession() as session:
            record = await add_quote(session, quote)
            await session.commit()
            record_id = record.id

        async with TestSession() as session:
            from app.domains.market_data.models.quote_record import (
                MarketQuoteRecord,
            )

            persisted = await session.get(MarketQuoteRecord, record_id)

            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.instrument, "XAUUSD")
            self.assertEqual(persisted.bid, Decimal("2650.12345678"))
            self.assertEqual(persisted.ask, Decimal("2650.22345678"))
            self.assertEqual(persisted.timestamp, self.timestamp)
            self.assertEqual(persisted.source, self.source)
            self.assertEqual(persisted.sequence, 101)

    async def test_latest_quote_is_scoped_to_instrument_and_source(self):
        older = self.make_quote()
        newer = self.make_quote(
            timestamp=self.timestamp + timedelta(seconds=1),
            bid="2651.00000000",
            ask="2651.10000000",
        )
        other_source = self.make_quote(
            source=f"other-{uuid4().hex}",
            timestamp=self.timestamp + timedelta(seconds=2),
        )

        async with TestSession() as session:
            await add_quote(session, older)
            await add_quote(session, newer)
            await add_quote(session, other_source)
            await session.commit()

        async with TestSession() as session:
            latest = await get_latest_quote(
                session, instrument="XAUUSD", source=self.source
            )
            self.assertIsNotNone(latest)
            self.assertEqual(latest.timestamp, newer.timestamp)
            self.assertEqual(latest.bid, newer.bid)

            missing = await get_latest_quote(
                session, instrument="XAUUSD", source="missing-feed"
            )
            self.assertIsNone(missing)

    async def test_duplicate_stream_timestamp_is_rejected(self):
        async with TestSession() as session:
            await add_quote(session, self.make_quote())
            await session.commit()

        async with TestSession() as session:
            with self.assertRaises(IntegrityError):
                await add_quote(session, self.make_quote())
            await session.rollback()

    async def test_database_rejects_invalid_spread(self):
        async with TestSession() as session:
            with self.assertRaises(IntegrityError):
                await session.execute(
                    text("""
                        INSERT INTO market_quotes
                            (instrument, bid, ask, timestamp, source, sequence)
                        VALUES
                            ('XAUUSD', 2651, 2650, :timestamp, :source, 1)
                    """),
                    {"timestamp": self.timestamp, "source": self.source},
                )
            await session.rollback()

    async def test_database_rejects_non_positive_sequence(self):
        async with TestSession() as session:
            with self.assertRaises(IntegrityError):
                await session.execute(
                    text("""
                        INSERT INTO market_quotes
                            (instrument, bid, ask, timestamp, source, sequence)
                        VALUES
                            ('XAUUSD', 2650, 2651, :timestamp, :source, 0)
                    """),
                    {"timestamp": self.timestamp, "source": self.source},
                )
            await session.rollback()


if __name__ == "__main__":
    unittest.main()
