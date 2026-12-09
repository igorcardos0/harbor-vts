import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type * as maplibregl from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";
import { TerraDraw, TerraDrawPolygonMode } from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";
import { api } from "../../shared/lib/apiClient";
import { ZoneForm, type ZoneDraft } from "./ZoneForm";

interface ZoneFeature {
  id?: string | number;
  properties: { name: string; kind: string; speed_limit_kn: number | null };
}

type Polygon = { type: "Polygon"; coordinates: number[][][] };

/** Admin tool: draw a polygon on the map, describe it, save it. The alert engine picks it up. */
export function ZoneEditor({ map }: { map: maplibregl.Map | null }) {
  const queryClient = useQueryClient();
  const drawRef = useRef<TerraDraw | null>(null);
  const [drawing, setDrawing] = useState(false);
  const [pending, setPending] = useState<Polygon | null>(null);

  const zones = useQuery({
    queryKey: ["zones"],
    queryFn: () => api<{ features: ZoneFeature[] }>("/zones"),
    staleTime: 60_000,
  });

  const stopDrawing = useCallback(() => {
    drawRef.current?.stop();
    drawRef.current = null;
    setDrawing(false);
  }, []);

  // Never leave the drawing layer behind when the editor goes away.
  useEffect(() => stopDrawing, [stopDrawing]);

  function startDrawing() {
    if (!map) return;
    const draw = new TerraDraw({
      adapter: new TerraDrawMapLibreGLAdapter({ map }),
      modes: [new TerraDrawPolygonMode()],
    });
    draw.start();
    draw.setMode("polygon");
    draw.on("finish", (id) => {
      const feature = draw.getSnapshot().find((f) => f.id === id);
      if (feature?.geometry.type === "Polygon") setPending(feature.geometry as Polygon);
      stopDrawing();
    });
    drawRef.current = draw;
    setDrawing(true);
  }

  const save = useMutation({
    mutationFn: (draft: ZoneDraft) =>
      api("/zones", {
        method: "POST",
        body: JSON.stringify({ type: "Feature", properties: draft, geometry: pending }),
      }),
    onSuccess: () => {
      setPending(null);
      return queryClient.invalidateQueries({ queryKey: ["zones"] });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string | number) => api(`/zones/${id}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["zones"] }),
  });

  return (
    <fieldset>
      <legend className="mb-1.5 text-xs font-semibold tracking-wide text-muted uppercase">
        Zones (admin)
      </legend>
      {pending ? (
        <ZoneForm
          onSubmit={(draft) => save.mutate(draft)}
          onCancel={() => {
            setPending(null);
            save.reset();
          }}
          busy={save.isPending}
          error={save.error?.message ?? null}
        />
      ) : drawing ? (
        <div className="space-y-2 text-xs text-muted">
          <p>Click to add corners. Double-click (or click the first corner) to finish.</p>
          <button
            onClick={stopDrawing}
            className="rounded border border-line px-2 py-1 hover:bg-panel-2"
          >
            Cancel drawing
          </button>
        </div>
      ) : (
        <button
          onClick={startDrawing}
          disabled={!map}
          className="rounded border border-accent/60 px-2 py-1 text-xs text-accent hover:bg-accent/10 disabled:opacity-50"
        >
          + Draw a zone
        </button>
      )}

      <ul className="mt-3 max-h-36 space-y-1 overflow-y-auto text-xs">
        {zones.data?.features.map((z) => (
          <li
            key={String(z.id ?? z.properties.name)}
            className="flex items-center justify-between gap-2"
          >
            <span className="truncate" title={`${z.properties.name} (${z.properties.kind})`}>
              {z.properties.name}
            </span>
            {z.id != null && (
              <button
                onClick={() => {
                  if (confirm(`Delete the zone "${z.properties.name}"?`))
                    remove.mutate(z.id as string);
                }}
                aria-label={`Delete zone ${z.properties.name}`}
                className="text-muted hover:text-danger"
              >
                ✕
              </button>
            )}
          </li>
        ))}
      </ul>
      {remove.isError && (
        <p role="alert" className="mt-1 text-xs text-danger">
          {remove.error.message}
        </p>
      )}
    </fieldset>
  );
}
