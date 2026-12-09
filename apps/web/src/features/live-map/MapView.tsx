import { MapboxOverlay } from "@deck.gl/mapbox";
import { useAtom, useAtomValue, useSetAtom } from "jotai";
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-csp-worker.js?url";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import {
  focusAtom,
  hiddenGroupsAtom,
  mapLayersAtom,
  selectedMmsiAtom,
  showStoppedAtom,
} from "./atoms";
import { buildIconAtlas } from "./iconAtlas";
import {
  buildLayers,
  buildRenderVessels,
  type CpaPair,
  type RenderVessel,
} from "./layers/vesselLayers";
import { vesselStore } from "./vesselStore";
import type { Bbox } from "./useLiveSocket";

// Vite does not bundle MapLibre's web worker by itself: tell the library where it is.
maplibregl.setWorkerUrl(workerUrl);

const STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const SANTOS: [number, number] = [-46.3, -23.99];
/** The frame loop redraws at most this often: dead reckoning is smooth at 15 fps and cheap. */
const FRAME_MS = 66;

interface Props {
  cpaPairs: readonly CpaPair[];
  zones: GeoJSON.FeatureCollection | null;
  trail: [number, number][] | null;
  onBbox: (bbox: Bbox) => void;
  onMap?: (map: maplibregl.Map | null) => void;
  /** false in playback, where positions are already interpolated. */
  extrapolate?: boolean;
}

export function MapView({ zones, trail, cpaPairs, onBbox, onMap, extrapolate = true }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const setSelected = useSetAtom(selectedMmsiAtom);
  const selected = useAtomValue(selectedMmsiAtom);
  const hiddenGroups = useAtomValue(hiddenGroupsAtom);
  const showStopped = useAtomValue(showStoppedAtom);
  const layerToggles = useAtomValue(mapLayersAtom);
  const [focus, setFocus] = useAtom(focusAtom);

  // The frame loop reads the latest props through this ref instead of being re-created.
  const live = useRef({
    selected,
    hiddenGroups,
    showStopped,
    layerToggles,
    zones,
    trail,
    cpaPairs,
    extrapolate,
  });
  const onMapRef = useRef(onMap);
  const onBboxRef = useRef(onBbox);
  // "Latest value" refs are updated after each render, never during it.
  useEffect(() => {
    live.current = {
      selected,
      hiddenGroups,
      showStopped,
      layerToggles,
      zones,
      trail,
      cpaPairs,
      extrapolate,
    };
    onBboxRef.current = onBbox;
    onMapRef.current = onMap;
  });

  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: STYLE,
      center: SANTOS,
      zoom: 11.5,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    onMapRef.current?.(map);
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "bottom-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "nautical" }), "bottom-left");

    const overlay = new MapboxOverlay({
      interleaved: true,
      layers: [],
      onClick: (info) => {
        const v = info.object as RenderVessel | undefined;
        setSelected(v?.mmsi ?? null);
      },
      onHover: (info) => {
        map.getCanvas().style.cursor = info.object ? "pointer" : "";
      },
    });
    map.addControl(overlay as unknown as maplibregl.IControl);

    map.on("load", () => {
      map.addSource("openseamap", {
        type: "raster",
        tiles: ["https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png"],
        tileSize: 256,
        maxzoom: 18,
        attribution: "© OpenSeaMap contributors",
      });
      map.addLayer({ id: "openseamap", type: "raster", source: "openseamap" });
    });

    let debounce: ReturnType<typeof setTimeout> | undefined;
    const emitBbox = () => {
      clearTimeout(debounce);
      debounce = setTimeout(() => {
        const b = map.getBounds();
        const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
        onBboxRef.current([
          clamp(b.getWest(), -180, 180),
          clamp(b.getSouth(), -90, 90),
          clamp(b.getEast(), -180, 180),
          clamp(b.getNorth(), -90, 90),
        ]);
      }, 300);
    };
    map.on("moveend", emitBbox);
    map.on("load", emitBbox);

    const atlas = buildIconAtlas();
    let raf = 0;
    let last = 0;
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (now - last < FRAME_MS) return;
      last = now;
      const s = live.current;
      const vessels = buildRenderVessels(vesselStore, now, {
        hiddenGroups: s.hiddenGroups,
        showStopped: s.showStopped,
        extrapolate: s.extrapolate,
      });
      const selectedVessel =
        s.selected == null ? null : (vessels.find((v) => v.mmsi === s.selected) ?? null);
      overlay.setProps({
        layers: buildLayers({
          vessels,
          atlas,
          selected: selectedVessel,
          zones: s.layerToggles.zones ? s.zones : null,
          trail: s.layerToggles.trails ? s.trail : null,
          showLabels: s.layerToggles.labels,
          cpaPairs: s.layerToggles.cpa ? s.cpaPairs : [],
          zoom: map.getZoom(),
        }),
      });
      vesselStore.dirty = false;
    };
    raf = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(debounce);
      onMapRef.current?.(null);
      map.remove();
      mapRef.current = null;
    };
  }, [setSelected]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const apply = () => {
      if (map.getLayer("openseamap")) {
        map.setLayoutProperty("openseamap", "visibility", layerToggles.seamap ? "visible" : "none");
      }
    };
    if (map.isStyleLoaded()) apply();
    else map.once("load", apply);
  }, [layerToggles.seamap]);

  useEffect(() => {
    if (!focus) return;
    mapRef.current?.flyTo({
      center: [focus.lon, focus.lat],
      zoom: focus.zoom ?? 13,
      duration: 900,
    });
    // One-shot request: without this, coming back to the map (another route) flies there again.
    setFocus(null);
  }, [focus, setFocus]);

  // MapLibre's own CSS sets the map element to `position: relative`, so the absolute
  // positioning lives on a wrapper and the map just fills it.
  return (
    <div className="absolute inset-0">
      <div ref={container} className="size-full" data-testid="map" />
    </div>
  );
}
