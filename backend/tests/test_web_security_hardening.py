import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://trading:test@127.0.0.1:5433/trading")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-key-at-least-32-bytes-long!!")
os.environ.setdefault("MT5_BRIDGE_TOKEN", "test-bridge-token-value-1234567890")

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.routes.auth import (
    _LOGIN_FAILURES_BY_KEY,
    _LOGIN_MAX_FAILURES,
    _MAX_TRACKED_KEYS,
    _check_login_rate_limit,
    _clear_login_failures,
    _record_login_failure,
)
from app.main import MAX_REQUEST_BODY_BYTES, app


class WebSecurityHardeningTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        _LOGIN_FAILURES_BY_KEY.clear()

    def test_security_headers_present_on_api_responses(self):
        res = self.client.get("/health/live")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(res.headers.get("x-frame-options"), "DENY")
        self.assertEqual(
            res.headers.get("referrer-policy"), "strict-origin-when-cross-origin"
        )
        self.assertIn("camera=()", res.headers.get("permissions-policy", ""))

    def test_auth_routes_enforce_no_store_cache_headers(self):
        res = self.client.post("/api/v1/auth/logout")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.headers.get("cache-control"), "no-store")
        self.assertEqual(res.headers.get("pragma"), "no-cache")

    def test_oversized_content_length_rejected_with_413(self):
        res = self.client.post(
            "/api/v1/auth/login",
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(MAX_REQUEST_BODY_BYTES + 1),
            },
        )
        self.assertEqual(res.status_code, 413)

    def test_cors_allows_localhost_and_blocks_untrusted_origin(self):
        allowed = self.client.options(
            "/health/live",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(
            allowed.headers.get("access-control-allow-origin"),
            "http://localhost:5173",
        )

        blocked = self.client.options(
            "/health/live",
            headers={
                "Origin": "https://untrusted-site.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertIsNone(blocked.headers.get("access-control-allow-origin"))

    def test_protected_routes_require_authentication(self):
        for path in (
            "/api/v1/strategies",
            "/api/v1/strategies/discovery",
            "/api/v1/sessions/live-state",
        ):
            with self.subTest(path=path):
                res = self.client.get(path)
                self.assertEqual(res.status_code, 401)

    def test_mt5_bridge_rejects_invalid_token(self):
        res = self.client.get(
            "/api/v1/market-data/mt5/intents/pending",
            headers={"X-MT5-Bridge-Token": "wrong-token"},
        )
        self.assertEqual(res.status_code, 401)

    def test_login_rate_limiter_enforces_429_and_bounds_memory(self):
        key = "192.0.2.55"
        for _ in range(_LOGIN_MAX_FAILURES):
            _record_login_failure(key)

        with self.assertRaises(HTTPException) as ctx:
            _check_login_rate_limit(key)
        self.assertEqual(ctx.exception.status_code, 429)

        _clear_login_failures(key)
        _check_login_rate_limit(key)

        # Verify bounded key eviction prevents unbounded memory growth
        for i in range(_MAX_TRACKED_KEYS + 50):
            _record_login_failure(f"198.51.100.{i}")
        self.assertLessEqual(len(_LOGIN_FAILURES_BY_KEY), _MAX_TRACKED_KEYS)


if __name__ == "__main__":
    unittest.main()
