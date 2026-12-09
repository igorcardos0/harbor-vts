import {
  IconLayer,
  LineLayer,
  PathLayer,
  ScatterplotLayer,
  TextLayer,
  GeoJsonLayer,
} from "@deck.gl/layers";
import type { Layer } from "@deck.gl/core";
import { project, STOPPED_KN } from "../../../shared/lib/deadReckoning";
import type { IconAtlas } from "../iconAtlas";
import { colorOf, groupOf, ZONE_COLORS } from "../vesselStyle";
import type { VesselStore } from "../vesselStore";

export interface RenderVessel {
  mmsi: number;
  position: [number, number];
  /** Degrees counter-clockwise, as deck.gl wants (a heading of 90° east is -90). */
  angle: number;
  color: [number, number, number];
  icon: "arrow" | "dot";
  name: string | null;
}

export interface Filters {
  hiddenGroups: ReadonlySet<string>;
  showStopped: boolean;
  /** Dead reckoning on (live, the default) or off (playback). */
  extrapolate?: boolean;
}

/**
 * Turns the store into the array deck.gl draws, applying filters and dead reckoning.
 * `nowMs` is performance.now(); positions are extrapolated from the local arrival time.
 */
export function buildRenderVessels(
  store: VesselStore,
  nowMs: number,
  filters: Filters,
): RenderVessel[] {
  const out: RenderVessel[] = [];
  for (const v of store.values()) {
    if (filters.hiddenGroups.has(groupOf(v.grp))) continue;
    const stopped = v.sog == null || v.sog < STOPPED_KN;
    if (stopped && !filters.showStopped) continue;
    // Playback already interpolates between real samples: extrapolating on top would double-move.
    const p =
      filters.extrapolate === false
        ? { lat: v.lat, lon: v.lon }
        : project(v.lat, v.lon, v.sog, v.cog, (nowMs - v.rxAt) / 1000);
    const heading = v.hdg ?? v.cog ?? 0;
    out.push({
      mmsi: v.mmsi,
      position: [p.lon, p.lat],
      angle: -heading,
      color: colorOf(v.grp),
      icon: stopped ? "dot" : "arrow",
      name: v.name,
    });
  }
  return out;
}

export interface LayerInputs {
  vessels: RenderVessel[];
  atlas: IconAtlas | null;
  selected: RenderVessel | null;
  zones: GeoJSON.FeatureCollection | null;
  trail: [number, number][] | null;
  showLabels: boolean;
  zoom: number;
  /** Open collision alerts: draw a line between the two vessels involved. */
  cpaPairs?: readonly CpaPair[];
}

export interface CpaPair {
  mmsi: number;
  other: number;
  severity: string;
}

export function buildLayers(i: LayerInputs): Layer[] {
  const layers: Layer[] = [];
  if (i.zones) {
    layers.push(
      new GeoJsonLayer({
        id: "zones",
        data: i.zones,
        stroked: true,
        filled: true,
        getFillColor: (f) => [...(ZONE_COLORS[f.properties?.kind] ?? [148, 163, 184]), 38],
        getLineColor: (f) => [...(ZONE_COLORS[f.properties?.kind] ?? [148, 163, 184]), 200],
        getLineWidth: 1.5,
        lineWidthUnits: "pixels",
      }),
    );
  }
  if (i.trail && i.trail.length > 1) {
    layers.push(
      new PathLayer<{ path: [number, number][] }>({
        id: "trail",
        data: [{ path: i.trail }],
        getPath: (d) => d.path,
        getColor: [250, 250, 250, 170],
        getWidth: 2,
        widthUnits: "pixels",
      }),
    );
  }
  if (i.cpaPairs?.length) {
    const byMmsi = new Map(i.vessels.map((v) => [v.mmsi, v]));
    const lines = i.cpaPairs.flatMap((pair) => {
      const a = byMmsi.get(pair.mmsi);
      const b = byMmsi.get(pair.other);
      return a && b ? [{ from: a.position, to: b.position, severity: pair.severity }] : [];
    });
    layers.push(
      new LineLayer<(typeof lines)[number]>({
        id: "cpa-lines",
        data: lines,
        getSourcePosition: (d) => d.from,
        getTargetPosition: (d) => d.to,
        getColor: (d) => (d.severity === "high" ? [248, 113, 113, 230] : [251, 191, 36, 200]),
        getWidth: 2,
        widthUnits: "pixels",
      }),
    );
  }
  if (i.atlas) {
    layers.push(
      new IconLayer<RenderVessel>({
        id: "vessels",
        data: i.vessels,
        iconAtlas: i.atlas.url,
        iconMapping: i.atlas.mapping,
        getIcon: (d) => d.icon,
        getPosition: (d) => d.position,
        getAngle: (d) => d.angle,
        getColor: (d) => d.color,
        getSize: 22,
        sizeUnits: "pixels",
        pickable: true,
        autoHighlight: true,
        highlightColor: [255, 255, 255, 120],
      }),
    );
  }
  if (i.selected) {
    layers.push(
      new ScatterplotLayer<RenderVessel>({
        id: "selection",
        data: [i.selected],
        getPosition: (d) => d.position,
        getRadius: 20,
        radiusUnits: "pixels",
        stroked: true,
        filled: false,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 2,
        lineWidthUnits: "pixels",
      }),
    );
  }
  if (i.showLabels && i.zoom >= 13) {
    layers.push(
      new TextLayer<RenderVessel>({
        id: "labels",
        data: i.vessels.filter((v) => v.name),
        getPosition: (d) => d.position,
        getText: (d) => d.name ?? "",
        getSize: 11,
        getColor: [226, 232, 240, 230],
        getPixelOffset: [0, 18],
        background: true,
        getBackgroundColor: [11, 27, 43, 170],
        backgroundPadding: [3, 1],
        fontFamily: "Inter, system-ui, sans-serif",
      }),
    );
  }
  return layers;
}
