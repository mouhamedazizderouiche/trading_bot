import os
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError


_password_hasher = PasswordHash.recommended()

JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "")

if len(JWT_SECRET_KEY.encode("utf-8")) < 32:
    raise RuntimeError("JWT_SECRET_KEY must contain at least 32 bytes.")

try:
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(
        os.environ.get("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "15")
    )
except ValueError as exc:
    raise RuntimeError(
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be an integer."
    ) from exc

if not 1 <= JWT_ACCESS_TOKEN_EXPIRE_MINUTES <= 60:
    raise RuntimeError(
        "JWT access token lifetime must be between 1 and 60 minutes."
    )

JWT_ISSUER = "xau-trading-platform"
JWT_AUDIENCE = "xau-trading-platform-api"

_DUMMY_PASSWORD_HASH = _password_hasher.hash(
    "unusable-dummy-password-for-timing-equalization"
)


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password, password_hash)
    except (PwdlibError, ValueError, TypeError):
        verify_unknown_user_password(password)
        return False


def verify_unknown_user_password(password: str) -> None:
    _password_hasher.verify(password, _DUMMY_PASSWORD_HASH)


def create_access_token(
    subject: str,
    token_version: int = 0,
) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    expires_in = JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60

    payload = {
        "sub": subject,
        "ver": token_version,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }

    token = jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm="HS256",
    )

    return token, expires_in


def decode_access_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={
                "require": ["sub", "ver", "iss", "aud", "iat", "exp"],
            },
        )

        return payload

    except InvalidTokenError:
        return None
