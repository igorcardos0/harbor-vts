import type { Timeline } from "./timeline";

export const SPEEDS = [1, 10, 60] as const;
export type Speed = (typeof SPEEDS)[number];

/**
 * The player's clock. It does not know about React or the map: `tick` is called by a
 * requestAnimationFrame loop with the real time elapsed, and the clock advances by
 * `elapsed * speed`.
 */
export class PlaybackEngine {
  time: number;
  speed: Speed = 1;
  playing = false;

  constructor(readonly timeline: Timeline) {
    this.time = timeline.start;
  }

  get duration(): number {
    return this.timeline.end - this.timeline.start;
  }

  seek(time: number): void {
    this.time = Math.min(this.timeline.end, Math.max(this.timeline.start, time));
  }

  play(): void {
    // Pressing play at the end starts over, as every media player does.
    if (this.time >= this.timeline.end) this.time = this.timeline.start;
    this.playing = true;
  }

  pause(): void {
    this.playing = false;
  }

  toggle(): void {
    if (this.playing) this.pause();
    else this.play();
  }

  setSpeed(speed: Speed): void {
    this.speed = speed;
  }

  /** Returns true when the clock moved. Stops by itself at the end of the interval. */
  tick(elapsedMs: number): boolean {
    if (!this.playing) return false;
    this.time += (elapsedMs / 1000) * this.speed;
    if (this.time >= this.timeline.end) {
      this.time = this.timeline.end;
      this.playing = false;
    }
    return true;
  }
}
