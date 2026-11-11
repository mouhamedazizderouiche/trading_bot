from app.domains.authentication.models import AdminCredential
from app.domains.authentication.services.security import (
    create_access_token,
    hash_password,
    verify_password,
)


TEST_ADMIN_USERNAME = "test-admin"
TEST_ADMIN_PASSWORD = "TestOnly-Password-2026!"


async def ensure_test_admin(session_factory):
    async with session_factory() as session:
        admin = await session.get(AdminCredential, 1)

        if admin is None:
            admin = AdminCredential(
                id=1,
                username=TEST_ADMIN_USERNAME,
                password_hash=hash_password(TEST_ADMIN_PASSWORD),
                token_version=0,
            )
            session.add(admin)
        else:
            if (
                admin.username != TEST_ADMIN_USERNAME
                or not verify_password(
                    TEST_ADMIN_PASSWORD,
                    admin.password_hash,
                )
            ):
                admin.username = TEST_ADMIN_USERNAME
                admin.password_hash = hash_password(TEST_ADMIN_PASSWORD)

            admin.token_version = 0

        await session.commit()

    return TEST_ADMIN_USERNAME, TEST_ADMIN_PASSWORD


async def authenticate_test_client(client, session_factory):
    await ensure_test_admin(session_factory)
    token, _ = create_access_token("1", 0)
    client.headers.update({"Authorization": f"Bearer {token}"})
