import { useAtom, useSetAtom } from "jotai";
import { useEffect } from "react";
import { dockOpenAtom, dockTabAtom } from "../live-map/atoms";
import { vesselStore } from "../live-map/vesselStore";
import { TYPE_LABEL, describe, severityStyle } from "./alertInfo";
import { toastsAtom } from "./alertsStore";

const SHOW_MS = 9000;

/** Announces a new high-severity alert. `aria-live="assertive"` makes screen readers read it. */
export function Toasts() {
  const [toasts, setToasts] = useAtom(toastsAtom);
  const setTab = useSetAtom(dockTabAtom);
  const setOpen = useSetAtom(dockOpenAtom);

  useEffect(() => {
    if (toasts.length === 0) return;
    const id = setTimeout(() => setToasts((t) => t.slice(1)), SHOW_MS);
    return () => clearTimeout(id);
  }, [toasts, setToasts]);

  return (
    <div
      aria-live="assertive"
      className="pointer-events-none absolute bottom-6 left-1/2 z-30 flex -translate-x-1/2 flex-col gap-2"
    >
      {toasts.slice(0, 3).map(({ key, alert }) => {
        const sev = severityStyle(alert.severity);
        const names = [alert.mmsi, alert.other_mmsi]
          .filter((m): m is number => m != null)
          .map((m) => vesselStore.get(m)?.name ?? `MMSI ${m}`)
          .join(" × ");
        return (
          <button
            key={key}
            role="alert"
            onClick={() => {
              setTab("alerts");
              setOpen(true);
              setToasts((t) => t.filter((x) => x.key !== key));
            }}
            className={`pointer-events-auto w-96 max-w-[90vw] rounded-lg border bg-panel/95 p-3 text-left shadow-2xl backdrop-blur ${sev.cls}`}
          >
            <div className="flex items-center gap-2 text-xs font-semibold">
              <span aria-hidden="true">{sev.symbol}</span>
              {sev.label} · {TYPE_LABEL[alert.type] ?? alert.type}
            </div>
            <div className="mt-1 text-sm text-ink">{names}</div>
            <div className="num text-xs text-muted">{describe(alert.type, alert.data)}</div>
          </button>
        );
      })}
    </div>
  );
}
