import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAtomValue, useSetAtom } from "jotai";
import { useMemo } from "react";
import { api, type Alert, type AlertPage } from "../../shared/lib/apiClient";
import { formatAge } from "../../shared/lib/format";
import { canAcknowledge, sessionAtom } from "../auth/session";
import { focusAtom, selectedMmsiAtom } from "../live-map/atoms";
import { vesselStore } from "../live-map/vesselStore";
import { SEVERITY_RANK, TYPE_LABEL, describe, severityStyle } from "./alertInfo";

/** Open and acknowledged alerts, most severe first, then most recent. */
export function useActiveAlerts() {
  return useQuery({
    queryKey: ["alerts", "active"],
    queryFn: async (): Promise<Alert[]> => {
      const [open, acknowledged] = await Promise.all([
        api<AlertPage>("/alerts?state=open&limit=200"),
        api<AlertPage>("/alerts?state=acknowledged&limit=200"),
      ]);
      return [...open.items, ...acknowledged.items];
    },
    refetchInterval: 10_000, // a safety net: the WebSocket normally refreshes it at once
    staleTime: 2_000,
  });
}

export const sortAlerts = (alerts: readonly Alert[]): Alert[] =>
  [...alerts].sort(
    (a, b) =>
      (a.state === "acknowledged" ? 1 : 0) - (b.state === "acknowledged" ? 1 : 0) ||
      (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9) ||
      b.opened_at.localeCompare(a.opened_at),
  );

const vesselName = (mmsi: number | null): string => {
  if (mmsi == null) return "";
  return vesselStore.get(mmsi)?.name ?? `MMSI ${mmsi}`;
};

export function AlertCard({ alert, nowMs }: { alert: Alert; nowMs: number }) {
  const session = useAtomValue(sessionAtom);
  const queryClient = useQueryClient();
  const setSelected = useSetAtom(selectedMmsiAtom);
  const setFocus = useSetAtom(focusAtom);
  const sev = severityStyle(alert.severity);
  const acknowledged = alert.state === "acknowledged";

  const ack = useMutation({
    mutationFn: () => api<Alert>(`/alerts/${alert.id}/ack`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["alerts"] }),
  });

  function locate() {
    if (alert.mmsi == null) return;
    const v = vesselStore.get(alert.mmsi);
    setSelected(alert.mmsi);
    if (v) setFocus({ lat: v.lat, lon: v.lon, zoom: 13, key: nowMs });
  }

  const ageS = (nowMs - new Date(alert.opened_at).getTime()) / 1000;
  const who = [vesselName(alert.mmsi), vesselName(alert.other_mmsi)].filter(Boolean).join(" × ");

  return (
    <li
      className={`rounded-lg border p-3 ${acknowledged ? "border-line bg-panel-2/40 opacity-75" : "border-line bg-panel-2"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span
          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-semibold tracking-wide ${sev.cls}`}
        >
          <span aria-hidden="true">{sev.symbol}</span>
          {sev.label}
        </span>
        <span className="num text-xs text-muted">{formatAge(ageS)}</span>
      </div>
      <h3 className="mt-1.5 text-sm font-semibold">{TYPE_LABEL[alert.type] ?? alert.type}</h3>
      <p className="text-sm">{who}</p>
      <p className="num text-xs text-muted">{describe(alert.type, alert.data)}</p>
      {acknowledged && <p className="mt-1 text-xs text-emerald-300">✓ Acknowledged</p>}
      <div className="mt-2 flex gap-2">
        <button
          onClick={locate}
          className="rounded border border-line px-2 py-1 text-xs hover:bg-panel"
        >
          Locate
        </button>
        {/* Hidden for viewers. The API rejects the call anyway (403): this is only convenience. */}
        {session && canAcknowledge(session.user) && !acknowledged && (
          <button
            onClick={() => ack.mutate()}
            disabled={ack.isPending}
            className="rounded bg-accent px-2 py-1 text-xs font-medium text-bg hover:brightness-110 disabled:opacity-60"
          >
            {ack.isPending ? "Acknowledging…" : "Acknowledge"}
          </button>
        )}
      </div>
      {ack.isError && (
        <p role="alert" className="mt-1 text-xs text-danger">
          {ack.error.message}
        </p>
      )}
    </li>
  );
}

export function AlertsPanel({ nowMs }: { nowMs: number }) {
  const alerts = useActiveAlerts();
  const sorted = useMemo(() => sortAlerts(alerts.data ?? []), [alerts.data]);

  return (
    <section aria-label="Alerts" className="flex min-h-0 flex-1 flex-col">
      {alerts.isPending && <p className="p-4 text-sm text-muted">Loading alerts…</p>}
      {alerts.isError && (
        <p role="alert" className="p-4 text-sm text-danger">
          Could not load alerts: {alerts.error.message}
        </p>
      )}
      {alerts.data && sorted.length === 0 && (
        <p className="p-4 text-sm text-muted">No open alerts. Everything is quiet.</p>
      )}
      <ul className="space-y-2 overflow-y-auto p-3">
        {sorted.map((a) => (
          <AlertCard key={a.id} alert={a} nowMs={nowMs} />
        ))}
      </ul>
    </section>
  );
}
