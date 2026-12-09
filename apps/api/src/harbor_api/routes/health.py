from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from harbor_api.errors import problem

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness: the process is up. Never touches dependencies, so a database outage does not
    make an orchestrator restart a healthy API."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    """Readiness: can this instance serve traffic (is the database reachable)?"""
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        raise problem(503, "Not ready", "The database is unreachable.") from None
    return {"status": "ready"}
