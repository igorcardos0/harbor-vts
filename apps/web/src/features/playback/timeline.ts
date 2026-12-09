/**
 * Playback data model. The API returns each vessel's position every `step_s` seconds; the player
 * runs at 15 fps and at up to 60x, so between two samples a vessel is placed by linear
 * interpolation. Pure functions only: the player and the tests share them.
 */
import type { PositionItem } from "../live-map/vesselStore";

export interface Sample {
  /** Report time, epoch seconds. */
  t: number;
  lat: number;
  lon: number;
  sog: number | null;
  cog: number | null;
  hdg: number | null;
  st: number | null;
}

export interface Timeline {
  /** The interval that was asked for (epoch seconds): the slider covers all of it. */
  start: number;
  end: number;
  tracks: ReadonlyMap<number, readonly Sample[]>;
}

export interface PlaybackFrameDto {
  t: number;
  items: readonly {
    mmsi: number;
    t: number;
    lat: number;
    lon: number;
    sog?: number | null;
    cog?: number | null;
    hdg?: number | null;
    st?: number | null;
  }[];
}

/** Two samples this close are joined by a straight line; further apart, the vessel waits. */
export const INTERPOLATE_MAX_GAP_S = 120;
/** A vessel with no newer report is kept on the map this long, then it disappears. */
export const HOLD_MAX_S = 600;

export function buildTimeline(
  frames: readonly PlaybackFrameDto[],
  start: number,
  end: number,
): Timeline {
  const tracks = new Map<number, Sample[]>();
  for (const frame of frames) {
    for (const item of frame.items) {
      const sample: Sample = {
        t: item.t,
        lat: item.lat,
        lon: item.lon,
        sog: item.sog ?? null,
        cog: item.cog ?? null,
        hdg: item.hdg ?? null,
        st: item.st ?? null,
      };
      const list = tracks.get(item.mmsi);
      if (list) list.push(sample);
      else tracks.set(item.mmsi, [sample]);
    }
  }
  for (const list of tracks.values()) list.sort((a, b) => a.t - b.t);
  return { start, end, tracks };
}

/** Index of the last sample with `t <= time`, or -1. */
function lastAtOrBefore(samples: readonly Sample[], time: number): number {
  let lo = 0;
  let hi = samples.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if ((samples[mid] as Sample).t <= time) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}

/** Shortest-way interpolation of an angle in degrees (350° → 10° goes through 0°, not 180°). */
export function lerpAngle(a: number, b: number, f: number): number {
  const delta = ((((b - a) % 360) + 540) % 360) - 180;
  return (a + delta * f + 360) % 360;
}

const lerp = (a: number, b: number, f: number): number => a + (b - a) * f;
const lerpOrKeep = (a: number | null, b: number | null, f: number): number | null =>
  a == null || b == null ? a : lerp(a, b, f);
const lerpAngleOrKeep = (a: number | null, b: number | null, f: number): number | null =>
  a == null || b == null ? a : lerpAngle(a, b, f);

/** Where one vessel is at `time`, or null when it should not be on the map. */
export function sampleVessel(samples: readonly Sample[], time: number): Sample | null {
  const i = lastAtOrBefore(samples, time);
  if (i < 0) return null; // not reported yet
  const a = samples[i] as Sample;
  const b = samples[i + 1];
  if (b && b.t - a.t <= INTERPOLATE_MAX_GAP_S) {
    const f = (time - a.t) / (b.t - a.t);
    return {
      t: time,
      lat: lerp(a.lat, b.lat, f),
      lon: lerp(a.lon, b.lon, f),
      sog: lerpOrKeep(a.sog, b.sog, f),
      cog: lerpAngleOrKeep(a.cog, b.cog, f),
      hdg: lerpAngleOrKeep(a.hdg, b.hdg, f),
      st: a.st,
    };
  }
  if (time - a.t > HOLD_MAX_S) return null; // silent for too long
  return { ...a, t: time };
}

/** Every vessel on the map at `time`, ready for the vessel store. */
export function sampleAt(timeline: Timeline, time: number): PositionItem[] {
  const out: PositionItem[] = [];
  for (const [mmsi, samples] of timeline.tracks) {
    const s = sampleVessel(samples, time);
    if (s) out.push({ mmsi, ...s });
  }
  return out;
}
