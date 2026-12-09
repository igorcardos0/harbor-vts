import { useState, type FormEvent } from "react";

export const ZONE_KINDS = [
  { value: "restricted", label: "Restricted (alerts on entry)" },
  { value: "channel", label: "Channel" },
  { value: "anchorage", label: "Anchorage" },
  { value: "berth", label: "Berth" },
  { value: "port_limits", label: "Port limits" },
] as const;

export interface ZoneDraft {
  name: string;
  kind: (typeof ZONE_KINDS)[number]["value"];
  speed_limit_kn: number | null;
}

interface Props {
  onSubmit: (draft: ZoneDraft) => void;
  onCancel: () => void;
  busy?: boolean;
  error?: string | null;
}

/** The properties of a zone that was just drawn on the map. */
export function ZoneForm({ onSubmit, onCancel, busy = false, error = null }: Props) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ZoneDraft["kind"]>("restricted");
  const [limit, setLimit] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    const parsed = limit.trim() === "" ? null : Number(limit);
    onSubmit({ name: name.trim(), kind, speed_limit_kn: parsed });
  }

  return (
    <form onSubmit={submit} className="space-y-2" aria-label="New zone">
      <label className="block text-xs">
        <span className="text-muted">Name</span>
        <input
          required
          maxLength={120}
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="mt-1 w-full rounded border border-line bg-bg px-2 py-1 text-sm outline-none focus:border-accent"
        />
      </label>
      <label className="block text-xs">
        <span className="text-muted">Type</span>
        <select
          value={kind}
          onChange={(e) => setKind(e.target.value as ZoneDraft["kind"])}
          className="mt-1 w-full rounded border border-line bg-bg px-2 py-1 text-sm"
        >
          {ZONE_KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </label>
      <label className="block text-xs">
        <span className="text-muted">Speed limit (kn, optional)</span>
        <input
          type="number"
          min={0.5}
          max={60}
          step={0.5}
          value={limit}
          onChange={(e) => setLimit(e.target.value)}
          className="mt-1 w-full rounded border border-line bg-bg px-2 py-1 text-sm outline-none focus:border-accent"
        />
      </label>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy || name.trim() === ""}
          className="rounded bg-accent px-2 py-1 text-xs font-medium text-bg hover:brightness-110 disabled:opacity-60"
        >
          {busy ? "Saving…" : "Save zone"}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded border border-line px-2 py-1 text-xs hover:bg-panel-2"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
