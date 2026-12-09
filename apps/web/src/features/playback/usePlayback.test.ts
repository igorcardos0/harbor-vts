import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { vesselStore } from "../live-map/vesselStore";
import { buildTimeline } from "./timeline";
import { usePlayback, type VesselMeta } from "./usePlayback";

const timeline = buildTimeline(
  [
    { t: 1000, items: [{ mmsi: 1, t: 1000, lat: -24, lon: -46.3, sog: 10, cog: 90 }] },
    { t: 1010, items: [{ mmsi: 1, t: 1010, lat: -24, lon: -46.2, sog: 10, cog: 90 }] },
  ],
  1000,
  1010,
);
const meta = new Map<number, VesselMeta>([[1, { name: "SIM-0001", grp: "cargo", len: 200 }]]);

describe("usePlayback", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] });
    vesselStore.clear();
  });
  afterEach(() => vi.useRealTimers());

  it("is null until there is a timeline", () => {
    const { result } = renderHook(() => usePlayback(null, meta));
    expect(result.current).toBeNull();
  });

  it("draws the first instant at once, with the vessel's name", () => {
    renderHook(() => usePlayback(timeline, meta));
    expect(vesselStore.get(1)?.lat).toBeCloseTo(-24, 6);
    expect(vesselStore.get(1)?.name).toBe("SIM-0001");
  });

  it("seeking moves the vessel to the interpolated position, forwards and backwards", () => {
    const { result } = renderHook(() => usePlayback(timeline, meta));
    act(() => result.current?.seek(1005));
    expect(vesselStore.get(1)?.lon).toBeCloseTo(-46.25, 6);
    act(() => result.current?.seek(1000));
    expect(vesselStore.get(1)?.lon).toBeCloseTo(-46.3, 6);
    expect(result.current?.time).toBe(1000);
  });

  it("plays on the animation frames and stops at the end", () => {
    const { result } = renderHook(() => usePlayback(timeline, meta));
    act(() => result.current?.setSpeed(60));
    act(() => result.current?.toggle());
    expect(result.current?.playing).toBe(true);
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(result.current?.playing).toBe(false);
    expect(result.current?.time).toBe(1010);
    expect(vesselStore.get(1)?.lon).toBeCloseTo(-46.2, 6);
  });

  it("empties the store when the player goes away", () => {
    const { unmount } = renderHook(() => usePlayback(timeline, meta));
    unmount();
    expect(vesselStore.size).toBe(0);
  });
});
