import os
import unittest
from datetime import datetime, timedelta, timezone

import jwt
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.dependencies import get_current_admin
from app.domains.authentication.models import AdminCredential
from app.domains.authentication.services.security import (
    JWT_AUDIENCE,
    JWT_ISSUER,
    JWT_SECRET_KEY,
    create_access_token,
    decode_access_token,
)
from app.domains.authentication.tests.api_auth import ensure_test_admin
from app.infrastructure.database.session import get_auth_db, get_db
from app.main import app


# Authentication tests must never use the development database.
base_url = make_url(os.environ["DATABASE_URL"])

if base_url.database != "trading":
    raise RuntimeError(
        "Unexpected DATABASE_URL database. Refusing to run authentication tests."
    )

test_url = base_url.set(database="xau_trading_test")


class AuthenticationAPITests(unittest.IsolatedAsyncioTestCase):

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

        self.username, self.password = await ensure_test_admin(
            self.TestSession
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def test_login_success_returns_access_token(self):
        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(
            set(data.keys()),
            {"access_token", "token_type", "expires_in"},
        )
        self.assertEqual(data["token_type"], "bearer")
        self.assertGreaterEqual(data["expires_in"], 60)
        self.assertLessEqual(data["expires_in"], 3600)

        payload = decode_access_token(data["access_token"])
        self.assertIsNotNone(payload)
        self.assertEqual(payload["sub"], "1")

        self.assertNotIn("password", data)
        self.assertNotIn("password_hash", data)

    async def test_login_normalizes_username_case_and_whitespace(self):
        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": f"  {self.username.upper()}  ",
                "password": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access_token", response.json())

    async def test_wrong_password_returns_generic_401(self):
        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": "Definitely-Wrong-Password!",
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["detail"],
            "Invalid username or password.",
        )

    async def test_unknown_username_returns_same_generic_401(self):
        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": "nonexistent-admin",
                "password": self.password,
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["detail"],
            "Invalid username or password.",
        )

    async def test_malformed_stored_hash_returns_generic_401(self):
        async with self.TestSession() as session:
            admin = await session.get(AdminCredential, 1)
            self.assertIsNotNone(admin)

            admin.password_hash = "unsupported$malformed$hash"
            await session.commit()

        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["detail"],
            "Invalid username or password.",
        )

    async def test_malformed_stored_hash_performs_dummy_verification(self):
        from unittest.mock import patch

        async with self.TestSession() as session:
            admin = await session.get(AdminCredential, 1)
            self.assertIsNotNone(admin)
            admin.password_hash = "unsupported$malformed$hash"
            await session.commit()

        with patch(
            "app.domains.authentication.services.security.verify_unknown_user_password"
        ) as dummy_verify:
            response = await self.client.post(
                "/api/v1/auth/login",
                json={
                    "username": self.username,
                    "password": self.password,
                },
            )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["detail"],
            "Invalid username or password.",
        )
        dummy_verify.assert_called_once_with(self.password)

    async def test_login_rejects_unexpected_fields(self):
        response = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
                "is_admin": True,
            },
        )

        self.assertEqual(response.status_code, 422)

    async def test_protected_endpoint_rejects_missing_token(self):
        response = await self.client.get("/api/v1/accounts")

        self.assertEqual(response.status_code, 401)

    async def test_protected_endpoint_rejects_invalid_token(self):
        response = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": "Bearer invalid.token.value"},
        )

        self.assertEqual(response.status_code, 401)

    async def test_protected_endpoint_rejects_expired_token(self):
        now = datetime.now(timezone.utc)

        token = jwt.encode(
            {
                "sub": "1",
                "iss": JWT_ISSUER,
                "aud": JWT_AUDIENCE,
                "iat": now - timedelta(minutes=10),
                "exp": now - timedelta(minutes=5),
            },
            JWT_SECRET_KEY,
            algorithm="HS256",
        )

        response = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)

    async def test_protected_endpoint_rejects_wrong_signing_secret(self):
        now = datetime.now(timezone.utc)

        token = jwt.encode(
            {
                "sub": "1",
                "iss": JWT_ISSUER,
                "aud": JWT_AUDIENCE,
                "iat": now,
                "exp": now + timedelta(minutes=5),
            },
            "incorrect-test-signing-secret",
            algorithm="HS256",
        )

        response = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)

    async def test_protected_endpoint_rejects_invalid_admin_subject(self):
        now = datetime.now(timezone.utc)

        for subject in ("not-an-integer", "2"):
            with self.subTest(subject=subject):
                token = jwt.encode(
                    {
                        "sub": subject,
                        "iss": JWT_ISSUER,
                        "aud": JWT_AUDIENCE,
                        "iat": now,
                        "exp": now + timedelta(minutes=5),
                    },
                    JWT_SECRET_KEY,
                    algorithm="HS256",
                )

                response = await self.client.get(
                    "/api/v1/accounts",
                    headers={"Authorization": f"Bearer {token}"},
                )

                self.assertEqual(response.status_code, 401)

    async def test_valid_token_allows_protected_endpoint(self):
        token, _ = create_access_token("1")

        response = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 200)


    async def test_password_change_invalidates_existing_tokens(self):
        old_token, _ = create_access_token("1", 0)

        response = await self.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {old_token}"},
            json={
                "current_password": self.password,
                "new_password": "New-Test-Password-2026!",
            },
        )

        self.assertEqual(response.status_code, 200)

        # The token used for the password change must now be invalid.
        protected = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {old_token}"},
        )
        self.assertEqual(protected.status_code, 401)

        # The old password must no longer authenticate.
        old_login = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
            },
        )
        self.assertEqual(old_login.status_code, 401)

        # The new password must authenticate successfully.
        new_login = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": "New-Test-Password-2026!",
            },
        )
        self.assertEqual(new_login.status_code, 200)

        new_token = new_login.json()["access_token"]
        new_access = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {new_token}"},
        )
        self.assertEqual(new_access.status_code, 200)

    async def test_wrong_current_password_does_not_change_credentials(self):
        token, _ = create_access_token("1", 0)

        response = await self.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "current_password": "Incorrect-Current-Password!",
                "new_password": "Another-New-Password-2026!",
            },
        )

        self.assertEqual(response.status_code, 400)

        protected = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(protected.status_code, 200)

        login = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
            },
        )
        self.assertEqual(login.status_code, 200)

    async def test_password_change_rejects_whitespace_only_password(self):
        token, _ = create_access_token("1", 0)

        response = await self.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "current_password": self.password,
                "new_password": " " * 14,
            },
        )

        self.assertEqual(response.status_code, 422)

        # Rejected password changes must not invalidate the current token.
        protected = await self.client.get(
            "/api/v1/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(protected.status_code, 200)

        # The original password must remain valid.
        login = await self.client.post(
            "/api/v1/auth/login",
            json={
                "username": self.username,
                "password": self.password,
            },
        )
        self.assertEqual(login.status_code, 200)

    async def test_password_change_rejects_weak_new_password(self):
        token, _ = create_access_token("1", 0)

        response = await self.client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "current_password": self.password,
                "new_password": "short",
            },
        )

        self.assertEqual(response.status_code, 422)


    async def test_all_protected_routes_reject_missing_token(self):
        protected_routes = [
            ("GET", "/api/v1/accounts"),
            ("POST", "/api/v1/accounts"),
            ("GET", "/api/v1/accounts/1"),
            ("GET", "/api/v1/accounts/1/balance"),
            ("POST", "/api/v1/accounts/1/deposits"),
            ("GET", "/api/v1/accounts/1/transactions"),
            ("POST", "/api/v1/accounts/1/withdrawals"),
            ("POST", "/api/v1/auth/change-password"),
            ("GET", "/api/v1/strategies"),
            ("POST", "/api/v1/strategies"),
            ("GET", "/api/v1/strategies/1"),
            ("PATCH", "/api/v1/strategies/1/status"),
            ("GET", "/api/v1/strategies/1/versions"),
            ("POST", "/api/v1/strategies/1/versions"),
            ("GET", "/api/v1/strategies/1/versions/1"),
        ]

        for method, route in protected_routes:
            with self.subTest(method=method, route=route):
                headers = {}

                if route.endswith("/deposits") or route.endswith("/withdrawals"):
                    headers["Idempotency-Key"] = "unauthenticated-security-test"

                response = await self.client.request(
                    method,
                    route,
                    headers=headers,
                )

                self.assertEqual(
                    response.status_code,
                    401,
                    f"{method} {route} was not rejected without authentication: "
                    f"{response.status_code} {response.text}",
                )


if __name__ == "__main__":
    unittest.main()
