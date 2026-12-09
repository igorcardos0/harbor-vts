import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAtom, useSetAtom } from "jotai";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type * as maplibregl from "maplibre-gl";
import { persist, sessionAtom } from "../auth/session";
import { useActiveAlerts } from "../alerts/AlertsPanel";
import { toastsAtom } from "../alerts/alertsStore";
import { Toasts } from "../alerts/Toasts";
import { api, bboxParam, type Track, type VesselPosition } from "../../shared/lib/apiClient";
import { Dock } from "./Dock";
import { Header } from "./Header";
import { MapView } from "./MapView";
import { Sidebar } from "./Sidebar";
import { useLiveSocket, type AlertFrameItem, type Bbox } from "./useLiveSocket";
import { selectedMmsiAtom } from "./atoms";
import { vesselStore } from "./vesselStore";

/** Vessels silent for longer than this are dropped from the map. */
const MAX_AGE_S = 30 * 60;

export function ConsolePage() {
  const [session, setSession] = useAtom(sessionAtom);
  const [bbox, setBbox] = useState<Bbox | null>(null);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [selected] = useAtom(selectedMmsiAtom);
  const queryClient = useQueryClient();
  const setToasts = useSetAtom(toastsAtom);
  const toastKey = useRef(0);

  // A new alert refreshes the list and the header counter at once, and a serious one announces
  // itself with a toast. Updates and closures only refresh (no repeated toasts).
  const onAlert = useCallback(
    (alert: AlertFrameItem) => {
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      void queryClient.invalidateQueries({ queryKey: ["stats"] });
      if (alert.change === "opened" && alert.severity === "high") {
        setToasts((t) => [...t, { key: ++toastKey.current, alert }]);
      }
    },
    [queryClient, setToasts],
  );

  const socket = useLiveSocket(
    session?.token ?? null,
    bbox,
    () => {
      persist(null);
      setSession(null);
    },
    onAlert,
  );

  const alerts = useActiveAlerts();
  const cpaPairs = useMemo(
    () =>
      (alerts.data ?? []).flatMap((a) =>
        // Only the serious ones are drawn: a line for every medium alert would cover the map.
        a.type === "collision_risk" &&
        a.severity === "high" &&
        a.mmsi != null &&
        a.other_mmsi != null
          ? [{ mmsi: a.mmsi, other: a.other_mmsi, severity: a.severity }]
          : [],
      ),
    [alerts.data],
  );

  // The WebSocket only carries *changes*: when the view moves, load what is already there.
  useEffect(() => {
    if (!bbox) return;
    let cancelled = false;
    api<VesselPosition[]>(`/vessels?bbox=${bboxParam(bbox)}&since_min=30`)
      .then((rows) => {
        if (!cancelled) vesselStore.upsertPositions(rows);
      })
      .catch(() => {
        /* the header shows connectivity; the next move retries */
      });
    return () => {
      cancelled = true;
    };
  }, [bbox]);

  useEffect(() => {
    const id = setInterval(() => vesselStore.prune(Date.now() / 1000, MAX_AGE_S), 30_000);
    return () => clearInterval(id);
  }, []);

  const zones = useQuery({
    queryKey: ["zones"],
    queryFn: () => api<GeoJSON.FeatureCollection>("/zones"),
    staleTime: 60_000,
  });

  const track = useQuery({
    queryKey: ["track", selected],
    queryFn: () => api<Track>(`/vessels/${selected}/track`),
    enabled: selected != null,
    refetchInterval: 15_000,
  });
  const trail = useMemo<[number, number][] | null>(
    () => (selected && track.data ? track.data.points.map((p) => [p.lon, p.lat]) : null),
    [selected, track.data],
  );

  const onBbox = useCallback((b: Bbox) => setBbox(b), []);

  return (
    <div className="flex h-full flex-col">
      <Header socket={socket} />
      <div className="relative flex-1">
        <MapView
          zones={zones.data ?? null}
          trail={trail}
          cpaPairs={cpaPairs}
          onBbox={onBbox}
          onMap={setMap}
        />
        <Sidebar map={map} />
        <Dock />
        <Toasts />
      </div>
    </div>
  );
}
