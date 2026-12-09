import { formatNm } from "../../shared/lib/format";

export const TYPE_LABEL: Record<string, string> = {
  collision_risk: "Collision risk",
  speed_limit: "Speed limit exceeded",
  zone_entry: "Restricted zone entry",
  zone_exit: "Left restricted zone",
  ais_lost: "AIS signal lost",
};

export const SEVERITY_RANK: Record<string, number> = { high: 0, medium: 1, info: 2 };

export { severityStyle } from "../../shared/ui/SeverityBadge";

const num = (v: unknown): number | null => (typeof v === "number" ? v : null);

/** One line of numbers that matters for each kind of alert. */
export function describe(type: string, data: Record<string, unknown>): string {
  switch (type) {
    case "collision_risk": {
      const cpa = num(data.cpa_nm);
      const tcpa = num(data.tcpa_min);
      return `CPA ${cpa?.toFixed(2) ?? "—"} NM · TCPA ${tcpa?.toFixed(1) ?? "—"} min`;
    }
    case "speed_limit": {
      const sog = num(data.sog_kn);
      const limit = num(data.limit_kn);
      return `${sog?.toFixed(1) ?? "—"} kn in a ${limit ?? "—"} kn zone`;
    }
    case "zone_entry":
    case "zone_exit":
      return String(data.zone ?? "");
    case "ais_lost": {
      const s = num(data.silent_s);
      return s == null ? "" : `silent for ${Math.round(s / 60)} min`;
    }
    default:
      return "";
  }
}

export const distanceLabel = (nm: number): string => formatNm(nm * 1852);
