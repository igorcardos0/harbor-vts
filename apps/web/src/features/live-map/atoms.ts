import { atom } from "jotai";

/** UI state only. Vessel positions never go through atoms (see vesselStore). */
export const selectedMmsiAtom = atom<number | null>(null);
export const focusAtom = atom<{ lat: number; lon: number; zoom?: number; key: number } | null>(
  null,
);
export const hiddenGroupsAtom = atom<ReadonlySet<string>>(new Set<string>());
export const showStoppedAtom = atom(true);
export const mapLayersAtom = atom({ zones: true, labels: true, seamap: true, trails: true });
