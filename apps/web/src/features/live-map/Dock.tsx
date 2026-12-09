import { useAtom } from "jotai";
import { AlertsPanel, useActiveAlerts } from "../alerts/AlertsPanel";
import { VesselPanel } from "../vessel-panel/VesselPanel";
import { dockOpenAtom, dockTabAtom, selectedMmsiAtom } from "./atoms";
import { useClock } from "./useVesselSnapshot";

/** The right-hand dock: the selected vessel, or the list of alerts. */
export function Dock() {
  const [open, setOpen] = useAtom(dockOpenAtom);
  const [tab, setTab] = useAtom(dockTabAtom);
  const [selected, setSelected] = useAtom(selectedMmsiAtom);
  const alerts = useActiveAlerts();
  const nowMs = useClock(1000);
  const count = alerts.data?.filter((a) => a.state === "open").length ?? 0;

  const showVessel = selected != null && tab === "vessel";

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="pointer-events-auto absolute top-3 right-3 z-10 rounded-lg border border-line bg-panel/95 px-3 py-2 text-sm shadow-xl"
      >
        Alerts ({count})
      </button>
    );
  }

  return (
    <aside
      aria-label="Details"
      className="pointer-events-auto absolute top-3 right-3 bottom-3 z-10 flex w-80 flex-col overflow-hidden rounded-xl border border-line bg-panel/95 shadow-xl backdrop-blur"
    >
      <div role="tablist" className="flex shrink-0 border-b border-line text-sm">
        <button
          role="tab"
          aria-selected={tab === "alerts"}
          onClick={() => setTab("alerts")}
          className={`flex-1 px-3 py-2 ${tab === "alerts" ? "border-b-2 border-accent text-ink" : "text-muted"}`}
        >
          Alerts{" "}
          <span
            className={`num ml-1 rounded px-1.5 text-xs ${count ? "bg-danger/20 text-danger" : "bg-panel-2 text-muted"}`}
          >
            {count}
          </span>
        </button>
        <button
          role="tab"
          aria-selected={tab === "vessel"}
          disabled={selected == null}
          onClick={() => setTab("vessel")}
          className={`flex-1 px-3 py-2 disabled:opacity-40 ${tab === "vessel" ? "border-b-2 border-accent text-ink" : "text-muted"}`}
        >
          Vessel
        </button>
        <button
          onClick={() => setOpen(false)}
          aria-label="Hide panel"
          className="px-3 text-muted hover:text-ink"
        >
          ›
        </button>
      </div>
      {showVessel ? (
        <VesselPanel mmsi={selected} onClose={() => setSelected(null)} />
      ) : (
        <AlertsPanel nowMs={nowMs} />
      )}
    </aside>
  );
}
