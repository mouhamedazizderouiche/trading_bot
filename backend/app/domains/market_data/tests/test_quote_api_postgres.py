import os
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domains.authentication.tests.api_auth import authenticate_test_client
from app.domains.market_data.models.quote import MarketQuote
from app.domains.market_data.services.quote_ingestion import ingest_quote
from app.infrastructure.database.session import get_auth_db, get_db
from app.main import app


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing quote API integration tests."
    )

test_url = base_url.set(database="xau_trading_test")


class MarketQuoteAPITests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.engine = create_async_engine(
            test_url, pool_pre_ping=True, poolclass=NullPool
        )
        self.TestSession = async_sessionmaker(
            bind=self.engine, expire_on_commit=False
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
        await authenticate_test_client(self.client, self.TestSession)

        self.source = f"quote-api-{uuid4().hex}"
        self.timestamp = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def insert_quote(self):
        quote = MarketQuote(
            instrument="XAUUSD",
            bid=Decimal("2650.12345678"),
            ask=Decimal("2650.22345678"),
            timestamp=self.timestamp,
            source=self.source,
            sequence=42,
        )
        async with self.TestSession() as session:
            async with session.begin():
                await ingest_quote(session, quote)

    async def test_latest_quote_returns_persisted_decimal_values(self):
        await self.insert_quote()

        response = await self.client.get(
            "/api/v1/market-data/quotes/latest",
            params={"instrument": "XAUUSD", "source": self.source},
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["instrument"], "XAUUSD")
        self.assertEqual(data["bid"], "2650.12345678")
        self.assertEqual(data["ask"], "2650.22345678")
        self.assertEqual(data["source"], self.source)
        self.assertEqual(data["sequence"], 42)

    async def test_latest_quote_returns_null_when_missing(self):
        response = await self.client.get(
            "/api/v1/market-data/quotes/latest",
            params={"instrument": "XAUUSD", "source": self.source},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json())

    async def test_invalid_instrument_is_rejected(self):
        response = await self.client.get(
            "/api/v1/market-data/quotes/latest",
            params={"instrument": "xau-usd", "source": self.source},
        )
        self.assertEqual(response.status_code, 422)

    async def test_unauthenticated_request_is_rejected(self):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.get(
                "/api/v1/market-data/quotes/latest",
                params={"instrument": "XAUUSD", "source": self.source},
            )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
