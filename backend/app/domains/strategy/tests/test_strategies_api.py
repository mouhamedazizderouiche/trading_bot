import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.routes import strategies as strategies_route
from app.domains.authentication.tests.api_auth import authenticate_test_client
from app.domains.market_data.models.candle import MarketCandle
from app.domains.market_data.models.candle_record import MarketCandleRecord
from app.domains.market_data.repositories import add_candle
from app.domains.strategy.models import (
    Strategy,
    StrategyVersion,
    StrategySignalRecord,
)
from app.infrastructure.database.session import get_auth_db, get_db
from app.main import app


# Never allow API tests to use the development database.
base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing to run API tests."
    )

test_url = base_url.set(database="xau_trading_test")


class StrategyAPITests(unittest.IsolatedAsyncioTestCase):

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

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def _create_strategy(self):
        response = await self.client.post(
            "/api/v1/strategies",
            json={
                "name": f"Strategy API {uuid4().hex}",
                "description": "API integration test",
            },
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    async def test_create_strategy_and_persist(self):
        name = f"API create {uuid4().hex}"

        response = await self.client.post(
            "/api/v1/strategies",
            json={"name": name, "description": "Test strategy"},
        )

        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["name"], name)
        self.assertEqual(data["description"], "Test strategy")
        self.assertEqual(data["status"], "draft")
        self.assertIsInstance(data["id"], int)

        async with self.TestSession() as session:
            persisted = await session.get(Strategy, data["id"])

        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.name, name)

    async def test_list_strategies(self):
        strategy = await self._create_strategy()

        response = await self.client.get("/api/v1/strategies")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            any(item["id"] == strategy["id"] for item in response.json())
        )

    async def test_get_existing_strategy(self):
        strategy = await self._create_strategy()

        response = await self.client.get(
            f"/api/v1/strategies/{strategy['id']}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], strategy["id"])

    async def test_missing_strategy_returns_404(self):
        response = await self.client.get(
            "/api/v1/strategies/2147483647"
        )

        self.assertEqual(response.status_code, 404)

    async def test_invalid_strategy_input_returns_422(self):
        response = await self.client.post(
            "/api/v1/strategies",
            json={"name": "   "},
        )

        self.assertEqual(response.status_code, 422)

    async def test_create_version_and_preserve_configuration(self):
        strategy = await self._create_strategy()
        configuration = {
            "type": "moving_average_crossover",
            "fast_period": 5,
            "slow_period": 20,
        }

        response = await self.client.post(
            f"/api/v1/strategies/{strategy['id']}/versions",
            json={
                "instrument": "xauusd",
                "timeframe": "M15",
                "configuration": configuration,
            },
        )

        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["strategy_id"], strategy["id"])
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["instrument"], "XAUUSD")
        self.assertEqual(data["timeframe"], "15m")
        self.assertEqual(data["configuration"], configuration)

        async with self.TestSession() as session:
            persisted = await session.get(StrategyVersion, data["id"])

        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.configuration, configuration)

    async def test_versions_are_sequential_and_listed_newest_first(self):
        strategy = await self._create_strategy()
        endpoint = f"/api/v1/strategies/{strategy['id']}/versions"

        first = await self.client.post(
            endpoint,
            json={
                "instrument": "XAUUSD",
                "timeframe": "M5",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 5,
                },
            },
        )
        second = await self.client.post(
            endpoint,
            json={
                "instrument": "XAUUSD",
                "timeframe": "M5",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 3,
                    "slow_period": 8,
                },
            },
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.json()["version"], 1)
        self.assertEqual(second.json()["version"], 2)

        response = await self.client.get(endpoint)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["version"] for item in response.json()],
            [2, 1],
        )

    async def test_get_exact_strategy_version(self):
        strategy = await self._create_strategy()

        created = await self.client.post(
            f"/api/v1/strategies/{strategy['id']}/versions",
            json={
                "instrument": "XAUUSD",
                "timeframe": "H1",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 5,
                },
            },
        )
        self.assertEqual(created.status_code, 201)

        response = await self.client.get(
            f"/api/v1/strategies/{strategy['id']}/versions/1"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], created.json()["id"])
        self.assertEqual(response.json()["version"], 1)

    async def test_missing_version_returns_404(self):
        strategy = await self._create_strategy()

        response = await self.client.get(
            f"/api/v1/strategies/{strategy['id']}/versions/99"
        )

        self.assertEqual(response.status_code, 404)

    async def test_invalid_version_input_returns_422(self):
        strategy = await self._create_strategy()

        response = await self.client.post(
            f"/api/v1/strategies/{strategy['id']}/versions",
            json={
                "instrument": "invalid instrument",
                "timeframe": "M15",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 5,
                },
            },
        )

        self.assertEqual(response.status_code, 422)

    async def test_update_strategy_status(self):
        strategy = await self._create_strategy()

        response = await self.client.patch(
            f"/api/v1/strategies/{strategy['id']}/status",
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "active")

        async with self.TestSession() as session:
            persisted = await session.get(Strategy, strategy["id"])

        self.assertEqual(persisted.status, "active")

    async def test_archived_strategy_cannot_receive_new_version(self):
        strategy = await self._create_strategy()

        status_response = await self.client.patch(
            f"/api/v1/strategies/{strategy['id']}/status",
            json={"status": "archived"},
        )
        self.assertEqual(status_response.status_code, 200)

        response = await self.client.post(
            f"/api/v1/strategies/{strategy['id']}/versions",
            json={
                "instrument": "XAUUSD",
                "timeframe": "M15",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 5,
                },
            },
        )

        self.assertEqual(response.status_code, 422)

    async def test_failed_creation_rolls_back_transaction(self):
        name = f"API rollback {uuid4().hex}"
        original_create = strategies_route.create_strategy

        async def create_then_fail(session, *, name, description=None):
            await original_create(
                session,
                name=name,
                description=description,
            )
            raise RuntimeError("Simulated failure")

        transport = ASGITransport(
            app=app,
            raise_app_exceptions=False,
        )

        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers=self.client.headers,
        ) as client:
            with patch.object(
                strategies_route,
                "create_strategy",
                new=create_then_fail,
            ):
                response = await client.post(
                    "/api/v1/strategies",
                    json={"name": name},
                )

        self.assertEqual(response.status_code, 500)

        async with self.TestSession() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(Strategy)
                .where(Strategy.name == name)
            )

        self.assertEqual(count, 0)


    async def _create_active_version_for_evaluation(self):
        strategy = await self._create_strategy()

        version_response = await self.client.post(
            f"/api/v1/strategies/{strategy['id']}/versions",
            json={
                "instrument": "XAUUSD",
                "timeframe": "M1",
                "configuration": {
                    "type": "moving_average_crossover",
                    "fast_period": 2,
                    "slow_period": 3,
                },
            },
        )
        self.assertEqual(version_response.status_code, 201)

        status_response = await self.client.patch(
            f"/api/v1/strategies/{strategy['id']}/status",
            json={"status": "active"},
        )
        self.assertEqual(status_response.status_code, 200)

        return strategy["id"], version_response.json()["id"]

    async def _seed_evaluation_candles(self, source):
        closes = [10, 9, 8, 9, 12]
        timestamp = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

        async with self.TestSession() as session:
            async with session.begin():
                for index, close in enumerate(closes):
                    price = Decimal(str(close))
                    candle = MarketCandle(
                        instrument="XAUUSD",
                        timeframe="1m",
                        timestamp=timestamp + timedelta(minutes=index),
                        open=price,
                        high=price,
                        low=price,
                        close=price,
                        volume=Decimal("1"),
                        source=source,
                        is_complete=True,
                    )
                    await add_candle(session, candle)

    async def test_evaluate_strategy_version_persists_signal(self):
        strategy_id, version_id = (
            await self._create_active_version_for_evaluation()
        )
        source = f"api-signal-{uuid4().hex}"

        await self._seed_evaluation_candles(source)

        response = await self.client.post(
            f"/api/v1/strategies/{strategy_id}/versions/1/evaluate",
            json={"source": source},
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertGreater(data["id"], 0)
        self.assertEqual(data["strategy_version_id"], version_id)
        self.assertGreater(data["candle_id"], 0)
        self.assertEqual(data["action"], "BUY")
        self.assertTrue(data["reason"])

        async with self.TestSession() as session:
            persisted = await session.get(
                StrategySignalRecord,
                data["id"],
            )

        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.strategy_version_id, version_id)
        self.assertEqual(persisted.candle_id, data["candle_id"])
        self.assertEqual(persisted.action, "BUY")

    async def test_evaluate_strategy_version_rejects_invalid_source(self):
        strategy_id, _ = (
            await self._create_active_version_for_evaluation()
        )

        response = await self.client.post(
            f"/api/v1/strategies/{strategy_id}/versions/1/evaluate",
            json={"source": "invalid/source"},
        )

        self.assertEqual(response.status_code, 422)

    async def test_evaluate_missing_strategy_returns_404(self):
        response = await self.client.post(
            "/api/v1/strategies/2147483647/versions/1/evaluate",
            json={"source": f"missing-{uuid4().hex}"},
        )

        self.assertEqual(response.status_code, 404)

    async def test_evaluate_missing_version_returns_404(self):
        strategy_id, _ = (
            await self._create_active_version_for_evaluation()
        )

        response = await self.client.post(
            f"/api/v1/strategies/{strategy_id}/versions/99/evaluate",
            json={"source": f"missing-{uuid4().hex}"},
        )

        self.assertEqual(response.status_code, 404)

    async def test_evaluate_paused_strategy_returns_422(self):
        strategy_id, _ = (
            await self._create_active_version_for_evaluation()
        )

        status_response = await self.client.patch(
            f"/api/v1/strategies/{strategy_id}/status",
            json={"status": "paused"},
        )
        self.assertEqual(status_response.status_code, 200)

        response = await self.client.post(
            f"/api/v1/strategies/{strategy_id}/versions/1/evaluate",
            json={"source": f"paused-{uuid4().hex}"},
        )

        self.assertEqual(response.status_code, 422)

    async def test_evaluate_repeated_request_returns_same_signal(self):
        strategy_id, version_id = (
            await self._create_active_version_for_evaluation()
        )
        source = f"api-idempotent-{uuid4().hex}"

        await self._seed_evaluation_candles(source)

        endpoint = (
            f"/api/v1/strategies/{strategy_id}/versions/1/evaluate"
        )

        first = await self.client.post(
            endpoint,
            json={"source": source},
        )
        second = await self.client.post(
            endpoint,
            json={"source": source},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(
            first.json()["candle_id"],
            second.json()["candle_id"],
        )

        async with self.TestSession() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(StrategySignalRecord)
                .where(
                    StrategySignalRecord.strategy_version_id == version_id,
                    StrategySignalRecord.candle_id == first.json()["candle_id"],
                )
            )

        self.assertEqual(count, 1)


    async def _seed_signal_history(self):
        strategy_id, version_id = (
            await self._create_active_version_for_evaluation()
        )
        source = f"history-{uuid4().hex}"

        await self._seed_evaluation_candles(source)

        async with self.TestSession() as session:
            candles = list(
                (
                    await session.scalars(
                        select(MarketCandleRecord)
                        .where(MarketCandleRecord.source == source)
                        .order_by(MarketCandleRecord.timestamp.asc())
                    )
                ).all()
            )

            self.assertGreaterEqual(len(candles), 3)

            actions = ["BUY", "SELL", "HOLD"]

            for index, (candle, action) in enumerate(
                zip(candles[-3:], actions)
            ):
                session.add(
                    StrategySignalRecord(
                        strategy_version_id=version_id,
                        candle_id=candle.id,
                        action=action,
                        fast_sma=Decimal("10.0000000000000000"),
                        slow_sma=Decimal("9.0000000000000000"),
                        previous_fast_sma=Decimal("9.0000000000000000"),
                        previous_slow_sma=Decimal("9.5000000000000000"),
                        evaluated_at=(
                            datetime(2026, 1, 1, tzinfo=timezone.utc)
                            + timedelta(minutes=index)
                        ),
                        reason=f"History integration test {action}",
                    )
                )

            await session.commit()

        return strategy_id

    async def test_signal_history_returns_newest_first(self):
        strategy_id = await self._seed_signal_history()

        response = await self.client.get(
            f"/api/v1/strategies/{strategy_id}/signals"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["action"] for item in response.json()],
            ["HOLD", "SELL", "BUY"],
        )

    async def test_signal_history_supports_pagination(self):
        strategy_id = await self._seed_signal_history()
        endpoint = f"/api/v1/strategies/{strategy_id}/signals"

        first = await self.client.get(
            endpoint,
            params={"limit": 2, "offset": 0},
        )
        second = await self.client.get(
            endpoint,
            params={"limit": 2, "offset": 2},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            [item["action"] for item in first.json()],
            ["HOLD", "SELL"],
        )
        self.assertEqual(
            [item["action"] for item in second.json()],
            ["BUY"],
        )

    async def test_signal_history_filters_by_action(self):
        strategy_id = await self._seed_signal_history()

        response = await self.client.get(
            f"/api/v1/strategies/{strategy_id}/signals",
            params={"action": "BUY"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["action"] for item in response.json()],
            ["BUY"],
        )

    async def test_signal_history_rejects_invalid_action(self):
        strategy_id = await self._seed_signal_history()

        response = await self.client.get(
            f"/api/v1/strategies/{strategy_id}/signals",
            params={"action": "INVALID"},
        )

        self.assertEqual(response.status_code, 422)

    async def test_signal_history_missing_strategy_returns_404(self):
        response = await self.client.get(
            "/api/v1/strategies/2147483647/signals"
        )

        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
