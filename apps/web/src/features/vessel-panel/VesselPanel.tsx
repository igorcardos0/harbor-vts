import { useQuery } from "@tanstack/react-query";
import { api, type VesselDetail } from "../../shared/lib/apiClient";
import {
  formatAge,
  formatCourse,
  formatKnots,
  formatLength,
  formatPosition,
  formatUtc,
} from "../../shared/lib/format";
import { useVessel } from "../live-map/useVesselSnapshot";
import { GROUP_LABELS, colorOf, groupOf } from "../live-map/vesselStyle";

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-b border-line/60 py-1.5 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="num text-right">{value}</dd>
    </div>
  );
}

interface Props {
  mmsi: number;
  onClose: () => void;
}

export function VesselPanel({ mmsi, onClose }: Props) {
  const detail = useQuery({
    queryKey: ["vessel", mmsi],
    queryFn: () => api<VesselDetail>(`/vessels/${mmsi}`),
  });
  const { vessel: live, nowMs } = useVessel(mmsi);
  const d = detail.data;
  const name = live?.name ?? d?.name ?? null;
  const group = groupOf(live?.grp ?? d?.ship_type_group ?? null);
  const [r, g, b] = colorOf(group);
  const ageS = live ? nowMs / 1000 - live.t : null;

  return (
    <aside
      aria-label="Selected vessel"
      className="pointer-events-auto absolute top-3 right-3 bottom-3 z-10 flex w-80 flex-col overflow-y-auto rounded-xl border border-line bg-panel/95 p-4 shadow-xl backdrop-blur"
    >
      <header className="mb-3 flex items-start justify-between gap-2">
        <div>
          <h2 className="text-lg leading-tight font-semibold">{name ?? `MMSI ${mmsi}`}</h2>
          <p className="mt-1 flex items-center gap-2 text-xs text-muted">
            <span
              aria-hidden="true"
              className="inline-block size-2.5 rounded-full"
              style={{ background: `rgb(${r} ${g} ${b})` }}
            />
            {GROUP_LABELS[group]}
          </p>
        </div>
        <button
          onClick={onClose}
          aria-label="Close vessel panel"
          className="rounded p-1 text-muted hover:bg-panel-2 hover:text-ink"
        >
          ✕
        </button>
      </header>

      <section aria-label="Live position">
        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">Live</h3>
        {live ? (
          <dl>
            <Row label="Position" value={formatPosition(live.lat, live.lon)} />
            <Row label="Speed" value={formatKnots(live.sog)} />
            <Row label="Course" value={formatCourse(live.cog)} />
            <Row label="Heading" value={formatCourse(live.hdg)} />
            <Row
              label="Last report"
              value={`${formatUtc(new Date(live.t * 1000))} · ${formatAge(ageS ?? 0)}`}
            />
          </dl>
        ) : (
          <p className="text-sm text-muted">Not in the current view.</p>
        )}
      </section>

      <section aria-label="Vessel details" className="mt-4">
        <h3 className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">Details</h3>
        {detail.isPending && <p className="text-sm text-muted">Loading…</p>}
        {detail.isError && (
          <p role="alert" className="text-sm text-danger">
            Could not load details: {detail.error.message}
          </p>
        )}
        {d && (
          <dl>
            <Row label="MMSI" value={d.mmsi} />
            <Row label="IMO" value={d.imo ?? "—"} />
            <Row label="Call sign" value={d.callsign ?? "—"} />
            <Row label="Length" value={formatLength(d.length_m)} />
            <Row label="Beam" value={formatLength(d.beam_m)} />
            <Row
              label="Draught"
              value={d.draught_m == null ? "—" : `${d.draught_m.toFixed(1)} m`}
            />
            <Row label="Destination" value={d.destination ?? "—"} />
          </dl>
        )}
      </section>
    </aside>
  );
}
