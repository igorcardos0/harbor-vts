import { useCallback, useEffect, useRef, useState } from "react";
import { vesselStore } from "../live-map/vesselStore";
import { PlaybackEngine, type Speed } from "./engine";
import { sampleAt, type Timeline } from "./timeline";

export interface VesselMeta {
  name: string | null;
  grp: string | null;
  len: number | null;
}

export interface PlaybackControls {
  time: number;
  playing: boolean;
  speed: Speed;
  toggle: () => void;
  seek: (time: number) => void;
  setSpeed: (speed: Speed) => void;
}

/** Map frames are drawn at this rate; the slider and the clock text update less often. */
const DRAW_MS = 66;
const UI_MS = 200;

/**
 * Drives the player. Positions go straight into the vessel store (as in live mode), so React
 * only re-renders the slider and the clock a few times per second.
 */
export function usePlayback(
  timeline: Timeline | null,
  meta: ReadonlyMap<number, VesselMeta>,
): PlaybackControls | null {
  const engineRef = useRef<PlaybackEngine | null>(null);
  const redrawRef = useRef<() => void>(() => {});
  const [ui, setUi] = useState({ time: 0, playing: false, speed: 1 as Speed });

  useEffect(() => {
    if (!timeline) {
      engineRef.current = null;
      return;
    }
    const engine = new PlaybackEngine(timeline);
    engineRef.current = engine;

    const draw = () => {
      const items = sampleAt(timeline, engine.time).map((p) => ({ ...p, ...meta.get(p.mmsi) }));
      vesselStore.replaceAll(items);
    };
    const publish = () =>
      setUi({ time: engine.time, playing: engine.playing, speed: engine.speed });
    redrawRef.current = () => {
      draw();
      publish();
    };
    redrawRef.current();

    let raf = 0;
    let last = performance.now();
    let lastDraw = 0;
    let lastUi = 0;
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      const moved = engine.tick(now - last);
      last = now;
      if (moved && now - lastDraw >= DRAW_MS) {
        lastDraw = now;
        draw();
      }
      // `playing` can flip by itself (end of the interval): always publish that change.
      if (moved && (now - lastUi >= UI_MS || !engine.playing)) {
        lastUi = now;
        if (!engine.playing) draw();
        publish();
      }
    };
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      engineRef.current = null;
      vesselStore.clear();
    };
  }, [timeline, meta]);

  const toggle = useCallback(() => {
    engineRef.current?.toggle();
    redrawRef.current();
  }, []);
  const seek = useCallback((time: number) => {
    engineRef.current?.seek(time);
    redrawRef.current();
  }, []);
  const setSpeed = useCallback((speed: Speed) => {
    engineRef.current?.setSpeed(speed);
    redrawRef.current();
  }, []);

  return timeline ? { ...ui, toggle, seek, setSpeed } : null;
}
