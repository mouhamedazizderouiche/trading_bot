from collections import defaultdict, deque
from datetime import datetime, timezone
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_admin
from app.domains.authentication.models import AdminCredential
from app.domains.authentication.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    PasswordChangeResponse,
    TokenResponse,
)
from app.domains.authentication.services.password_policy import (
    normalize_username,
    validate_password,
)
from app.domains.authentication.services.security import (
    create_access_token,
    hash_password,
    verify_password,
    verify_unknown_user_password,
)
from app.infrastructure.database.session import get_db


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


_LOGIN_RATE_WINDOW_SEC = 60.0
_LOGIN_MAX_FAILURES = 10
_LOGIN_FAILURES_BY_IP: dict[str, deque[float]] = defaultdict(deque)


def _check_login_rate_limit(client_ip: str) -> None:
    now_m = time.monotonic()
    q = _LOGIN_FAILURES_BY_IP[client_ip]
    while q and (now_m - q[0]) > _LOGIN_RATE_WINDOW_SEC:
        q.popleft()
    if len(q) >= _LOGIN_MAX_FAILURES:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait 60 seconds and try again.",
        )


def _record_login_failure(client_ip: str) -> None:
    _LOGIN_FAILURES_BY_IP[client_ip].append(time.monotonic())


def _clear_login_failures(client_ip: str) -> None:
    _LOGIN_FAILURES_BY_IP.pop(client_ip, None)


def _invalid_login() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid username or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_login_rate_limit(client_ip)
    password = payload.password.get_secret_value()

    try:
        username = normalize_username(payload.username)
    except ValueError:
        verify_unknown_user_password(password)
        _record_login_failure(client_ip)
        raise _invalid_login()

    result = await session.execute(
        select(AdminCredential).where(
            AdminCredential.username == username
        )
    )

    admin = result.scalar_one_or_none()

    if admin is None:
        verify_unknown_user_password(password)
        _record_login_failure(client_ip)
        raise _invalid_login()

    if not verify_password(password, admin.password_hash):
        _record_login_failure(client_ip)
        raise _invalid_login()

    _clear_login_failures(client_ip)
    token, expires_in = create_access_token(
        str(admin.id),
        admin.token_version,
    )

    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
    )


@router.post(
    "/change-password",
    response_model=PasswordChangeResponse,
)
async def change_password(
    payload: PasswordChangeRequest,
    admin: AdminCredential = Depends(get_current_admin),
    session: AsyncSession = Depends(get_db),
):
    current_password = payload.current_password.get_secret_value()
    new_password = payload.new_password.get_secret_value()

    if not verify_password(current_password, admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if current_password == new_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="New password must differ from the current password.",
        )

    try:
        validate_password(new_password, admin.username)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    result = await session.execute(
        update(AdminCredential)
        .where(
            AdminCredential.id == admin.id,
            AdminCredential.token_version == admin.token_version,
        )
        .values(
            password_hash=hash_password(new_password),
            password_changed_at=datetime.now(timezone.utc),
            token_version=AdminCredential.token_version + 1,
        )
        .returning(AdminCredential.id)
    )

    if result.scalar_one_or_none() is None:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Administrator credentials changed. Please sign in again.",
        )

    await session.commit()

    return PasswordChangeResponse(
        detail="Password changed successfully. Sign in again with your new password."
    )


@router.post("/logout")
async def logout(
    admin: AdminCredential = Depends(get_current_admin),
    session: AsyncSession = Depends(get_db),
):
    """Revoke all currently issued tokens for this administrator by incrementing token_version."""
    await session.execute(
        update(AdminCredential)
        .where(
            AdminCredential.id == admin.id,
            AdminCredential.token_version == admin.token_version,
        )
        .values(token_version=AdminCredential.token_version + 1)
    )
    await session.commit()
    return {"detail": "Signed out."}
