"""Passwords (argon2), tokens (JWT HS256) and role checks.

The browser hides buttons by role, but only this module actually enforces it: a request that
skips the UI and calls the API directly still gets a 403.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from harbor_api.errors import problem

ROLES = ("viewer", "operator", "admin")  # lowest to highest privilege
_RANK = {role: index for index, role in enumerate(ROLES)}

_hasher = PasswordHasher()
# Verified when the e-mail does not exist, so "unknown user" and "wrong password" take the same
# time and an attacker cannot tell which e-mails are registered.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


@dataclass(frozen=True, slots=True)
class User:
    id: str
    email: str
    role: str


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def create_token(user: User, secret: str, ttl: timedelta, now: datetime | None = None) -> str:
    issued = now or datetime.now(UTC)
    claims = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
        "iat": issued,
        "exp": issued + ttl,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


def decode_token(token: str, secret: str) -> User:
    """Raise `jwt.PyJWTError` if the token is invalid or expired."""
    claims = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    role = claims.get("role")
    if role not in _RANK:
        raise jwt.InvalidTokenError("unknown role")
    return User(id=str(claims["sub"]), email=str(claims.get("email", "")), role=role)


_bearer = HTTPBearer(auto_error=False)


async def current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> User:
    if credentials is None:
        raise problem(
            401,
            "Not authenticated",
            "Send 'Authorization: Bearer <token>'.",
            www_authenticate="Bearer",
        )
    secret = request.app.state.settings.jwt_secret.get_secret_value()
    try:
        return decode_token(credentials.credentials, secret)
    except jwt.ExpiredSignatureError:
        raise problem(401, "Token expired", "Log in again.", www_authenticate="Bearer") from None
    except jwt.PyJWTError:
        raise problem(
            401, "Invalid token", "The token could not be verified.", www_authenticate="Bearer"
        ) from None


def require_role(minimum: str) -> Callable[..., Coroutine[Any, Any, User]]:
    """Dependency: the caller must have at least this role (viewer < operator < admin)."""

    async def dependency(user: User = Depends(current_user)) -> User:
        if _RANK[user.role] < _RANK[minimum]:
            raise problem(403, "Forbidden", f"This action needs the '{minimum}' role.")
        return user

    return dependency


require_viewer = require_role("viewer")
require_operator = require_role("operator")
require_admin = require_role("admin")
