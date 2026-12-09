import { beforeEach, describe, expect, it, vi } from "vitest";
import { VesselStore, type PositionItem } from "./vesselStore";

const pos = (mmsi: number, t: number, extra: Partial<PositionItem> = {}): PositionItem => ({
  mmsi,
  lat: -23.98,
  lon: -46.3,
  sog: 10,
  cog: 90,
  hdg: 90,
  st: 0,
  t,
  ...extra,
});

describe("VesselStore", () => {
  let store: VesselStore;
  beforeEach(() => {
    store = new VesselStore();
  });

  it("keeps one entry per vessel and the newest report", () => {
    store.upsertPositions([pos(1, 100), pos(1, 101, { lat: -23.9 }), pos(2, 100)]);
    expect(store.size).toBe(2);
    expect(store.get(1)?.lat).toBe(-23.9);
  });

  it("ignores a message older than the one it already has", () => {
    store.upsertPositions([pos(1, 200, { lat: -23.9 })]);
    store.upsertPositions([pos(1, 100, { lat: -24.5 })]); // late snapshot
    expect(store.get(1)?.lat).toBe(-23.9);
  });

  it("accepts a message with the same timestamp (idempotent redelivery)", () => {
    store.upsertPositions([pos(1, 100)]);
    store.upsertPositions([pos(1, 100)]);
    expect(store.size).toBe(1);
  });

  it("records the local arrival time used by dead reckoning", () => {
    store.upsertPositions([pos(1, 100)], 5000);
    expect(store.get(1)?.rxAt).toBe(5000);
  });

  it("marks itself dirty and bumps the version on every write", () => {
    expect(store.dirty).toBe(false);
    const before = store.version;
    store.upsertPositions([pos(1, 100)]);
    expect(store.dirty).toBe(true);
    expect(store.version).toBe(before + 1);
  });

  it("notifies subscribers, and stops after unsubscribe", () => {
    const listener = vi.fn();
    const off = store.subscribe(listener);
    store.upsertPositions([pos(1, 100)]);
    off();
    store.upsertPositions([pos(1, 101)]);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("merges static data into a known vessel and keeps it on later positions", () => {
    store.upsertPositions([pos(1, 100)]);
    store.upsertStatics([{ mmsi: 1, name: "MSC SANTOS", grp: "cargo", len: 300 }]);
    store.upsertPositions([pos(1, 101)]); // no name in this message
    expect(store.get(1)).toMatchObject({ name: "MSC SANTOS", grp: "cargo", len: 300 });
  });

  it("ignores static data for a vessel it has never seen", () => {
    store.upsertStatics([{ mmsi: 9, name: "GHOST", grp: null, len: null }]);
    expect(store.size).toBe(0);
  });

  it("takes names that come with a position snapshot", () => {
    store.upsertPositions([pos(1, 100, { name: "SNAP", grp: "tanker", len: 200 })]);
    expect(store.get(1)?.name).toBe("SNAP");
  });

  it("prunes vessels that have been silent for too long", () => {
    store.upsertPositions([pos(1, 1000), pos(2, 100)]);
    expect(store.prune(1100, 600)).toBe(1);
    expect(store.get(2)).toBeUndefined();
    expect(store.get(1)).toBeDefined();
  });

  it("handles a large burst quickly", () => {
    const items = Array.from({ length: 5000 }, (_, i) => pos(i, 100));
    const start = performance.now();
    store.upsertPositions(items);
    expect(store.size).toBe(5000);
    expect(performance.now() - start).toBeLessThan(200);
  });
});

describe("replaceAll (playback)", () => {
  it("replaces everything and accepts times older than before", () => {
    const store = new VesselStore();
    store.upsertPositions([{ mmsi: 1, lat: 1, lon: 1, t: 200 }]);
    store.replaceAll([{ mmsi: 2, lat: 2, lon: 2, t: 100, name: "B" }]);
    expect(store.get(1)).toBeUndefined();
    expect(store.get(2)?.name).toBe("B");
    store.replaceAll([{ mmsi: 2, lat: 3, lon: 3, t: 50 }]);
    expect(store.get(2)?.t).toBe(50);
    expect(store.size).toBe(1);
  });
});
