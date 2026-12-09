import { describe, expect, it } from "vitest";
import { VesselStore } from "../vesselStore";
import { buildRenderVessels } from "./vesselLayers";

const base = { lat: -23.98, lon: -46.3, hdg: 90, st: 0, t: 100 };

function store(): VesselStore {
  const s = new VesselStore();
  s.upsertPositions(
    [
      { ...base, mmsi: 1, sog: 12, cog: 90, grp: "cargo", name: "A" },
      { ...base, mmsi: 2, sog: 0, cog: 0, grp: "tanker", name: "B" },
      { ...base, mmsi: 3, sog: 8, cog: 10, hdg: null, grp: null, name: null },
    ],
    1000,
  );
  return s;
}

describe("buildRenderVessels", () => {
  const none = { hiddenGroups: new Set<string>(), showStopped: true };

  it("draws moving vessels as arrows and stopped ones as dots", () => {
    const out = buildRenderVessels(store(), 1000, none);
    expect(out.find((v) => v.mmsi === 1)?.icon).toBe("arrow");
    expect(out.find((v) => v.mmsi === 2)?.icon).toBe("dot");
  });

  it("rotates by heading, falling back to course, counter-clockwise for deck.gl", () => {
    const out = buildRenderVessels(store(), 1000, none);
    expect(out.find((v) => v.mmsi === 1)?.angle).toBe(-90);
    expect(out.find((v) => v.mmsi === 3)?.angle).toBe(-10);
  });

  it("moves a vessel between server frames (dead reckoning)", () => {
    const at0 = buildRenderVessels(store(), 1000, none).find((v) => v.mmsi === 1);
    const at10 = buildRenderVessels(store(), 11_000, none).find((v) => v.mmsi === 1);
    expect(at10?.position[0]).toBeGreaterThan(at0?.position[0] ?? 0); // sailing east
  });

  it("hides a whole vessel type", () => {
    const out = buildRenderVessels(store(), 1000, { ...none, hiddenGroups: new Set(["tanker"]) });
    expect(out.map((v) => v.mmsi)).not.toContain(2);
  });

  it("treats an unknown type as 'other'", () => {
    const out = buildRenderVessels(store(), 1000, { ...none, hiddenGroups: new Set(["other"]) });
    expect(out.map((v) => v.mmsi)).not.toContain(3);
  });

  it("can hide stopped vessels", () => {
    const out = buildRenderVessels(store(), 1000, { ...none, showStopped: false });
    expect(out.map((v) => v.mmsi)).toEqual([1, 3]);
  });
});
