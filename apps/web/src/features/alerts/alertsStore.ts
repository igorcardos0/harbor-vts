import { atom } from "jotai";
import type { AlertFrameItem } from "../live-map/useLiveSocket";

export interface Toast {
  key: number;
  alert: AlertFrameItem;
}

/** Alerts that just arrived by WebSocket and deserve the operator's attention. */
export const toastsAtom = atom<Toast[]>([]);
