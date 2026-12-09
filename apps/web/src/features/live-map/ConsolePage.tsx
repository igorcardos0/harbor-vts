import { useQuery } from "@tanstack/react-query";
import { useAtom, useAtomValue } from "jotai";
import { useCallback, useEffect, useMemo, useState } from "react";
import { persist, sessionAtom } from "../auth/session";
import { VesselPanel } from "../vessel-panel/VesselPanel";
import { api, bboxParam, type Track, type VesselPosition } from "../../shared/lib/apiClient";
import { selectedMmsiAtom } from "./atoms";
import { Header } from "./Header";
import { MapView } from "./MapView";
import { Sidebar } from "./Sidebar";
import { useLiveSocket, type Bbox } from "./useLiveSocket";
import { vesselStore } from "./vesselStore";

/** Vessels silent for longer than this are dropped from the map. */
const MAX_AGE_S = 30 * 60;

export function ConsolePage() {
  const [session, setSession] = useAtom(sessionAtom);
  const [bbox, setBbox] = useState<Bbox | null>(null);
  const [selected, setSelected] = useAtom(selectedMmsiAtom);
  const selectedMmsi = useAtomValue(selectedMmsiAtom);

  const socket = useLiveSocket(session?.token ?? null, bbox, () => {
    persist(null);
    setSession(null);
  });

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
        <MapView zones={zones.data ?? null} trail={trail} onBbox={onBbox} />
        <Sidebar />
        {selectedMmsi != null && (
          <VesselPanel mmsi={selectedMmsi} onClose={() => setSelected(null)} />
        )}
      </div>
    </div>
  );
}
