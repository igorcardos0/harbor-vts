import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createStore, Provider } from "jotai";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sessionAtom, type Session } from "../auth/session";
import type { Alert } from "../../shared/lib/apiClient";
import { AlertsPanel, sortAlerts } from "./AlertsPanel";

const base: Alert = {
  id: "a1",
  dedup_key: "cpa:1:2",
  type: "collision_risk",
  severity: "medium",
  state: "open",
  mmsi: 1,
  other_mmsi: 2,
  zone_id: null,
  data: { cpa_nm: 0.12, tcpa_min: 9.5 },
  opened_at: "2026-12-09T12:00:00Z",
  updated_at: "2026-12-09T12:00:00Z",
  closed_at: null,
  acknowledged_at: null,
};
const alert = (over: Partial<Alert>): Alert => ({ ...base, ...over });

const session = (role: "viewer" | "operator" | "admin"): Session => ({
  token: "t",
  user: { id: "u", email: `${role}@harbor.local`, role },
  expiresAt: Date.now() + 1e6,
});

function mockApi(open: Alert[], acknowledged: Alert[] = []) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
      if (url.includes("state=open")) return json({ items: open, next_cursor: null });
      if (url.includes("state=acknowledged"))
        return json({ items: acknowledged, next_cursor: null });
      if (url.endsWith("/ack")) return json({ ...open[0], state: "acknowledged" });
      return new Response("{}", { status: 404 });
    }),
  );
  return calls;
}

function renderPanel(role: "viewer" | "operator" | "admin") {
  const store = createStore();
  store.set(sessionAtom, session(role));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <AlertsPanel nowMs={Date.parse("2026-12-09T12:05:00Z")} />
      </QueryClientProvider>
    </Provider>,
  );
}

describe("sortAlerts", () => {
  it("puts high before medium, newest first inside a severity, acknowledged last", () => {
    const sorted = sortAlerts([
      alert({ id: "old-medium", severity: "medium", opened_at: "2026-12-09T11:00:00Z" }),
      alert({ id: "ack-high", severity: "high", state: "acknowledged" }),
      alert({ id: "new-medium", severity: "medium", opened_at: "2026-12-09T12:00:00Z" }),
      alert({ id: "high", severity: "high" }),
    ]);
    expect(sorted.map((a) => a.id)).toEqual(["high", "new-medium", "old-medium", "ack-high"]);
  });
});

describe("AlertsPanel", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows each alert with its severity word, the numbers and the age", async () => {
    mockApi([alert({ severity: "high" })]);
    renderPanel("operator");
    expect(await screen.findByText("Collision risk")).toBeInTheDocument();
    expect(screen.getByText(/HIGH/)).toBeInTheDocument();
    expect(screen.getByText("CPA 0.12 NM · TCPA 9.5 min")).toBeInTheDocument();
    expect(screen.getByText("5 min ago")).toBeInTheDocument();
  });

  it("says so when there is nothing to worry about", async () => {
    mockApi([]);
    renderPanel("operator");
    expect(await screen.findByText(/No open alerts/)).toBeInTheDocument();
  });

  it("shows an error instead of an empty list when the API fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 500 })),
    );
    renderPanel("operator");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load alerts");
  });

  it("an operator can acknowledge, and the call goes to the right endpoint", async () => {
    const calls = mockApi([alert({})]);
    renderPanel("operator");
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(calls).toContain("POST /api/alerts/a1/ack"));
  });

  it("a viewer does not get the acknowledge button", async () => {
    mockApi([alert({})]);
    renderPanel("viewer");
    await screen.findByText("Collision risk");
    expect(screen.queryByRole("button", { name: "Acknowledge" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Locate" })).toBeInTheDocument();
  });

  it("an acknowledged alert shows a mark and no button", async () => {
    mockApi([], [alert({ state: "acknowledged" })]);
    renderPanel("admin");
    expect(await screen.findByText(/Acknowledged/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).not.toBeInTheDocument();
  });

  it("shows the API's message when acknowledging fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST")
          return new Response(
            JSON.stringify({ title: "Forbidden", detail: "Operator role required." }),
            {
              status: 403,
            },
          );
        const items = url.includes("state=open") ? [alert({})] : [];
        return new Response(JSON.stringify({ items, next_cursor: null }), { status: 200 });
      }),
    );
    renderPanel("operator");
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByText("Operator role required.")).toBeInTheDocument();
  });
});
