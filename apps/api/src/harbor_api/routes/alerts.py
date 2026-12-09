from __future__ import annotations

import base64
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from harbor_api.db import get_conn
from harbor_api.errors import problem
from harbor_api.schemas import AlertOut, AlertPage
from harbor_api.security import User, require_operator, require_viewer

router = APIRouter(tags=["alerts"])

_COLUMNS = """id::text, dedup_key, type, severity, state, mmsi, other_mmsi, zone_id::text,
    data, opened_at, updated_at, closed_at, acknowledged_at"""


def _encode(opened_at: datetime, alert_id: str) -> str:
    return base64.urlsafe_b64encode(f"{opened_at.isoformat()}|{alert_id}".encode()).decode()


def _decode(cursor: str) -> tuple[datetime, str]:
    try:
        stamp, alert_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(stamp), alert_id
    except (ValueError, UnicodeDecodeError):
        raise problem(422, detail="invalid cursor") from None


@router.get("/alerts", response_model=AlertPage, dependencies=[Depends(require_viewer)])
async def list_alerts(
    state: Literal["open", "acknowledged", "closed"] | None = None,
    type: str | None = Query(default=None, max_length=40),  # noqa: A002
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    conn: AsyncConnection = Depends(get_conn),
) -> AlertPage:
    """Newest first, paginated by cursor (stable while new alerts keep arriving)."""
    after = _decode(cursor) if cursor else None
    rows = (
        (
            await conn.execute(
                text(
                    f"""SELECT {_COLUMNS} FROM alerts
                WHERE (CAST(:state AS text) IS NULL OR state = :state)
                  AND (CAST(:type AS text) IS NULL OR type = :type)
                  AND (CAST(:ts AS timestamptz) IS NULL
                       OR (opened_at, id) < (:ts, CAST(:id AS uuid)))
                ORDER BY opened_at DESC, id DESC LIMIT :n"""
                ),
                {
                    "state": state,
                    "type": type,
                    "ts": after[0] if after else None,
                    "id": after[1] if after else None,
                    "n": limit + 1,
                },
            )  # fmt: skip
        )
        .mappings()
        .all()
    )
    page = rows[:limit]
    return AlertPage(
        items=[AlertOut(**r) for r in page],
        next_cursor=_encode(page[-1]["opened_at"], page[-1]["id"]) if len(rows) > limit else None,
    )


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
async def acknowledge_alert(
    alert_id: UUID,
    user: User = Depends(require_operator),
    conn: AsyncConnection = Depends(get_conn),
) -> AlertOut:
    """Idempotent: acknowledging twice keeps the first acknowledgement."""
    row = (
        (
            await conn.execute(
                text(
                    f"""UPDATE alerts SET state = 'acknowledged', updated_at = now(),
                       acknowledged_by = CAST(:uid AS uuid), acknowledged_at = now()
                WHERE id = :i AND state = 'open' RETURNING {_COLUMNS}"""
                ),
                {"i": alert_id, "uid": user.id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:  # not open: maybe already acknowledged, closed, or not there at all
        row = (
            (
                await conn.execute(
                    text(f"SELECT {_COLUMNS} FROM alerts WHERE id = :i"), {"i": alert_id}
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise problem(404, detail="Alert not found.")
    return AlertOut(**row)
