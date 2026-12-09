from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from harbor_api.db import get_conn
from harbor_api.errors import problem
from harbor_api.schemas import ZoneFeatureIn
from harbor_api.security import User, require_admin, require_viewer

router = APIRouter(tags=["zones"])

_SELECT = (
    "SELECT id::text, name, kind, speed_limit_kn, active, "
    "ST_AsGeoJSON(geom)::text AS geometry FROM zones"
)


def _feature(row: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": row["id"],
        "properties": {
            "name": row["name"],
            "kind": row["kind"],
            "speed_limit_kn": row["speed_limit_kn"],
            "active": row["active"],
        },  # fmt: skip
        "geometry": json.loads(row["geometry"]),
    }


def _polygon(feature: ZoneFeatureIn) -> str:
    """Cheap structural check; PostGIS then checks that the polygon is valid (no self-crossing)."""
    geometry = feature.geometry
    rings = geometry.get("coordinates")
    if geometry.get("type") != "Polygon" or not isinstance(rings, list) or not rings:
        raise problem(422, detail="geometry must be a GeoJSON Polygon")
    return json.dumps(geometry)


async def _read(conn: AsyncConnection, zone_id: str | UUID) -> dict[str, Any]:
    row = (
        (await conn.execute(text(f"{_SELECT} WHERE id = CAST(:i AS uuid)"), {"i": str(zone_id)}))
        .mappings()
        .first()
    )
    if row is None:
        raise problem(404, detail="Zone not found.")
    return _feature(row)


@router.get("/zones", dependencies=[Depends(require_viewer)])
async def list_zones(
    conn: AsyncConnection = Depends(get_conn),
) -> dict[str, Any]:
    """Active zones as a GeoJSON FeatureCollection (drawn on the map)."""
    rows = (await conn.execute(text(f"{_SELECT} WHERE active ORDER BY name"))).mappings()
    return {"type": "FeatureCollection", "features": [_feature(r) for r in rows]}


_WRITE_CHECK = "ST_IsValid(g)"


@router.post("/zones", status_code=201)
async def create_zone(
    body: ZoneFeatureIn,
    user: User = Depends(require_admin),
    conn: AsyncConnection = Depends(get_conn),
) -> dict[str, Any]:
    p = body.properties
    try:
        row = (
            await conn.execute(
                text(
                    f"""INSERT INTO zones (name, kind, geom, speed_limit_kn, active, created_by)
                    SELECT :name, :kind, g, :limit, :active, CAST(:uid AS uuid)
                    FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326) AS g) s
                    WHERE {_WRITE_CHECK} RETURNING id::text"""
                ),
                {
                    "name": p.name,
                    "kind": p.kind,
                    "limit": p.speed_limit_kn,
                    "active": p.active,
                    "uid": user.id,
                    "g": _polygon(body),
                },
            )  # fmt: skip
        ).first()
    except DBAPIError:
        raise problem(422, detail="geometry could not be read as a polygon") from None
    if row is None:
        raise problem(422, detail="the polygon is not valid (does it cross itself?)")
    return await _read(conn, row[0])


@router.put("/zones/{zone_id}", dependencies=[Depends(require_admin)])
async def update_zone(
    zone_id: UUID,
    body: ZoneFeatureIn,
    conn: AsyncConnection = Depends(get_conn),
) -> dict[str, Any]:
    p = body.properties
    try:
        row = (
            await conn.execute(
                text(
                    f"""UPDATE zones SET name = :name, kind = :kind, geom = g,
                           speed_limit_kn = :limit, active = :active, updated_at = now()
                    FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326) AS g) s
                    WHERE id = CAST(:i AS uuid) AND {_WRITE_CHECK} RETURNING id::text"""
                ),
                {
                    "name": p.name,
                    "kind": p.kind,
                    "limit": p.speed_limit_kn,
                    "active": p.active,
                    "i": zone_id,
                    "g": _polygon(body),
                },
            )  # fmt: skip
        ).first()
    except DBAPIError:
        raise problem(422, detail="geometry could not be read as a polygon") from None
    if row is None:
        await _read(conn, zone_id)  # 404 if it does not exist
        raise problem(422, detail="the polygon is not valid (does it cross itself?)")
    return await _read(conn, zone_id)


@router.delete("/zones/{zone_id}", status_code=204, dependencies=[Depends(require_admin)])
async def delete_zone(zone_id: UUID, conn: AsyncConnection = Depends(get_conn)) -> Response:
    try:
        result = await conn.execute(
            text("DELETE FROM zones WHERE id = CAST(:i AS uuid)"), {"i": str(zone_id)}
        )
    except IntegrityError:
        raise problem(
            409, detail="This zone has alerts and cannot be deleted. Deactivate it instead."
        ) from None
    if result.rowcount == 0:
        raise problem(404, detail="Zone not found.")
    return Response(status_code=204)
