import { useEffect, useRef, useState } from "react";
import { vesselStore, type PositionItem, type StaticItem } from "./vesselStore";

export interface AlertFrameItem {
  id: string;
  type: string;
  severity: string;
  change: string;
  mmsi: number;
  other_mmsi: number | null;
  zone_id: string | null;
  data: Record<string, unknown>;
  updated_at: string;
}

export type Bbox = [number, number, number, number];
export type SocketState = "connecting" | "open" | "closed";

interface Frame {
  type: string;
  items?: unknown[];
  alert?: AlertFrameItem;
}

const wsUrl = (token: string): string => {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws/live?token=${encodeURIComponent(token)}`;
};

/**
 * Keeps one WebSocket open while `token` is set. Handlers only write into the vessel store:
 * no React state is touched per message. `bbox` is re-sent whenever the map moves.
 */
export function useLiveSocket(
  token: string | null,
  bbox: Bbox | null,
  onAuthFailure: () => void,
  onAlert: (alert: AlertFrameItem) => void,
): SocketState {
  const [state, setState] = useState<SocketState>("closed");
  const socketRef = useRef<WebSocket | null>(null);
  const bboxRef = useRef<Bbox | null>(bbox);
  const authFailure = useRef(onAuthFailure);
  const alertHandler = useRef(onAlert);
  useEffect(() => {
    bboxRef.current = bbox;
    authFailure.current = onAuthFailure;
    alertHandler.current = onAlert;
  });

  useEffect(() => {
    if (!token) return;
    let closedByUs = false;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;

    const connect = (): void => {
      setState("connecting");
      const ws = new WebSocket(wsUrl(token));
      socketRef.current = ws;
      ws.onopen = () => {
        retry = 0;
        setState("open");
        if (bboxRef.current) ws.send(JSON.stringify({ type: "subscribe", bbox: bboxRef.current }));
        ping = setInterval(() => ws.send(JSON.stringify({ type: "ping" })), 25_000);
      };
      ws.onmessage = (event: MessageEvent<string>) => {
        const frame = JSON.parse(event.data) as Frame;
        if (frame.type === "positions") vesselStore.upsertPositions(frame.items as PositionItem[]);
        else if (frame.type === "static") vesselStore.upsertStatics(frame.items as StaticItem[]);
        else if (frame.type === "alert" && frame.alert) alertHandler.current(frame.alert);
      };
      ws.onclose = (event) => {
        clearInterval(ping);
        setState("closed");
        if (closedByUs) return;
        if (event.code === 4401) {
          authFailure.current(); // token expired: back to the login screen
          return;
        }
        // Exponential backoff with a cap: 1, 2, 4, 8, 15 s...
        const delay = Math.min(15_000, 1000 * 2 ** retry++);
        timer = setTimeout(connect, delay);
      };
    };
    connect();

    return () => {
      closedByUs = true;
      clearTimeout(timer);
      clearInterval(ping);
      socketRef.current?.close();
    };
  }, [token]);

  useEffect(() => {
    const ws = socketRef.current;
    if (bbox && ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "subscribe", bbox }));
    }
  }, [bbox]);

  return state;
}
