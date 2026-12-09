"""Initial schema: vessels, positions (partitioned by day), zones, alerts, users.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = [
    "CREATE EXTENSION IF NOT EXISTS postgis",
    # --- users -----------------------------------------------------------------------
    """
    CREATE TABLE users (
        id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        email         text NOT NULL UNIQUE,
        password_hash text NOT NULL,
        role          text NOT NULL CHECK (role IN ('viewer', 'operator', 'admin')),
        created_at    timestamptz NOT NULL DEFAULT now()
    )
    """,
    # --- vessels ---------------------------------------------------------------------
    """
    CREATE TABLE vessels (
        mmsi            bigint PRIMARY KEY,
        imo             integer,
        name            text,
        callsign        text,
        ship_type       smallint,
        ship_type_group text,
        length_m        real,
        beam_m          real,
        draught_m       real,
        destination     text,
        eta             timestamptz,
        updated_at      timestamptz NOT NULL DEFAULT now()
    )
    """,
    # Small and hot: the map reads it constantly.
    """
    CREATE TABLE vessel_last_position (
        mmsi        bigint PRIMARY KEY REFERENCES vessels (mmsi) ON DELETE CASCADE,
        ts          timestamptz NOT NULL,
        geom        geography(Point, 4326) NOT NULL,
        sog_kn      real,
        cog_deg     real,
        heading_deg smallint,
        nav_status  smallint,
        source      text NOT NULL
    )
    """,
    "CREATE INDEX vessel_last_position_geom_idx ON vessel_last_position USING GIST (geom)",
    "CREATE INDEX vessel_last_position_ts_idx ON vessel_last_position (ts)",
    # --- positions: the big history table, one partition per day -----------------------
    # The partition key (ts) must be part of the primary key. That key is also what makes
    # inserts idempotent: the same (mmsi, ts) can only exist once.
    # No foreign key to vessels on purpose: it would cost on every insert, and the history
    # must be droppable by partition independently of the vessels table.
    """
    CREATE TABLE positions (
        mmsi        bigint NOT NULL,
        ts          timestamptz NOT NULL,
        geom        geography(Point, 4326) NOT NULL,
        sog_kn      real,
        cog_deg     real,
        heading_deg smallint,
        nav_status  smallint,
        source      text NOT NULL,
        event_id    text NOT NULL,
        PRIMARY KEY (mmsi, ts)
    ) PARTITION BY RANGE (ts)
    """,
    "CREATE INDEX positions_mmsi_ts_idx ON positions (mmsi, ts DESC)",
    "CREATE INDEX positions_ts_brin_idx ON positions USING BRIN (ts)",
    # --- zones -----------------------------------------------------------------------
    """
    CREATE TABLE zones (
        id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name           text NOT NULL,
        kind           text NOT NULL
            CHECK (kind IN ('channel', 'anchorage', 'restricted', 'port_limits', 'berth')),
        geom           geometry(Polygon, 4326) NOT NULL,
        speed_limit_kn real,
        active         boolean NOT NULL DEFAULT true,
        created_by     uuid REFERENCES users (id),
        created_at     timestamptz NOT NULL DEFAULT now(),
        updated_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX zones_geom_idx ON zones USING GIST (geom)",
    # --- alerts ----------------------------------------------------------------------
    """
    CREATE TABLE alerts (
        id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        dedup_key       text NOT NULL,
        type            text NOT NULL CHECK (
            type IN ('zone_entry', 'zone_exit', 'speed_limit', 'collision_risk', 'ais_lost')
        ),
        severity        text NOT NULL CHECK (severity IN ('info', 'medium', 'high')),
        state           text NOT NULL CHECK (state IN ('open', 'acknowledged', 'closed')),
        mmsi            bigint,
        other_mmsi      bigint,
        zone_id         uuid REFERENCES zones (id),
        data            jsonb NOT NULL DEFAULT '{}'::jsonb,
        opened_at       timestamptz NOT NULL DEFAULT now(),
        updated_at      timestamptz NOT NULL DEFAULT now(),
        closed_at       timestamptz,
        acknowledged_by uuid REFERENCES users (id),
        acknowledged_at timestamptz
    )
    """,
    # One open alert per detection: the same condition detected again updates it.
    "CREATE UNIQUE INDEX alerts_open_dedup_idx ON alerts (dedup_key) WHERE state <> 'closed'",
    "CREATE INDEX alerts_state_opened_idx ON alerts (state, opened_at DESC)",
]

DOWNGRADE = [
    "DROP TABLE alerts",
    "DROP TABLE zones",
    "DROP TABLE positions",  # drops its partitions too
    "DROP TABLE vessel_last_position",
    "DROP TABLE vessels",
    "DROP TABLE users",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
