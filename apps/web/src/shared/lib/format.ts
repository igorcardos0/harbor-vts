/** Nautical formatting: degrees + decimal minutes, knots, nautical miles, UTC. */

function degMin(value: number, pos: string, neg: string, degWidth: number): string {
  const hemi = value < 0 ? neg : pos;
  const abs = Math.abs(value);
  let deg = Math.floor(abs);
  let min = Math.round((abs - deg) * 60 * 1000) / 1000;
  if (min >= 60) {
    // 12.9999999° must not print as 12°60.000'
    deg += 1;
    min = 0;
  }
  return `${String(deg).padStart(degWidth, "0")}°${min.toFixed(3).padStart(6, "0")}'${hemi}`;
}

export const formatLat = (lat: number): string => degMin(lat, "N", "S", 2);
export const formatLon = (lon: number): string => degMin(lon, "E", "W", 3);
export const formatPosition = (lat: number, lon: number): string =>
  `${formatLat(lat)} ${formatLon(lon)}`;

export const formatKnots = (sog: number | null | undefined): string =>
  sog == null ? "—" : `${sog.toFixed(1)} kn`;

export const formatCourse = (deg: number | null | undefined): string =>
  deg == null ? "—" : `${Math.round(deg).toString().padStart(3, "0")}°`;

const METERS_PER_NM = 1852;
export const formatNm = (meters: number): string => `${(meters / METERS_PER_NM).toFixed(2)} NM`;

export const formatLength = (m: number | null | undefined): string =>
  m == null ? "—" : `${Math.round(m)} m`;

export function formatUtc(date: Date): string {
  return date.toISOString().slice(11, 19) + " UTC";
}

/** "12 s ago", "4 min ago"; used for "last report" of a vessel. */
export function formatAge(seconds: number): string {
  if (seconds < 0) return "now";
  if (seconds < 60) return `${Math.round(seconds)} s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}
