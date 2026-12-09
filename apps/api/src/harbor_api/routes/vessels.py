from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from harbor_api.db import get_conn
from harbor_api.errors import problem
from harbor_api.limits import (
    MAX_PLAYBACK,
    MAX_PLAYBACK_ROWS,
    MAX_TRACK,
    MAX_TRACK_POINTS,
    MAX_VESSELS,
    parse_bbox,
    resolve_interval,
)
from harbor_api.schemas import (
    Playback,
    PlaybackFrame,
    SearchHit,
    Track,
    TrackPoint,
    VesselDetail,
    VesselPosition,
)
from harbor_api.security import require_viewer

router = APIRouter(tags=["vessels"], dependencies=[Depends(require_viewer)])

_POSITION_COLUMNS = """
    l.mmsi, extract(epoch FROM l.ts)::bigint AS t,
    ST_Y(l.geom::geometry) AS lat, ST_X(l.geom::geometry) AS lon,
    l.sog_kn AS sog, l.cog_deg AS cog, l.heading_deg AS hdg, l.nav_status AS st,
    v.name, v.ship_type_group AS grp, v.length_m AS len
"""


def _position(row: RowMapping) -> VesselPosition:
    return VesselPosition(**row)


@router.get("/vessels", response_model=list[VesselPosition])
async def vessels_in_area(
    bbox: str = Query(description="west,south,east,north"),
    since_min: int = Query(default=30, ge=1, le=1440),
    conn: AsyncConnection = Depends(get_conn),
) -> list[VesselPosition]:
    """Latest position of every vessel in the area: the first load of the map."""
    west, south, east, north = parse_bbox(bbox)
    rows = (
        await conn.execute(
            text(
                f"""SELECT {_POSITION_COLUMNS}
                FROM vessel_last_position l JOIN vessels v USING (mmsi)
                WHERE l.geom && ST_MakeEnvelope(:w, :s, :e, :n, 4326)::geography
                  AND l.ts > now() - make_interval(mins => :since)
                LIMIT :cap"""
            ),
            {"w": west, "s": south, "e": east, "n": north, "since": since_min, "cap": MAX_VESSELS},
        )
    ).mappings()
    return [_position(r) for r in rows]


@router.get("/vessels/search", response_model=list[SearchHit])
async def search_vessels(
    q: str = Query(min_length=2, max_length=60),
    conn: AsyncConnection = Depends(get_conn),
) -> list[SearchHit]:
    """By name (contains), MMSI or IMO (prefix)."""
    term = q.strip()
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = (
        await conn.execute(
            text(
                """SELECT mmsi, name, imo, ship_type_group FROM vessels
                WHERE name ILIKE :like OR mmsi::text LIKE :prefix OR imo::text LIKE :prefix
                ORDER BY (name ILIKE :exact) DESC, name NULLS LAST, mmsi LIMIT 20"""
            ),
            {"like": f"%{escaped}%", "prefix": f"{escaped}%", "exact": escaped},
        )
    ).mappings()
    return [SearchHit(**r) for r in rows]


@router.get("/vessels/{mmsi}/track", response_model=Track)
async def vessel_track(
    mmsi: int,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = None,
    conn: AsyncConnection = Depends(get_conn),
) -> Track:
    start, end = resolve_interval(
        from_,
        to,
        maximum=MAX_TRACK,
        default=MAX_TRACK / 24,  # default: last hour
    )
    rows = (
        await conn.execute(
            text(
                """SELECT extract(epoch FROM ts)::bigint AS t, ST_Y(geom::geometry) AS lat,
                          ST_X(geom::geometry) AS lon, sog_kn AS sog, cog_deg AS cog
                FROM positions WHERE mmsi = :m AND ts BETWEEN :a AND :b
                ORDER BY ts LIMIT :cap"""
            ),
            {"m": mmsi, "a": start, "b": end, "cap": MAX_TRACK_POINTS},
        )
    ).mappings()
    return Track(mmsi=mmsi, points=[TrackPoint(**r) for r in rows])


@router.get("/vessels/{mmsi}", response_model=VesselDetail)
async def vessel_detail(
    mmsi: int,
    conn: AsyncConnection = Depends(get_conn),
) -> VesselDetail:
    row = (
        (
            await conn.execute(
                text(
                    """SELECT v.mmsi, v.imo, v.name, v.callsign, v.ship_type, v.ship_type_group,
                       v.length_m, v.beam_m, v.draught_m, v.destination, v.eta,
                       extract(epoch FROM l.ts)::bigint AS t,
                       ST_Y(l.geom::geometry) AS lat, ST_X(l.geom::geometry) AS lon,
                       l.sog_kn AS sog, l.cog_deg AS cog, l.heading_deg AS hdg,
                       l.nav_status AS st
                FROM vessels v LEFT JOIN vessel_last_position l USING (mmsi)
                WHERE v.mmsi = :m"""
                ),
                {"m": mmsi},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise problem(404, detail=f"No vessel with MMSI {mmsi}.")
    position = (
        VesselPosition(
            mmsi=mmsi,
            t=row["t"],
            lat=row["lat"],
            lon=row["lon"],
            sog=row["sog"],
            cog=row["cog"],
            hdg=row["hdg"],
            st=row["st"],
            name=row["name"],
            grp=row["ship_type_group"],
            len=row["length_m"],
        )  # fmt: skip
        if row["t"] is not None
        else None
    )
    fields = [f for f in VesselDetail.model_fields if f != "position"]
    return VesselDetail(**{f: row[f] for f in fields}, position=position)


@router.get("/playback", response_model=Playback)
async def playback(
    bbox: str,
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    step_s: int = Query(default=10, ge=1, le=60),
    conn: AsyncConnection = Depends(get_conn),
) -> Playback:
    """Frames of the area between two instants: one sample per vessel per `step_s` seconds."""
    west, south, east, north = parse_bbox(bbox)
    start, end = resolve_interval(from_, to, maximum=MAX_PLAYBACK, default=MAX_PLAYBACK)
    rows = (
        await conn.execute(
            text(
                """SELECT DISTINCT ON (p.mmsi, bucket)
                       p.mmsi, extract(epoch FROM date_bin(make_interval(secs => :step), p.ts,
                           TIMESTAMPTZ '2000-01-01'))::bigint AS bucket,
                       extract(epoch FROM p.ts)::bigint AS t,
                       ST_Y(p.geom::geometry) AS lat, ST_X(p.geom::geometry) AS lon,
                       p.sog_kn AS sog, p.cog_deg AS cog, p.heading_deg AS hdg,
                       p.nav_status AS st
                FROM positions p
                WHERE p.ts BETWEEN :a AND :b
                  AND p.geom && ST_MakeEnvelope(:w, :s, :e, :n, 4326)::geography
                ORDER BY p.mmsi, bucket, p.ts DESC LIMIT :cap"""
            ),
            {
                "a": start, "b": end, "w": west, "s": south, "e": east, "n": north,
                "step": step_s, "cap": MAX_PLAYBACK_ROWS + 1,
            },
        )
    ).mappings().all()  # fmt: skip
    if len(rows) > MAX_PLAYBACK_ROWS:
        raise problem(
            422,
            detail="Too much data for one request: use a smaller area, a shorter interval "
            "or a larger step_s.",
        )
    frames: dict[int, list[VesselPosition]] = {}
    for r in rows:
        frames.setdefault(r["bucket"], []).append(
            VesselPosition(**{k: v for k, v in r.items() if k != "bucket"})
        )
    return Playback(
        step_s=step_s, frames=[PlaybackFrame(t=t, items=frames[t]) for t in sorted(frames)]
    )
