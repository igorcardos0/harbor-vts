/** Colours by vessel group. Colour is never the only cue: the panel always prints the type. */
export const GROUP_COLORS: Record<string, [number, number, number]> = {
  cargo: [56, 189, 248],
  tanker: [251, 146, 60],
  passenger: [167, 139, 250],
  tug: [52, 211, 153],
  fishing: [250, 204, 21],
  sailing: [244, 114, 182],
  other: [148, 163, 184],
};

export const GROUP_LABELS: Record<string, string> = {
  cargo: "Cargo",
  tanker: "Tanker",
  passenger: "Passenger",
  tug: "Tug / service",
  fishing: "Fishing",
  sailing: "Sailing / pleasure",
  other: "Other",
};

export const groupOf = (grp: string | null): string => (grp && grp in GROUP_COLORS ? grp : "other");
export const colorOf = (grp: string | null): [number, number, number] =>
  GROUP_COLORS[groupOf(grp)] ?? [148, 163, 184];

export const ZONE_COLORS: Record<string, [number, number, number]> = {
  speed_limit: [250, 204, 21],
  anchorage: [56, 189, 248],
  restricted: [248, 113, 113],
  port: [148, 163, 184],
  berth: [52, 211, 153],
};
