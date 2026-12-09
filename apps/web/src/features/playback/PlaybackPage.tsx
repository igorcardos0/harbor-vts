import { useQuery } from "@tanstack/react-query";
import type * as maplibregl from "maplibre-gl";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, bboxParam, type VesselPosition } from "../../shared/lib/apiClient";
import { Header } from "../live-map/Header";
import { MapView } from "../live-map/MapView";
import { Sidebar } from "../live-map/Sidebar";
import type { Bbox } from "../live-map/useLiveSocket";
import { vesselStore } from "../live-map/vesselStore";
import { PlaybackBar, RANGE_PRESETS } from "./PlaybackBar";
import { buildTimeline, type PlaybackFrameDto } from "./timeline";
import { usePlayback, type VesselMeta } from "./usePlayback";

interface Request {
  from: number;
  to: number;
  stepS: number;
  bbox: Bbox;
}

interface PlaybackData {
  request: Request;
  frames: PlaybackFrameDto[];
  meta: Map<number, VesselMeta>;
}

const EMPTY_META: ReadonlyMap<number, VesselMeta> = new Map();

async function loadPlayback(request: Request): Promise<PlaybackData> {
  const box = bboxParam(request.bbox);
  const iso = (s: number) => new Date(s * 1000).toISOString();
  const [playback, latest] = await Promise.all([
    api<{ frames: PlaybackFrameDto[] }>(
      `/playback?bbox=${box}&from=${encodeURIComponent(iso(request.from))}` +
        `&to=${encodeURIComponent(iso(request.to))}&step_s=${request.stepS}`,
    ),
    // Names and types are not in the playback samples: take them from the latest positions.
    api<VesselPosition[]>(`/vessels?bbox=${box}&since_min=1440`),
  ]);
  const meta = new Map<number, VesselMeta>();
  for (const v of latest)
    meta.set(v.mmsi, { name: v.name ?? null, grp: v.grp ?? null, len: v.len ?? null });
  return { request, frames: playback.frames, meta };
}

/** The same map, driven by history instead of the WebSocket. */
export function PlaybackPage() {
  const [bbox, setBbox] = useState<Bbox | null>(null);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [presetIndex, setPresetIndex] = useState(1);
  const [request, setRequest] = useState<Request | null>(null);

  const query = useQuery({
    queryKey: ["playback", request],
    queryFn: () => loadPlayback(request as Request),
    enabled: request != null,
    staleTime: Infinity,
    retry: false,
  });

  const timeline = useMemo(
    () =>
      query.data
        ? buildTimeline(query.data.frames, query.data.request.from, query.data.request.to)
        : null,
    [query.data],
  );
  const controls = usePlayback(timeline, query.data?.meta ?? EMPTY_META);

  const load = useCallback(() => {
    if (!bbox) return;
    const preset = RANGE_PRESETS[presetIndex];
    if (!preset) return;
    const to = Math.floor(Date.now() / 1000);
    setRequest({ from: to - preset.minutes * 60, to, stepS: preset.stepS, bbox });
  }, [bbox, presetIndex]);

  // Start from an empty map: whatever the live view left in the store is not history.
  useEffect(() => {
    vesselStore.clear();
  }, []);

  const onBbox = useCallback((b: Bbox) => setBbox(b), []);

  return (
    <div className="flex h-full flex-col">
      <Header socket={null} />
      <div className="relative flex-1">
        <MapView
          zones={null}
          trail={null}
          cpaPairs={[]}
          onBbox={onBbox}
          onMap={setMap}
          extrapolate={false}
        />
        <Sidebar map={map} />
        <PlaybackBar
          controls={controls}
          start={timeline?.start ?? null}
          end={timeline?.end ?? null}
          presetIndex={presetIndex}
          onPreset={setPresetIndex}
          onLoad={load}
          loading={query.isFetching}
          error={query.isError ? query.error.message : null}
        />
      </div>
    </div>
  );
}
