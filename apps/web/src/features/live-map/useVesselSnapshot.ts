import { useEffect, useState } from "react";
import { vesselStore, type Vessel } from "./vesselStore";

/** Re-renders the caller every `everyMs`; returns the wall clock (ms) of the last tick. */
export function useClock(everyMs: number): number {
  const [tick, setTick] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setTick(Date.now()), everyMs);
    return () => clearInterval(id);
  }, [everyMs]);
  return tick;
}

/**
 * One vessel from the store, refreshed at most once per `everyMs`, so a busy feed cannot
 * re-render the panel. `nowMs` is the wall clock of that refresh (for "x s ago" labels).
 */
export function useVessel(
  mmsi: number | null,
  everyMs = 1000,
): { vessel: Vessel | null; nowMs: number } {
  const nowMs = useClock(everyMs);
  return { vessel: mmsi == null ? null : (vesselStore.get(mmsi) ?? null), nowMs };
}
