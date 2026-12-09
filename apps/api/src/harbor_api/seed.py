"""Development data: one user per role and the zones of the Port of Santos.

    make seed

Idempotent. Existing users keep their password; existing zones (by name) are left alone.
The password is for local development only and is shown on the login screen of the demo.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from harbor_api.db import make_engine
from harbor_api.security import hash_password
from harbor_common.log import configure_logging, get_logger
from harbor_common.settings import Settings

DEV_PASSWORD = "harbor-dev"
USERS = (
    ("admin@harbor.local", "admin"),
    ("operator@harbor.local", "operator"),
    ("viewer@harbor.local", "viewer"),
)
ZONES_FILE = Path(__file__).resolve().parents[4] / "infra" / "seeds" / "zones-santos.geojson"

log = get_logger(__name__)


async def seed_users(engine: AsyncEngine, password: str = DEV_PASSWORD) -> None:
    async with engine.begin() as conn:
        for email, role in USERS:
            await conn.execute(
                text(
                    """INSERT INTO users (email, password_hash, role) VALUES (:e, :h, :r)
                    ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role"""
                ),
                {"e": email, "h": hash_password(password), "r": role},
            )


async def seed_zones(engine: AsyncEngine, geojson: dict[str, Any] | None = None) -> int:
    collection = geojson or json.loads(ZONES_FILE.read_text("utf-8"))
    created = 0
    async with engine.begin() as conn:
        for feature in collection["features"]:
            props = feature["properties"]
            result = await conn.execute(
                text(
                    """INSERT INTO zones (name, kind, geom, speed_limit_kn)
                    SELECT :name, :kind, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), :limit
                    WHERE NOT EXISTS (SELECT 1 FROM zones WHERE name = :name)"""
                ),
                {
                    "name": props["name"], "kind": props["kind"],
                    "limit": props.get("speed_limit_kn"), "g": json.dumps(feature["geometry"]),
                },
            )  # fmt: skip
            created += result.rowcount
    return created


async def amain() -> int:
    settings = Settings()
    configure_logging("seed", settings.log_level)
    engine = make_engine(settings.database_url)
    try:
        await seed_users(engine)
        zones = await seed_zones(engine)
    finally:
        await engine.dispose()
    log.info("seed_done", users=len(USERS), zones_created=zones, password=DEV_PASSWORD)
    return 0


def main() -> None:
    sys.exit(asyncio.run(amain()))
