import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// SIM-COLLISION-A sails a straight line at 12 kn. The test puts a restricted zone on its path,
// a couple of minutes ahead, and waits for the alert engine to report the entry. It covers the
// whole chain: admin API -> database -> alert engine (zone reload) -> Kafka -> API -> alerts list.
const MMSI = 710999001;
const NM_M = 1852;

interface StoreHandle {
  __vesselStore?: {
    get(mmsi: number): { lat: number; lon: number; cog?: number | null } | undefined;
  };
}

test("a zone drawn on the path of a simulated vessel raises a zone_entry alert", async ({
  page,
}) => {
  test.setTimeout(6 * 60_000);
  await login(page, "admin");

  await expect
    .poll(
      () =>
        page.evaluate(
          (m) => (window as unknown as StoreHandle).__vesselStore?.get(m) ?? null,
          MMSI,
        ),
      {
        timeout: 60_000,
      },
    )
    .not.toBeNull();
  const ship = await page.evaluate(
    (m) => (window as unknown as StoreHandle).__vesselStore?.get(m),
    MMSI,
  );
  if (!ship) throw new Error("vessel not on the map");

  // Centre 1 NM ahead along its course (east or west), 250 m of half-size.
  const eastbound = (ship.cog ?? 90) < 180;
  const kmPerDegLon = 111.32 * Math.cos((ship.lat * Math.PI) / 180);
  const ahead = ((1 * NM_M) / 1000 / kmPerDegLon) * (eastbound ? 1 : -1);
  const halfLon = 0.25 / kmPerDegLon;
  const halfLat = 0.25 / 111.32;
  const cx = ship.lon + ahead;
  const ring = [
    [cx - halfLon, ship.lat - halfLat],
    [cx + halfLon, ship.lat - halfLat],
    [cx + halfLon, ship.lat + halfLat],
    [cx - halfLon, ship.lat + halfLat],
    [cx - halfLon, ship.lat - halfLat],
  ];
  const token = (await page.evaluate(() => localStorage.getItem("harbor.session"))) ?? "{}";
  const headers = { Authorization: `Bearer ${(JSON.parse(token) as { token: string }).token}` };

  const created = await page.request.post("/api/zones", {
    headers,
    data: {
      type: "Feature",
      properties: { name: `E2E restricted ${Date.now()}`, kind: "restricted", active: true },
      geometry: { type: "Polygon", coordinates: [ring] },
    },
  });
  expect(created.ok()).toBeTruthy();
  const zoneId = ((await created.json()) as { id: string }).id;
  expect(zoneId).toBeTruthy();

  try {
    await expect
      .poll(
        async () => {
          const res = await page.request.get("/api/alerts?state=open&type=zone_entry&limit=50", {
            headers,
          });
          const items = (
            (await res.json()) as { items: { mmsi: number; zone_id: string | null }[] }
          ).items;
          return items.some((a) => a.mmsi === MMSI && a.zone_id === zoneId);
        },
        { timeout: 5 * 60_000, intervals: [5_000] },
      )
      .toBe(true);
  } finally {
    await page.request.delete(`/api/zones/${zoneId}`, { headers });
  }
});
