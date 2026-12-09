/**
 * Where vessel positions live. It is a plain module, NOT React state: the WebSocket can deliver
 * thousands of updates and none of them may re-render the React tree. The map's frame loop reads
 * from here; React components read a throttled snapshot (see useVesselSnapshot).
 */

export interface Vessel {
  mmsi: number;
  lat: number;
  lon: number;
  sog: number | null;
  cog: number | null;
  hdg: number | null;
  st: number | null;
  /** Report time, epoch seconds (from the AIS source, not from this browser). */
  t: number;
  /** Local time (performance.now, ms) when it arrived: the base for dead reckoning. */
  rxAt: number;
  name: string | null;
  grp: string | null;
  len: number | null;
}

export interface PositionItem {
  mmsi: number;
  lat: number;
  lon: number;
  sog?: number | null;
  cog?: number | null;
  hdg?: number | null;
  st?: number | null;
  t: number;
  name?: string | null;
  grp?: string | null;
  len?: number | null;
}

export interface StaticItem {
  mmsi: number;
  name: string | null;
  grp: string | null;
  len: number | null;
}

type Listener = () => void;

export class VesselStore {
  private vessels = new Map<number, Vessel>();
  private listeners = new Set<Listener>();
  /** Set on every write; the render loop clears it after it drew. */
  dirty = false;
  /** Bumped on every write: lets React hooks know "something changed" without copying data. */
  version = 0;

  get size(): number {
    return this.vessels.size;
  }

  get(mmsi: number): Vessel | undefined {
    return this.vessels.get(mmsi);
  }

  values(): IterableIterator<Vessel> {
    return this.vessels.values();
  }

  upsertPositions(items: readonly PositionItem[], now: number = performance.now()): void {
    for (const item of items) {
      const known = this.vessels.get(item.mmsi);
      // Messages can arrive out of order (snapshot vs. live): never go back in time.
      if (known && item.t < known.t) continue;
      this.vessels.set(item.mmsi, {
        mmsi: item.mmsi,
        lat: item.lat,
        lon: item.lon,
        sog: item.sog ?? null,
        cog: item.cog ?? null,
        hdg: item.hdg ?? null,
        st: item.st ?? null,
        t: item.t,
        rxAt: now,
        name: item.name ?? known?.name ?? null,
        grp: item.grp ?? known?.grp ?? null,
        len: item.len ?? known?.len ?? null,
      });
    }
    this.touch();
  }

  upsertStatics(items: readonly StaticItem[]): void {
    for (const item of items) {
      const known = this.vessels.get(item.mmsi);
      if (!known) continue; // a name for a vessel we have never seen: the position will carry it
      known.name = item.name ?? known.name;
      known.grp = item.grp ?? known.grp;
      known.len = item.len ?? known.len;
    }
    this.touch();
  }

  /** Remove vessels that have been silent for a long time, so the map does not fill with ghosts. */
  prune(nowEpochS: number, maxAgeS: number): number {
    let removed = 0;
    for (const [mmsi, v] of this.vessels) {
      if (nowEpochS - v.t > maxAgeS) {
        this.vessels.delete(mmsi);
        removed++;
      }
    }
    if (removed) this.touch();
    return removed;
  }

  /**
   * Replace everything at once (playback). Unlike `upsertPositions` it accepts older times: the
   * user can drag the timeline backwards.
   */
  replaceAll(items: readonly PositionItem[], now: number = performance.now()): void {
    this.vessels.clear();
    for (const item of items) {
      this.vessels.set(item.mmsi, {
        mmsi: item.mmsi,
        lat: item.lat,
        lon: item.lon,
        sog: item.sog ?? null,
        cog: item.cog ?? null,
        hdg: item.hdg ?? null,
        st: item.st ?? null,
        t: item.t,
        rxAt: now,
        name: item.name ?? null,
        grp: item.grp ?? null,
        len: item.len ?? null,
      });
    }
    this.touch();
  }

  clear(): void {
    this.vessels.clear();
    this.touch();
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private touch(): void {
    this.dirty = true;
    this.version++;
    for (const l of this.listeners) l();
  }
}

/** The app-wide instance. Tests create their own. */
export const vesselStore = new VesselStore();

// Dev-only handle used by the performance measurements in docs/perf/frontend.md.
if (import.meta.env.DEV) {
  (window as unknown as { __vesselStore: VesselStore }).__vesselStore = vesselStore;
}
