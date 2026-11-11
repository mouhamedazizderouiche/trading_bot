import unittest
import os
import subprocess
import sys
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

from app.main import app


class HealthAPITests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_liveness_returns_minimal_status(self):
        response = await self.client.get("/health/live")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "alive"})

    async def test_readiness_returns_minimal_status_when_database_is_available(self):
        with patch(
            "app.main.check_database_connection",
            new=AsyncMock(return_value=True),
        ):
            response = await self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_readiness_returns_generic_error_when_database_is_unavailable(self):
        with patch(
            "app.main.check_database_connection",
            new=AsyncMock(return_value=False),
        ):
            response = await self.client.get("/health")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"detail": "Service unavailable"},
        )

    async def test_production_disables_api_documentation(self):
        production_check = (
            "from app.main import app; "
            "assert app.docs_url is None; "
            "assert app.redoc_url is None; "
            "assert app.openapi_url is None; "
            "print('Production API documentation is disabled.')"
        )
        environment = os.environ.copy()
        environment["APP_ENV"] = "production"

        result = subprocess.run(
            [sys.executable, "-c", production_check],
            capture_output=True,
            text=True,
            env=environment,
            check=False,
        )

        self.assertEqual(
            result.returncode,
            0,
            msg=f"Production configuration check failed: {result.stderr}",
        )
        self.assertIn(
            "Production API documentation is disabled.",
            result.stdout,
        )
