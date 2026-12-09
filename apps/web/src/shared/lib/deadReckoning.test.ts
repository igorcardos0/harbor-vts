import { describe, expect, it } from "vitest";
import { MAX_EXTRAPOLATION_S, project } from "./deadReckoning";

const METERS_PER_DEG_LAT = 111_195;

describe("dead reckoning", () => {
  it("does not move a vessel without elapsed time", () => {
    expect(project(-23.98, -46.3, 12, 90, 0)).toEqual({ lat: -23.98, lon: -46.3 });
  });

  it("does not move a stopped vessel (AIS noise while moored)", () => {
    expect(project(-23.98, -46.3, 0.2, 90, 20)).toEqual({ lat: -23.98, lon: -46.3 });
  });

  it("does not move when speed or course are unknown", () => {
    expect(project(-23.98, -46.3, null, 90, 20)).toEqual({ lat: -23.98, lon: -46.3 });
    expect(project(-23.98, -46.3, 10, null, 20)).toEqual({ lat: -23.98, lon: -46.3 });
  });

  it("sails north: 10 kn for 60 s is about 0.0463 NM... capped at 30 s", () => {
    const p = project(0, 0, 10, 0, 20);
    // 10 kn = 5.144 m/s, for 20 s = 102.9 m
    expect(p.lat * METERS_PER_DEG_LAT).toBeCloseTo(102.9, 0);
    expect(p.lon).toBeCloseTo(0, 6);
  });

  it("sails east along the equator", () => {
    const p = project(0, 0, 10, 90, 20);
    expect(p.lon * METERS_PER_DEG_LAT).toBeCloseTo(102.9, 0);
    expect(p.lat).toBeCloseTo(0, 6);
  });

  it("sails south and west with the right sign", () => {
    expect(project(0, 0, 10, 180, 10).lat).toBeLessThan(0);
    expect(project(0, 0, 10, 270, 10).lon).toBeLessThan(0);
  });

  it("never extrapolates past the cap, so a silent vessel stops", () => {
    const capped = project(0, 0, 10, 0, MAX_EXTRAPOLATION_S);
    expect(project(0, 0, 10, 0, 600)).toEqual(capped);
  });

  it("wraps longitude across the antimeridian", () => {
    const p = project(0, 179.9999, 20, 90, 30);
    expect(p.lon).toBeLessThan(-179);
  });
});
