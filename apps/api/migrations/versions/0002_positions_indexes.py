"""Fix the indexes of `positions` after measuring them (docs/perf/consultas.md).

1. Drop `positions_mmsi_ts_idx (mmsi, ts DESC)`: the primary key `(mmsi, ts)` already serves
   `WHERE mmsi = ? AND ts BETWEEN ...` in both directions (a B-tree can be read backwards), the
   plan and the timing were the same without it, and it cost 45 MB per day of data plus a second
   index write on every insert.
2. Recreate the BRIN index with `autosummarize = on`. A BRIN range that is not summarized yet is
   always returned as "may match", so the partition of the current day (the one being filled)
   was scanned whole by playback queries until a VACUUM ran: 135 ms and 14,036 blocks, against
   6 ms and 212 blocks once summarized.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX positions_mmsi_ts_idx")
    op.execute("DROP INDEX positions_ts_brin_idx")
    op.execute(
        "CREATE INDEX positions_ts_brin_idx ON positions USING BRIN (ts) WITH (autosummarize = on)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX positions_ts_brin_idx")
    op.execute("CREATE INDEX positions_ts_brin_idx ON positions USING BRIN (ts)")
    op.execute("CREATE INDEX positions_mmsi_ts_idx ON positions (mmsi, ts DESC)")
