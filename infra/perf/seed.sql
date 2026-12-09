-- Synthetic load for the query-plan analysis (docs/perf/consultas.md). Run on an EMPTY, migrated
-- database (`make perf` creates `harbor_perf`; it never touches the development database).
--   positions            : 300 vessels x 3 days x 1 report / 30 s  = 2,592,000 rows
--   vessel_last_position : 300 simulated + 200,000 synthetic (the "worst case" for the map query)
--   zones                : 2,000 small polygons

DO $$
DECLARE d date;
BEGIN
  FOR d IN SELECT generate_series(current_date - 2, current_date, interval '1 day')::date LOOP
    EXECUTE format(
      'CREATE TABLE IF NOT EXISTS positions_%s PARTITION OF positions FOR VALUES FROM (%L) TO (%L)',
      to_char(d, 'YYYYMMDD'), d::timestamptz, (d + 1)::timestamptz);
  END LOOP;
END $$;

INSERT INTO vessels (mmsi)
SELECT 710000000 + g FROM generate_series(1, 300) g;

INSERT INTO positions (mmsi, ts, geom, sog_kn, cog_deg, heading_deg, nav_status, source, event_id)
SELECT 710000000 + v,
       (current_date - 2)::timestamptz + s * interval '30 seconds',
       ST_SetSRID(ST_MakePoint(-46.45 + 0.25 * ((v * 37 + s * 0.3)::numeric % 100) / 100,
                               -24.10 + 0.25 * ((v * 53 + s * 0.2)::numeric % 100) / 100), 4326)::geography,
       10, 90, 85, 0, 'simulator', md5(v::text || ':' || s::text)
FROM generate_series(1, 300) v, generate_series(0, 3 * 2880 - 1) s
-- Time order, like a real feed. Rows stored vessel by vessel would make the BRIN index useless.
ORDER BY s, v;

INSERT INTO vessel_last_position (mmsi, ts, geom, sog_kn, source)
SELECT 710000000 + v, now(), (SELECT geom FROM positions p WHERE p.mmsi = 710000000 + v LIMIT 1), 10, 'simulator'
FROM generate_series(1, 300) v;

INSERT INTO vessels (mmsi) SELECT 800000000 + g FROM generate_series(1, 200000) g;
INSERT INTO vessel_last_position (mmsi, ts, geom, sog_kn, source)
SELECT 800000000 + g, now() - (random() * interval '2 hours'),
       ST_SetSRID(ST_MakePoint(-50 + random() * 10, -28 + random() * 8), 4326)::geography, 8, 'simulator'
FROM generate_series(1, 200000) g;

INSERT INTO zones (name, kind, geom)
SELECT 'zone-' || g, 'restricted',
       ST_MakeEnvelope(-50 + (g % 50) * 0.2, -28 + (g / 50) * 0.2,
                       -50 + (g % 50) * 0.2 + 0.1, -28 + (g / 50) * 0.2 + 0.1, 4326)
FROM generate_series(0, 1999) g;

ANALYZE;
