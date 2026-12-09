import { describe, expect, it } from "vitest";
import { PlaybackEngine } from "./engine";
import { buildTimeline } from "./timeline";

const engine = () => new PlaybackEngine(buildTimeline([], 1000, 1100));

describe("PlaybackEngine", () => {
  it("starts paused at the beginning", () => {
    const e = engine();
    expect(e.time).toBe(1000);
    expect(e.playing).toBe(false);
    expect(e.tick(1000)).toBe(false);
    expect(e.time).toBe(1000);
  });

  it("advances elapsed real time times the speed", () => {
    const e = engine();
    e.play();
    e.tick(2000);
    expect(e.time).toBe(1002);
    e.setSpeed(60);
    e.tick(500);
    expect(e.time).toBe(1032);
  });

  it("stops by itself at the end and does not go past it", () => {
    const e = engine();
    e.setSpeed(60);
    e.play();
    e.tick(5000);
    expect(e.time).toBe(1100);
    expect(e.playing).toBe(false);
  });

  it("play at the end starts over", () => {
    const e = engine();
    e.seek(1100);
    e.play();
    expect(e.time).toBe(1000);
    expect(e.playing).toBe(true);
  });

  it("seek stays inside the interval", () => {
    const e = engine();
    e.seek(5000);
    expect(e.time).toBe(1100);
    e.seek(-5);
    expect(e.time).toBe(1000);
  });

  it("toggle flips between play and pause", () => {
    const e = engine();
    e.toggle();
    expect(e.playing).toBe(true);
    e.toggle();
    expect(e.playing).toBe(false);
  });
});
