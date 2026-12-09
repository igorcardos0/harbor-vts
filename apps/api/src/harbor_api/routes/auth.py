from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from harbor_api.db import get_conn
from harbor_api.errors import problem
from harbor_api.schemas import LoginRequest, LoginResponse, UserOut
from harbor_api.security import User, create_token, current_user, verify_password
from harbor_common.log import get_logger

router = APIRouter(tags=["auth"])
log = get_logger(__name__)


@router.post("/auth/login", response_model=LoginResponse)
async def login(
    body: LoginRequest,
    request: Request,
    conn: AsyncConnection = Depends(get_conn),
) -> LoginResponse:
    ip = request.client.host if request.client else "unknown"
    wait = request.app.state.login_limiter.check(ip)
    if wait > 0:
        raise problem(
            429, detail="Too many login attempts. Try again later.", retry_after=str(int(wait) + 1)
        )

    row = (
        (
            await conn.execute(
                text(
                    "SELECT id::text, email, password_hash, role FROM users WHERE lower(email) = :e"
                ),
                {"e": body.email.strip().lower()},
            )
        )
        .mappings()
        .first()
    )
    # Same answer and same cost whether the e-mail exists or not.
    if not verify_password(row["password_hash"] if row else None, body.password) or row is None:
        log.info("login_failed", ip=ip)
        raise problem(401, "Invalid credentials", "E-mail or password is wrong.")

    settings = request.app.state.settings
    ttl = timedelta(hours=settings.jwt_ttl_hours)
    user = User(id=row["id"], email=row["email"], role=row["role"])
    token = create_token(user, settings.jwt_secret.get_secret_value(), ttl)
    log.info("login_ok", user=user.email, role=user.role)
    return LoginResponse(
        access_token=token,
        expires_in=int(ttl.total_seconds()),
        user=UserOut(id=user.id, email=user.email, role=user.role),  # type: ignore[arg-type]
    )


@router.post("/auth/guest", response_model=LoginResponse)
async def guest_login(request: Request) -> LoginResponse:
    """A short read-only session for visitors: role `viewer`, no row in `users`.

    Off unless GUEST_LOGIN=true. The token cannot do more than any viewer can, and it expires in
    `guest_ttl_hours`, so there is nothing to clean up and no password to share.
    """
    settings = request.app.state.settings
    if not settings.guest_login:
        raise problem(404, "Not found")
    ip = request.client.host if request.client else "unknown"
    wait = request.app.state.guest_limiter.check(ip)
    if wait > 0:
        raise problem(
            429, detail="Too many requests. Try again later.", retry_after=str(int(wait) + 1)
        )
    ttl = timedelta(hours=settings.guest_ttl_hours)
    user = User(id=f"guest-{secrets.token_hex(6)}", email="guest", role="viewer")
    token = create_token(user, settings.jwt_secret.get_secret_value(), ttl)
    log.info("guest_login", ip=ip)
    return LoginResponse(
        access_token=token,
        expires_in=int(ttl.total_seconds()),
        user=UserOut(id=user.id, email=user.email, role="viewer"),
    )


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role)  # type: ignore[arg-type]
