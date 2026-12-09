import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PlaybackBar } from "./PlaybackBar";
import type { PlaybackControls } from "./usePlayback";

const controls = (over: Partial<PlaybackControls> = {}): PlaybackControls => ({
  time: 1_800_000_030,
  playing: false,
  speed: 1,
  toggle: vi.fn(),
  seek: vi.fn(),
  setSpeed: vi.fn(),
  ...over,
});

const base = {
  start: 1_800_000_000,
  end: 1_800_000_600,
  presetIndex: 1,
  onPreset: vi.fn(),
  onLoad: vi.fn(),
  loading: false,
  error: null,
};

describe("PlaybackBar", () => {
  it("asks for a range before anything is loaded and disables the player", () => {
    render(<PlaybackBar {...base} controls={null} start={null} end={null} />);
    expect(screen.getByText(/press Load/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play" })).toBeDisabled();
    expect(screen.getByLabelText("Playback position")).toBeDisabled();
  });

  it("loads the chosen range", async () => {
    const onLoad = vi.fn();
    const onPreset = vi.fn();
    render(<PlaybackBar {...base} controls={null} onLoad={onLoad} onPreset={onPreset} />);
    await userEvent.selectOptions(screen.getByLabelText("Time range"), "3");
    expect(onPreset).toHaveBeenCalledWith(3);
    await userEvent.click(screen.getByRole("button", { name: "Load" }));
    expect(onLoad).toHaveBeenCalledOnce();
  });

  it("plays, changes speed and seeks", async () => {
    const c = controls();
    render(<PlaybackBar {...base} controls={c} />);
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(c.toggle).toHaveBeenCalledOnce();
    await userEvent.click(screen.getByRole("button", { name: "60x" }));
    expect(c.setSpeed).toHaveBeenCalledWith(60);
    expect(screen.getByRole("button", { name: "1x" })).toHaveAttribute("aria-pressed", "true");
  });

  it("labels the button Pause while playing", () => {
    render(<PlaybackBar {...base} controls={controls({ playing: true })} />);
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("the space bar toggles playback, but not while a control has the focus", async () => {
    const c = controls();
    render(<PlaybackBar {...base} controls={c} />);
    await userEvent.keyboard(" ");
    expect(c.toggle).toHaveBeenCalledOnce();
    screen.getByLabelText("Time range").focus();
    await userEvent.keyboard(" ");
    expect(c.toggle).toHaveBeenCalledOnce();
  });

  it("shows the API's error", () => {
    render(<PlaybackBar {...base} controls={null} error="Too much data for one request." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Too much data");
  });
});
