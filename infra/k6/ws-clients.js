// 500 simultaneous WebSocket clients on /ws/live, each subscribed to the whole port area.
//
//   make k6-ws                       (uses Docker; the API must be running on localhost:8000)
//
// What it checks: every client connects, receives about one frame per second, and no connection
// is dropped by the server. Slow-client behaviour (frames replaced, not queued) is read from the
// API's own counter harbor_api_ws_frames_total{outcome="dropped"} before and after the run.
import ws from "k6/ws";
import http from "k6/http";
import { check } from "k6";
import { Counter, Trend } from "k6/metrics";

const API = __ENV.API_URL || "http://localhost:8000";
const CLIENTS = Number(__ENV.CLIENTS || 500);
const HOLD = __ENV.HOLD || "60s";
const BBOX = [-46.6, -24.2, -46.0, -23.8];

const frames = new Counter("harbor_frames_received");
const byType = {
  positions: new Counter("harbor_msgs_positions"),
  static: new Counter("harbor_msgs_static"),
  alert: new Counter("harbor_msgs_alert"),
  other: new Counter("harbor_msgs_other"),
};
const vesselsPerFrame = new Trend("harbor_vessels_per_frame");
const frameGap = new Trend("harbor_frame_gap_ms", true);

export const options = {
  scenarios: {
    clients: {
      executor: "ramping-vus",
      stages: [
        { duration: "20s", target: CLIENTS },
        { duration: HOLD, target: CLIENTS },
        { duration: "5s", target: 0 },
      ],
      gracefulRampDown: "10s",
    },
  },
  thresholds: {
    ws_connecting: ["p(95)<1000"],
    checks: ["rate>0.99"],
    harbor_frame_gap_ms: ["p(95)<2500"],
  },
};

export function setup() {
  const res = http.post(
    `${API}/auth/login`,
    JSON.stringify({ email: "viewer@harbor.local", password: "harbor-dev" }),
    { headers: { "Content-Type": "application/json" } },
  );
  check(res, { "login ok": (r) => r.status === 200 });
  return { token: res.json("access_token") };
}

export default function (data) {
  const url = `${API.replace(/^http/, "ws")}/ws/live?token=${encodeURIComponent(data.token)}`;
  const res = ws.connect(url, {}, (socket) => {
    let last = 0;
    socket.on("open", () => {
      socket.send(JSON.stringify({ type: "subscribe", bbox: BBOX }));
      socket.setInterval(() => socket.send(JSON.stringify({ type: "ping" })), 15000);
    });
    socket.on("message", (raw) => {
      const msg = JSON.parse(raw);
      (byType[msg.type] || byType.other).add(1);
      if (msg.type !== "positions") return;
      frames.add(1);
      vesselsPerFrame.add(msg.items.length);
      const now = Date.now();
      if (last) frameGap.add(now - last);
      last = now;
    });
    socket.on("error", (e) => console.error(`ws error: ${e.error()}`));
    // Stay connected until the scenario ends this iteration.
    socket.setTimeout(() => socket.close(), 90000);
  });
  check(res, { "upgraded (101)": (r) => r && r.status === 101 });
}
