import { useQuery } from "@tanstack/react-query";
import { useAtom, useAtomValue, useSetAtom } from "jotai";
import type * as maplibregl from "maplibre-gl";
import { sessionAtom } from "../auth/session";
import { ZoneEditor } from "../zones/ZoneEditor";
import { useEffect, useRef, useState } from "react";
import { api, type SearchHit, type VesselDetail } from "../../shared/lib/apiClient";
import {
  focusAtom,
  hiddenGroupsAtom,
  mapLayersAtom,
  selectedMmsiAtom,
  showStoppedAtom,
} from "./atoms";
import { GROUP_LABELS, colorOf } from "./vesselStyle";

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

export function Sidebar({ map }: { map: maplibregl.Map | null }) {
  const session = useAtomValue(sessionAtom);
  const [query, setQuery] = useState("");
  const debounced = useDebounced(query.trim(), 250);
  const input = useRef<HTMLInputElement>(null);
  const focusCount = useRef(0);
  const setSelected = useSetAtom(selectedMmsiAtom);
  const setFocus = useSetAtom(focusAtom);
  const [hidden, setHidden] = useAtom(hiddenGroupsAtom);
  const [showStopped, setShowStopped] = useAtom(showStoppedAtom);
  const [layers, setLayers] = useAtom(mapLayersAtom);

  // "/" jumps to the search box, like in most operator tools.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement).matches("input, textarea");
      if (e.key === "/" && !typing) {
        e.preventDefault();
        input.current?.focus();
      }
      if (e.key === "Escape") {
        setSelected(null);
        input.current?.blur();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setSelected]);

  const results = useQuery({
    queryKey: ["search", debounced],
    queryFn: () => api<SearchHit[]>(`/vessels/search?q=${encodeURIComponent(debounced)}`),
    enabled: debounced.length >= 2,
  });

  async function pick(hit: SearchHit) {
    setSelected(hit.mmsi);
    setQuery("");
    try {
      const d = await api<VesselDetail>(`/vessels/${hit.mmsi}`);
      if (d.position)
        setFocus({ lat: d.position.lat, lon: d.position.lon, zoom: 13, key: ++focusCount.current });
    } catch {
      /* the panel shows the error */
    }
  }

  const toggleGroup = (g: string) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(g)) next.delete(g);
      else next.add(g);
      return next;
    });

  return (
    <nav
      aria-label="Search and filters"
      className="pointer-events-auto absolute top-3 left-3 z-10 w-64 space-y-4 rounded-xl border border-line bg-panel/95 p-3 shadow-xl backdrop-blur"
    >
      <div className="relative">
        <input
          ref={input}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search name, MMSI, IMO   ( / )"
          aria-label="Search vessels"
          className="w-full rounded-md border border-line bg-bg px-3 py-2 text-sm outline-none focus:border-accent"
        />
        {debounced.length >= 2 && (
          <ul
            aria-label="Search results"
            className="absolute right-0 left-0 z-20 mt-1 max-h-64 overflow-y-auto rounded-md border border-line bg-panel shadow-xl"
          >
            {results.isPending && <li className="px-3 py-2 text-sm text-muted">Searching…</li>}
            {results.data?.length === 0 && (
              <li className="px-3 py-2 text-sm text-muted">No vessels found.</li>
            )}
            {results.data?.map((hit) => (
              <li key={hit.mmsi}>
                <button
                  onClick={() => void pick(hit)}
                  className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-panel-2"
                >
                  <span className="truncate">{hit.name ?? "(unnamed)"}</span>
                  <span className="num text-xs text-muted">{hit.mmsi}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <fieldset>
        <legend className="mb-1.5 text-xs font-semibold tracking-wide text-muted uppercase">
          Vessel type
        </legend>
        <div className="space-y-1">
          {Object.entries(GROUP_LABELS).map(([g, label]) => {
            const [r, gg, b] = colorOf(g);
            return (
              <label key={g} className="flex cursor-pointer items-center gap-2 text-sm">
                <input type="checkbox" checked={!hidden.has(g)} onChange={() => toggleGroup(g)} />
                <span
                  aria-hidden="true"
                  className="inline-block size-2.5 rounded-full"
                  style={{ background: `rgb(${r} ${gg} ${b})` }}
                />
                {label}
              </label>
            );
          })}
          <label className="flex cursor-pointer items-center gap-2 pt-1 text-sm text-muted">
            <input
              type="checkbox"
              checked={showStopped}
              onChange={(e) => setShowStopped(e.target.checked)}
            />
            Show stopped / moored
          </label>
        </div>
      </fieldset>

      <fieldset>
        <legend className="mb-1.5 text-xs font-semibold tracking-wide text-muted uppercase">
          Layers
        </legend>
        <div className="space-y-1">
          {(
            [
              ["zones", "Zones"],
              ["labels", "Vessel names"],
              ["trails", "Track of selected"],
              ["cpa", "Collision lines (CPA)"],
              ["seamap", "Nautical marks (OpenSeaMap)"],
            ] as const
          ).map(([key, label]) => (
            <label key={key} className="flex cursor-pointer items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={layers[key]}
                onChange={(e) => setLayers((prev) => ({ ...prev, [key]: e.target.checked }))}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      {/* Only admins see the editor. The API still answers 403 to anyone else. */}
      {session?.user.role === "admin" && <ZoneEditor map={map} />}
    </nav>
  );
}
