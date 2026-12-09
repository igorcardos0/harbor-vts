\set ON_ERROR_STOP on
\pset pager off
\timing off
SELECT 'positions=' || (SELECT count(*) FROM positions) || ' last_position=' ||
       (SELECT count(*) FROM vessel_last_position) || ' zones=' || (SELECT count(*) FROM zones) AS volume;

\echo '=== Q1 vessels in the visible area (map)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT mmsi, ts, ST_Y(geom::geometry), ST_X(geom::geometry), sog_kn
FROM vessel_last_position
WHERE geom && ST_MakeEnvelope(-46.40, -24.05, -46.25, -23.90, 4326)::geography
  AND ts > now() - interval '30 minutes';

\echo '=== Q1 WITHOUT the GiST index (before)'
BEGIN;
DROP INDEX vessel_last_position_geom_idx;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT mmsi, ts FROM vessel_last_position
WHERE geom && ST_MakeEnvelope(-46.40, -24.05, -46.25, -23.90, 4326)::geography
  AND ts > now() - interval '30 minutes';
ROLLBACK;

\echo '=== Q2 track of one vessel, 1 hour (partition pruning + primary key)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT ts, geom, sog_kn FROM positions
WHERE mmsi = 710000042
  AND ts BETWEEN current_date::timestamptz + interval '10 hours' AND current_date::timestamptz + interval '11 hours'
ORDER BY ts;

\echo '=== Q2 WITHOUT the primary key (before: no index on mmsi)'
BEGIN;
ALTER TABLE positions DROP CONSTRAINT positions_pkey;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT ts, geom, sog_kn FROM positions
WHERE mmsi = 710000042
  AND ts BETWEEN current_date::timestamptz + interval '10 hours' AND current_date::timestamptz + interval '11 hours'
ORDER BY ts;
ROLLBACK;

\echo '=== Q3 playback: every vessel in the area, 10 minutes, one sample per vessel per 10 s (BRIN autosummarize on, right after the load)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT DISTINCT ON (mmsi, bucket) mmsi, date_bin('10 seconds', ts, TIMESTAMPTZ '2000-01-01') AS bucket, geom
FROM positions
WHERE ts BETWEEN current_date::timestamptz + interval '10 hours' AND current_date::timestamptz + interval '10 hours 10 minutes'
  AND geom && ST_MakeEnvelope(-46.45, -24.10, -46.20, -23.85, 4326)::geography
ORDER BY mmsi, bucket, ts DESC;

VACUUM positions;
\echo '=== Q3 again after VACUUM (BRIN ranges summarized)'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT DISTINCT ON (mmsi, bucket) mmsi, date_bin('10 seconds', ts, TIMESTAMPTZ '2000-01-01') AS bucket, geom
FROM positions
WHERE ts BETWEEN current_date::timestamptz + interval '10 hours' AND current_date::timestamptz + interval '10 hours 10 minutes'
  AND geom && ST_MakeEnvelope(-46.45, -24.10, -46.20, -23.85, 4326)::geography
ORDER BY mmsi, bucket, ts DESC;

\echo '=== Q4 which zones contain a point'
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT id, name FROM zones z
WHERE ST_Contains(z.geom, ST_SetSRID(ST_MakePoint(-49.55, -27.55), 4326));

\echo '=== Q4 WITHOUT the GiST index (before)'
BEGIN;
DROP INDEX zones_geom_idx;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT id, name FROM zones z
WHERE ST_Contains(z.geom, ST_SetSRID(ST_MakePoint(-49.55, -27.55), 4326));
ROLLBACK;
