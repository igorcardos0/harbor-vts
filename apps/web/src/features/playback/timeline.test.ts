import { describe, expect, it } from "vitest";
import {
  HOLD_MAX_S,
  buildTimeline,
  lerpAngle,
  sampleAt,
  sampleVessel,
  type PlaybackFrameDto,
  type Sample,
} from "./timeline";

const s = (t: number, lat: number, lon: number, extra: Partial<Sample> = {}): Sample => ({
  t,
  lat,
  lon,
  sog: 10,
  cog: 90,
  hdg: 90,
  st: 0,
  ...extra,
});

describe("lerpAngle", () => {
  it("goes the short way around north", () => {
    expect(lerpAngle(350, 10, 0.5)).toBeCloseTo(0, 5);
    expect(lerpAngle(10, 350, 0.5)).toBeCloseTo(0, 5);
  });
  it("is plain interpolation when there is no wrap", () => {
    expect(lerpAngle(90, 180, 0.5)).toBeCloseTo(135, 5);
  });
  it("returns the ends at 0 and 1", () => {
    expect(lerpAngle(30, 200, 0)).toBeCloseTo(30, 5);
    expect(lerpAngle(30, 200, 1)).toBeCloseTo(200, 5);
  });
});

describe("sampleVessel", () => {
  const track = [s(100, -24, -46.3), s(110, -24.01, -46.29), s(120, -24.02, -46.28)];

  it("interpolates linearly between two samples", () => {
    const p = sampleVessel(track, 105);
    expect(p?.lat).toBeCloseTo(-24.005, 6);
    expect(p?.lon).toBeCloseTo(-46.295, 6);
  });
  it("is exact on a sample", () => {
    expect(sampleVessel(track, 110)?.lat).toBeCloseTo(-24.01, 8);
  });
  it("hides a vessel that has not reported yet", () => {
    expect(sampleVessel(track, 99)).toBeNull();
  });
  it("holds the last position for a while, then hides it", () => {
    expect(sampleVessel(track, 120 + HOLD_MAX_S)?.lat).toBeCloseTo(-24.02, 8);
    expect(sampleVessel(track, 120 + HOLD_MAX_S + 1)).toBeNull();
  });
  it("does not draw a line across a long silence: waits at the old place, then jumps", () => {
    const gap = [s(0, -24, -46.3), s(600, -24.1, -46.2)];
    expect(sampleVessel(gap, 300)?.lat).toBeCloseTo(-24, 8);
    expect(sampleVessel(gap, 600)?.lat).toBeCloseTo(-24.1, 8);
  });
  it("turns the course the short way", () => {
    const turn = [s(0, -24, -46, { cog: 350, hdg: 350 }), s(10, -24, -46, { cog: 10, hdg: 10 })];
    expect(sampleVessel(turn, 5)?.cog).toBeCloseTo(0, 5);
  });
  it("keeps null speed and course instead of inventing numbers", () => {
    const nulls = [s(0, -24, -46, { sog: null, cog: null }), s(10, -24, -46)];
    const p = sampleVessel(nulls, 5);
    expect(p?.sog).toBeNull();
    expect(p?.cog).toBeNull();
  });
});

describe("buildTimeline / sampleAt", () => {
  const frames: PlaybackFrameDto[] = [
    {
      t: 20,
      items: [
        { mmsi: 2, t: 22, lat: -24, lon: -46 },
        { mmsi: 1, t: 21, lat: -23, lon: -46 },
      ],
    },
    { t: 10, items: [{ mmsi: 1, t: 11, lat: -23.1, lon: -46 }] },
  ];

  it("groups samples per vessel and sorts them by time, whatever the frame order", () => {
    const tl = buildTimeline(frames, 0, 100);
    expect(tl.tracks.get(1)?.map((x) => x.t)).toEqual([11, 21]);
    expect(tl.tracks.get(2)?.map((x) => x.t)).toEqual([22]);
    expect([tl.start, tl.end]).toEqual([0, 100]);
  });

  it("lists only the vessels that exist at that instant", () => {
    const tl = buildTimeline(frames, 0, 100);
    expect(sampleAt(tl, 15).map((p) => p.mmsi)).toEqual([1]);
    expect(
      sampleAt(tl, 30)
        .map((p) => p.mmsi)
        .sort(),
    ).toEqual([1, 2]);
    expect(sampleAt(tl, 5)).toEqual([]);
  });

  it("handles an empty history", () => {
    expect(sampleAt(buildTimeline([], 0, 10), 5)).toEqual([]);
  });
});
