/**
 * Dead reckoning: estimate where a vessel is *now* from its last report, speed and course.
 * The server sends one position per second; between two frames the vessel is drawn on its
 * projected track, so the motion is smooth without any extra network traffic.
 */

const EARTH_RADIUS_M = 6_371_000;
const METERS_PER_KNOT_SECOND = 1852 / 3600;
/** Never extrapolate further than this: a silent vessel must not sail on forever. */
export const MAX_EXTRAPOLATION_S = 30;
/** Below this speed a vessel is considered stopped (AIS noise while moored). */
export const STOPPED_KN = 0.5;

export interface Projected {
  lat: number;
  lon: number;
}

export function project(
  lat: number,
  lon: number,
  sogKn: number | null,
  cogDeg: number | null,
  elapsedS: number,
): Projected {
  if (sogKn == null || cogDeg == null || sogKn < STOPPED_KN || elapsedS <= 0) return { lat, lon };
  const t = Math.min(elapsedS, MAX_EXTRAPOLATION_S);
  const distance = sogKn * METERS_PER_KNOT_SECOND * t;
  const angular = distance / EARTH_RADIUS_M;
  const bearing = (cogDeg * Math.PI) / 180;
  const phi1 = (lat * Math.PI) / 180;
  const lambda1 = (lon * Math.PI) / 180;
  const phi2 = Math.asin(
    Math.sin(phi1) * Math.cos(angular) + Math.cos(phi1) * Math.sin(angular) * Math.cos(bearing),
  );
  const lambda2 =
    lambda1 +
    Math.atan2(
      Math.sin(bearing) * Math.sin(angular) * Math.cos(phi1),
      Math.cos(angular) - Math.sin(phi1) * Math.sin(phi2),
    );
  return { lat: (phi2 * 180) / Math.PI, lon: (((lambda2 * 180) / Math.PI + 540) % 360) - 180 };
}
