from decimal import Decimal
import os
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.database.session import get_db
from app.main import app


base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing bridge integration tests."
    )

test_url = base_url.set(database="xau_trading_test")


class MT5BridgeAPITests(unittest.IsolatedAsyncioTestCase):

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

        self.previous_token = os.environ.get("MT5_BRIDGE_TOKEN")
        self.token = "test-bridge-token-" + uuid4().hex
        os.environ["MT5_BRIDGE_TOKEN"] = self.token

        self.client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        )

        self.source = "mt5-test-" + uuid4().hex
        self.payload = {
            "instrument": "XAUUSD",
            "bid": "2650.12345",
            "ask": "2650.22345",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": self.source,
        }

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()

        if self.previous_token is None:
            os.environ.pop("MT5_BRIDGE_TOKEN", None)
        else:
            os.environ["MT5_BRIDGE_TOKEN"] = self.previous_token

        await self.engine.dispose()

    async def post_quote(self, payload=None, token=None):
        headers = {}

        if token is not None:
            headers["X-MT5-Bridge-Token"] = token

        return await self.client.post(
            "/api/v1/market-data/quotes/ingest",
            json=payload if payload is not None else self.payload,
            headers=headers,
        )

    async def test_valid_quote_is_persisted(self):
        response = await self.post_quote(
            token=self.token,
        )

        self.assertEqual(response.status_code, 201)

        data = response.json()

        self.assertTrue(data["inserted"])
        self.assertEqual(data["quote"]["instrument"], "XAUUSD")
        self.assertEqual(Decimal(data["quote"]["bid"]), Decimal("2650.12345000"))
        self.assertEqual(Decimal(data["quote"]["ask"]), Decimal("2650.22345000"))

    async def test_identical_retry_is_idempotent(self):
        first = await self.post_quote(token=self.token)
        second = await self.post_quote(token=self.token)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(first.json()["inserted"])
        self.assertFalse(second.json()["inserted"])

    async def test_missing_token_is_rejected(self):
        response = await self.post_quote()

        self.assertEqual(response.status_code, 401)

    async def test_invalid_token_is_rejected(self):
        response = await self.post_quote(token="incorrect-token")

        self.assertEqual(response.status_code, 401)

    async def test_stale_quote_is_rejected(self):
        payload = dict(self.payload)
        payload["timestamp"] = (
            datetime.now(timezone.utc) - timedelta(seconds=30)
        ).isoformat()

        response = await self.post_quote(
            payload,
            self.token,
        )

        self.assertEqual(response.status_code, 422)

    async def test_future_quote_is_rejected(self):
        payload = dict(self.payload)
        payload["timestamp"] = (
            datetime.now(timezone.utc) + timedelta(seconds=10)
        ).isoformat()

        response = await self.post_quote(
            payload,
            self.token,
        )

        self.assertEqual(response.status_code, 422)

    async def test_invalid_price_is_rejected(self):
        payload = dict(self.payload)
        payload["bid"] = "2700.00"
        payload["ask"] = "2600.00"

        response = await self.post_quote(
            payload,
            self.token,
        )

        self.assertEqual(response.status_code, 422)

    async def test_unknown_payload_fields_are_rejected(self):
        payload = dict(self.payload)
        payload["login"] = "must-not-be-accepted"

        response = await self.post_quote(
            payload,
            self.token,
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()


