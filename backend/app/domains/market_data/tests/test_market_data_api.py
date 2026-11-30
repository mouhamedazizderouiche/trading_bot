import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.authentication.tests.api_auth import (
    authenticate_test_client,
)
from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.services.candle_ingestion import ingest_candle
from app.infrastructure.database.session import get_auth_db, get_db
from app.main import app


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing API integration tests."
    )

test_url = base_url.set(database="xau_trading_test")


class MarketDataAPITests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.engine = create_async_engine(
            test_url,
            pool_pre_ping=True,
            poolclass=NullPool,
        )

        self.TestSession = async_sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
        )

        async def override_get_db():
            async with self.TestSession() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_auth_db] = override_get_db

        self.client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        )

        await authenticate_test_client(
            self.client,
            self.TestSession,
        )

        self.source = f"market-api-{uuid4().hex}"
        self.timestamp = datetime(
            2026, 11, 12, 12, 0, tzinfo=timezone.utc
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    def make_candle(self, minute):
        return MarketCandle(
            instrument="XAUUSD",
            timeframe="1m",
            timestamp=self.timestamp + timedelta(minutes=minute),
            open=Decimal("2650.00000000"),
            high=Decimal("2652.00000000"),
            low=Decimal("2649.00000000"),
            close=Decimal("2651.00000000"),
            volume=Decimal("10.00000000"),
            source=self.source,
            is_complete=True,
        )

    async def insert_candles(self, count=3):
        for minute in range(count):
            async with self.TestSession() as session:
                async with session.begin():
                    await ingest_candle(
                        session,
                        self.make_candle(minute),
                    )

    async def test_source_discovery_filters_by_minimum_candle_count(self):
        await self.insert_candles(3)

        response = await self.client.get(
            "/api/v1/market-data/sources",
            params={
                "instrument": "XAUUSD",
                "timeframe": "1m",
                "min_candles": 3,
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        source_record = next(
            (item for item in data if item["source"] == self.source),
            None,
        )
        self.assertIsNotNone(source_record)
        self.assertEqual(source_record["candle_count"], 3)
        self.assertIsNotNone(source_record["latest_candle_at"])

        insufficient = await self.client.get(
            "/api/v1/market-data/sources",
            params={
                "instrument": "XAUUSD",
                "timeframe": "1m",
                "min_candles": 4,
            },
        )

        self.assertEqual(insufficient.status_code, 200)
        self.assertNotIn(
            self.source,
            {item["source"] for item in insufficient.json()},
        )

    def params(self, **overrides):
        values = {
            "instrument": "XAUUSD",
            "timeframe": "1m",
            "source": self.source,
        }
        values.update(overrides)
        return values

    async def test_latest_candles_returns_newest_in_chronological_order(self):
        await self.insert_candles(3)

        response = await self.client.get(
            "/api/v1/market-data/candles/latest",
            params=self.params(limit=2),
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(len(data), 2)

        timestamps = [
            datetime.fromisoformat(item["timestamp"])
            for item in data
        ]
        self.assertEqual(timestamps, sorted(timestamps))

        expected = [
            self.timestamp + timedelta(minutes=1),
            self.timestamp + timedelta(minutes=2),
        ]
        self.assertEqual(timestamps, expected)

    async def test_historical_candles_returns_chronological_records(self):
        await self.insert_candles(3)

        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(limit=10),
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(len(data), 3)

        timestamps = [item["timestamp"] for item in data]
        self.assertEqual(timestamps, sorted(timestamps))

    async def test_source_isolation(self):
        await self.insert_candles(2)

        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(source="another-feed"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    async def test_latest_limit_is_respected(self):
        await self.insert_candles(4)

        response = await self.client.get(
            "/api/v1/market-data/candles/latest",
            params=self.params(limit=1),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

        actual_timestamp = datetime.fromisoformat(
            response.json()[0]["timestamp"]
        )

        self.assertEqual(
            actual_timestamp,
            self.timestamp + timedelta(minutes=3),
        )

    async def test_decimal_values_are_serialized_without_float_conversion(self):
        await self.insert_candles(1)

        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(),
        )

        self.assertEqual(response.status_code, 200)

        candle = response.json()[0]
        self.assertEqual(candle["open"], "2650.00000000")
        self.assertEqual(candle["close"], "2651.00000000")
        self.assertEqual(candle["volume"], "10.00000000")

    async def test_invalid_timeframe_is_rejected(self):
        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(timeframe="2m"),
        )

        self.assertEqual(response.status_code, 422)

    async def test_invalid_limit_is_rejected(self):
        response = await self.client.get(
            "/api/v1/market-data/candles/latest",
            params=self.params(limit=0),
        )

        self.assertEqual(response.status_code, 422)

    async def test_naive_timestamp_is_rejected(self):
        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(start="2026-11-12T12:00:00"),
        )

        self.assertEqual(response.status_code, 422)

    async def test_invalid_time_range_is_rejected(self):
        response = await self.client.get(
            "/api/v1/market-data/candles",
            params=self.params(
                start="2026-11-12T13:00:00Z",
                end="2026-11-12T12:00:00Z",
            ),
        )

        self.assertEqual(response.status_code, 422)

    async def test_unauthenticated_request_is_rejected(self):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get(
                "/api/v1/market-data/candles",
                params=self.params(),
            )

        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()

