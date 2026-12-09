"""Create or update one account, asking for the password on the terminal (it is never an argument).

    docker compose exec api python -m harbor_api.create_user you@example.com admin

The password is typed hidden, hashed with argon2 and stored. Running it again for the same e-mail
changes the password and the role.
"""

from __future__ import annotations

import asyncio
import getpass
import sys

from sqlalchemy import text

from harbor_api.db import make_engine
from harbor_api.security import ROLES, hash_password
from harbor_common.settings import Settings

MIN_LENGTH = 10


def validate(email: str, role: str, password: str) -> str | None:
    """Return a problem description, or None when the input is acceptable."""
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        return "invalid e-mail"
    if role not in ROLES:
        return f"role must be one of: {', '.join(ROLES)}"
    if len(password) < MIN_LENGTH:
        return f"password must have at least {MIN_LENGTH} characters"
    return None


async def upsert_user(email: str, role: str, password: str) -> None:
    engine = make_engine(Settings().database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """INSERT INTO users (email, password_hash, role) VALUES (:e, :h, :r)
                    ON CONFLICT (email) DO UPDATE
                    SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role"""
                ),
                {"e": email.strip().lower(), "h": hash_password(password), "r": role},
            )
    finally:
        await engine.dispose()


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: python -m harbor_api.create_user EMAIL ROLE")
    email, role = sys.argv[1], sys.argv[2]
    password = getpass.getpass("Password (hidden): ")
    if password != getpass.getpass("Repeat the password: "):
        sys.exit("passwords do not match")
    if problem := validate(email, role, password):
        sys.exit(problem)
    asyncio.run(upsert_user(email, role, password))
    print(f"ok: {email.strip().lower()} is now {role}")


if __name__ == "__main__":
    main()
