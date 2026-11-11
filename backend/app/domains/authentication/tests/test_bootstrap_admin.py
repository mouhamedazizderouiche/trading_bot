import unittest
from unittest.mock import patch

from app.domains.authentication import bootstrap_admin


class BootstrapValidationTests(unittest.TestCase):

    def test_accepts_local_trading_database(self):
        url = "postgresql+asyncpg://user:password@db:5432/trading"
        with (
            patch.object(bootstrap_admin, "DATABASE_URL", url),
            patch.dict("os.environ", {"APP_ENV": "development"}),
        ):
            self.assertEqual(
                bootstrap_admin.validate_database_target(), "trading"
            )

    def test_rejects_production_environment(self):
        url = "postgresql+asyncpg://user:password@db:5432/trading"

        for environment in ["production", "Production", "PRODUCTION"]:
            with self.subTest(environment=environment):
                with (
                    patch.object(bootstrap_admin, "DATABASE_URL", url),
                    patch.dict("os.environ", {"APP_ENV": environment}),
                ):
                    with self.assertRaisesRegex(
                        RuntimeError,
                        "disabled in production",
                    ):
                        bootstrap_admin.validate_database_target()
    def test_rejects_test_databases(self):
        for name in [
            "test",
            "test_database",
            "xau_trading_test",
            "trading_test",
            "trading_test_backup",
        ]:
            with self.subTest(database=name):
                url = f"postgresql+asyncpg://user:password@db:5432/{name}"
                with patch.object(bootstrap_admin, "DATABASE_URL", url):
                    with self.assertRaises(RuntimeError):
                        bootstrap_admin.validate_database_target()

    def test_rejects_remote_host(self):
        url = "postgresql+asyncpg://user:password@example.com:5432/trading"
        with patch.object(bootstrap_admin, "DATABASE_URL", url):
            with self.assertRaises(RuntimeError):
                bootstrap_admin.validate_database_target()

    def test_rejects_unsupported_driver(self):
        url = "postgresql://user:password@db:5432/trading"
        with patch.object(bootstrap_admin, "DATABASE_URL", url):
            with self.assertRaises(RuntimeError):
                bootstrap_admin.validate_database_target()

    def test_normalizes_username(self):
        self.assertEqual(
            bootstrap_admin.validate_username("  Admin.User  "),
            "admin.user",
        )

    def test_rejects_invalid_usernames(self):
        for username in ["ab", "admin user", "-admin", "admin!", ""]:
            with self.subTest(username=username):
                with self.assertRaises(ValueError):
                    bootstrap_admin.validate_username(username)

    def test_validates_password(self):
        bootstrap_admin.validate_password(
            "A-Strong-Password-2026!", "admin"
        )

        for password in ["short", " " * 14, "a" * 129, "admin"]:
            with self.subTest(password_length=len(password)):
                with self.assertRaises(ValueError):
                    bootstrap_admin.validate_password(password, "admin")


class BootstrapTransactionTests(unittest.IsolatedAsyncioTestCase):

    def create_mock_session(self, existing_admin=None):
        from unittest.mock import AsyncMock, MagicMock

        session = MagicMock()
        session.execute = AsyncMock()

        lock_result = MagicMock()
        admin_result = MagicMock()
        admin_result.scalar_one_or_none.return_value = existing_admin

        session.execute.side_effect = [lock_result, admin_result]
        session.add = MagicMock()
        session.flush = AsyncMock()

        transaction = MagicMock()
        transaction.__aenter__ = AsyncMock(return_value=None)
        transaction.__aexit__ = AsyncMock(return_value=False)

        session.begin = MagicMock(return_value=transaction)

        session_context = MagicMock()
        session_context.__aenter__ = AsyncMock(return_value=session)
        session_context.__aexit__ = AsyncMock(return_value=False)

        return session, transaction, session_context

    async def test_creates_admin_when_none_exists(self):
        from unittest.mock import patch
        from app.domains.authentication.models import AdminCredential

        session, transaction, session_context = self.create_mock_session()

        with (
            patch.object(
                bootstrap_admin,
                "AsyncSessionLocal",
                return_value=session_context,
            ),
            patch.object(
                bootstrap_admin,
                "hash_password",
                return_value="test-argon2-hash",
            ),
        ):
            await bootstrap_admin.provision_admin(
                "admin",
                "A-Strong-Password-2026!",
            )

        session.execute.assert_awaited()
        self.assertEqual(session.execute.await_count, 2)

        inserted = session.add.call_args.args[0]

        self.assertIsInstance(inserted, AdminCredential)
        self.assertEqual(inserted.id, 1)
        self.assertEqual(inserted.username, "admin")
        self.assertEqual(inserted.password_hash, "test-argon2-hash")

        session.flush.assert_awaited_once()
        transaction.__aexit__.assert_awaited_once()

    async def test_refuses_existing_admin(self):
        from unittest.mock import patch

        existing_admin = object()
        session, transaction, session_context = self.create_mock_session(
            existing_admin
        )

        with (
            patch.object(
                bootstrap_admin,
                "AsyncSessionLocal",
                return_value=session_context,
            ),
            patch.object(
                bootstrap_admin,
                "hash_password",
                return_value="test-argon2-hash",
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "administrator already exists",
            ):
                await bootstrap_admin.provision_admin(
                    "admin",
                    "A-Strong-Password-2026!",
                )

        session.add.assert_not_called()
        session.flush.assert_not_awaited()

        transaction.__aexit__.assert_awaited_once()
        self.assertIs(
            transaction.__aexit__.await_args.args[0],
            RuntimeError,
        )

    async def test_advisory_lock_runs_before_admin_lookup(self):
        from unittest.mock import patch

        session, transaction, session_context = self.create_mock_session()

        with (
            patch.object(
                bootstrap_admin,
                "AsyncSessionLocal",
                return_value=session_context,
            ),
            patch.object(
                bootstrap_admin,
                "hash_password",
                return_value="test-argon2-hash",
            ),
        ):
            await bootstrap_admin.provision_admin(
                "admin",
                "A-Strong-Password-2026!",
            )

        calls = session.execute.await_args_list

        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0].args[1],
            {"lock_key": bootstrap_admin._ADVISORY_LOCK_KEY},
        )


if __name__ == "__main__":
    unittest.main()
