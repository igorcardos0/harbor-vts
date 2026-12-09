import { atom } from "jotai";

/** Which tab the right-hand dock shows. */
export const dockTabAtom = atom<"vessel" | "alerts">("alerts");
export const dockOpenAtom = atom(true);

const selectedBase = atom<number | null>(null);

/**
 * The selected vessel (UI state only: vessel positions never go through atoms).
 * Selecting one also brings its panel forward; clearing the selection returns to the alerts.
 */
export const selectedMmsiAtom = atom(
  (get) => get(selectedBase),
  (_get, set, mmsi: number | null) => {
    set(selectedBase, mmsi);
    set(dockTabAtom, mmsi == null ? "alerts" : "vessel");
    if (mmsi != null) set(dockOpenAtom, true);
  },
);

export const focusAtom = atom<{ lat: number; lon: number; zoom?: number; key: number } | null>(
  null,
);
export const hiddenGroupsAtom = atom<ReadonlySet<string>>(new Set<string>());
export const showStoppedAtom = atom(true);
export const mapLayersAtom = atom({
  zones: true,
  labels: true,
  seamap: true,
  trails: true,
  cpa: true,
});
