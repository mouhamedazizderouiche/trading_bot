from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.authentication.models import AdminCredential
from app.domains.authentication.services.security import decode_access_token
from app.infrastructure.database.session import get_auth_db


_bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required or token invalid.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_auth_db),
) -> AdminCredential:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    payload = decode_access_token(credentials.credentials)

    if payload is None:
        raise _unauthorized()

    subject = payload.get("sub")
    token_version = payload.get("ver")

    if not isinstance(subject, str) or not subject.isdigit():
        raise _unauthorized()

    if type(token_version) is not int or token_version < 0:
        raise _unauthorized()

    admin = await session.get(AdminCredential, int(subject))

    if admin is None or admin.token_version != token_version:
        raise _unauthorized()

    return admin
