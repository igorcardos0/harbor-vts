from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from harbor_api.db import get_conn
from harbor_api.schemas import Stats
from harbor_api.security import require_viewer

router = APIRouter(tags=["stats"], dependencies=[Depends(require_viewer)])


@router.get("/stats", response_model=Stats)
async def stats(request: Request, conn: AsyncConnection = Depends(get_conn)) -> Stats:
    """Numbers for the header of the console."""
    row = (
        (
            await conn.execute(
                text(
                    """SELECT
                  (SELECT count(*) FROM vessel_last_position
                    WHERE ts > now() - interval '30 minutes') AS active,
                  (SELECT count(*) FROM alerts WHERE state = 'open') AS open_alerts"""
                )
            )
        )
        .mappings()
        .one()
    )
    return Stats(
        active_vessels=row["active"],
        msgs_per_s=request.app.state.hub.rate.per_second(),
        open_alerts=row["open_alerts"],
    )
