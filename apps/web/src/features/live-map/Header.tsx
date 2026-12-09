import { useQuery } from "@tanstack/react-query";
import { useAtom } from "jotai";
import { NavLink } from "react-router-dom";
import { useEffect, useState } from "react";
import { persist, sessionAtom } from "../auth/session";
import { api, type Stats } from "../../shared/lib/apiClient";
import { formatUtc } from "../../shared/lib/format";
import type { SocketState } from "./useLiveSocket";

const STATE_LABEL: Record<SocketState, { text: string; cls: string }> = {
  open: { text: "Live", cls: "bg-emerald-400" },
  connecting: { text: "Connecting…", cls: "bg-amber-400" },
  closed: { text: "Offline", cls: "bg-danger" },
};

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="leading-tight">
      <div className="text-[10px] tracking-wide text-muted uppercase">{label}</div>
      <div className="num text-sm font-semibold">{value}</div>
    </div>
  );
}

/** `socket` is null in playback mode: there is no live connection to show. */
export function Header({ socket }: { socket: SocketState | null }) {
  const [session, setSession] = useAtom(sessionAtom);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  const stats = useQuery({
    queryKey: ["stats"],
    queryFn: () => api<Stats>("/stats"),
    refetchInterval: 5000,
  });
  const s = socket ? STATE_LABEL[socket] : { text: "Playback", cls: "bg-sky-400" };
  const tab = ({ isActive }: { isActive: boolean }) =>
    `rounded px-2 py-1 text-sm ${isActive ? "bg-panel-2 text-ink" : "text-muted hover:text-ink"}`;

  return (
    <header className="z-20 flex h-12 shrink-0 items-center gap-6 border-b border-line bg-panel px-4">
      <div className="flex items-center gap-2 font-semibold tracking-wider text-accent uppercase">
        <svg width="18" height="18" viewBox="0 0 32 32" aria-hidden="true">
          <path d="M16 3l9 25-9-5-9 5z" fill="currentColor" />
        </svg>
        Harbor VTS
      </div>
      <nav aria-label="Mode" className="flex gap-1">
        <NavLink to="/" end className={tab}>
          Live
        </NavLink>
        <NavLink to="/playback" className={tab}>
          Playback
        </NavLink>
      </nav>
      <Stat label="Active vessels" value={stats.data ? String(stats.data.active_vessels) : "—"} />
      <Stat label="Msgs / s" value={stats.data ? stats.data.msgs_per_s.toFixed(1) : "—"} />
      <Stat label="Open alerts" value={stats.data ? String(stats.data.open_alerts) : "—"} />
      <div className="ml-auto flex items-center gap-5">
        <span className="flex items-center gap-2 text-xs text-muted" role="status">
          <span aria-hidden="true" className={`inline-block size-2 rounded-full ${s.cls}`} />
          {s.text}
        </span>
        <span className="num text-sm text-muted" aria-label="UTC time">
          {formatUtc(now)}
        </span>
        {session && (
          <div className="flex items-center gap-3 text-sm">
            <span className="text-muted">
              {session.user.email} · <span className="text-ink">{session.user.role}</span>
            </span>
            <button
              onClick={() => {
                persist(null);
                setSession(null);
              }}
              className="rounded border border-line px-2 py-1 text-xs hover:bg-panel-2"
            >
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
