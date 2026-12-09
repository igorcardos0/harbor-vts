import { useEffect, useId } from "react";
import { formatUtc } from "../../shared/lib/format";
import { SPEEDS } from "./engine";
import type { PlaybackControls } from "./usePlayback";

export interface RangePreset {
  label: string;
  minutes: number;
  /** Seconds between samples: longer ranges use a larger step to stay under the API's row cap. */
  stepS: number;
}

export const RANGE_PRESETS: readonly RangePreset[] = [
  { label: "Last 15 min", minutes: 15, stepS: 10 },
  { label: "Last 30 min", minutes: 30, stepS: 10 },
  { label: "Last 1 h", minutes: 60, stepS: 20 },
  { label: "Last 2 h", minutes: 120, stepS: 30 },
];

interface Props {
  controls: PlaybackControls | null;
  start: number | null;
  end: number | null;
  presetIndex: number;
  onPreset: (index: number) => void;
  onLoad: () => void;
  loading: boolean;
  error: string | null;
}

const clock = (epochS: number) => formatUtc(new Date(epochS * 1000));

export function PlaybackBar({
  controls,
  start,
  end,
  presetIndex,
  onPreset,
  onLoad,
  loading,
  error,
}: Props) {
  const sliderId = useId();

  // Space plays and pauses, unless the user is typing or pressing a button/select.
  useEffect(() => {
    if (!controls) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (e.code !== "Space" || target?.closest("input, select, textarea, button")) return;
      e.preventDefault();
      controls.toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [controls]);

  return (
    <section
      aria-label="Playback"
      className="pointer-events-auto absolute bottom-10 left-1/2 z-10 w-[min(760px,92vw)] -translate-x-1/2 rounded-xl border border-line bg-panel/95 p-3 shadow-xl backdrop-blur"
    >
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Time range"
          value={presetIndex}
          onChange={(e) => onPreset(Number(e.target.value))}
          className="rounded border border-line bg-bg px-2 py-1 text-sm"
        >
          {RANGE_PRESETS.map((p, i) => (
            <option key={p.label} value={i}>
              {p.label}
            </option>
          ))}
        </select>
        <button
          onClick={onLoad}
          disabled={loading}
          className="rounded border border-accent/60 px-2 py-1 text-sm text-accent hover:bg-accent/10 disabled:opacity-60"
        >
          {loading ? "Loading…" : controls ? "Reload" : "Load"}
        </button>

        <button
          onClick={() => controls?.toggle()}
          disabled={!controls}
          aria-label={controls?.playing ? "Pause" : "Play"}
          className="ml-2 grid size-8 place-items-center rounded-full bg-accent text-bg disabled:opacity-40"
        >
          {controls?.playing ? "❚❚" : "▶"}
        </button>
        <div
          role="group"
          aria-label="Speed"
          className="flex overflow-hidden rounded border border-line"
        >
          {SPEEDS.map((s) => (
            <button
              key={s}
              disabled={!controls}
              aria-pressed={controls?.speed === s}
              onClick={() => controls?.setSpeed(s)}
              className={`num px-2 py-1 text-xs disabled:opacity-40 ${controls?.speed === s ? "bg-accent text-bg" : "hover:bg-panel-2"}`}
            >
              {s}x
            </button>
          ))}
        </div>
        <span className="num ml-auto text-sm" aria-live="off">
          {controls ? clock(controls.time) : "—"}
        </span>
      </div>

      <div className="mt-2 flex items-center gap-2 text-xs text-muted">
        <span className="num">{start != null ? clock(start).slice(0, 8) : "--:--:--"}</span>
        <label htmlFor={sliderId} className="sr-only">
          Playback position
        </label>
        <input
          id={sliderId}
          type="range"
          min={start ?? 0}
          max={end ?? 1}
          step={1}
          value={controls?.time ?? start ?? 0}
          disabled={!controls}
          onChange={(e) => controls?.seek(Number(e.target.value))}
          className="h-1.5 flex-1 accent-[var(--color-accent)] disabled:opacity-40"
        />
        <span className="num">{end != null ? clock(end).slice(0, 8) : "--:--:--"}</span>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-xs text-danger">
          {error}
        </p>
      )}
      {!controls && !error && !loading && (
        <p className="mt-2 text-xs text-muted">Choose a range and press Load to replay the map.</p>
      )}
    </section>
  );
}
