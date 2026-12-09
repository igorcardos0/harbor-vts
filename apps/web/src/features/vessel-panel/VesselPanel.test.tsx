import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { vesselStore } from "../live-map/vesselStore";
import { VesselPanel } from "./VesselPanel";

const detail = {
  mmsi: 710999001,
  imo: 9100001,
  name: "SIM-COLLISION-A",
  callsign: "IVHZ1",
  ship_type: 70,
  ship_type_group: "cargo",
  length_m: 200,
  beam_m: 32,
  draught_m: 9,
  destination: "BRSSZ",
  eta: null,
  position: null,
};

function renderPanel(onClose = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <VesselPanel mmsi={710999001} onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

describe("VesselPanel", () => {
  beforeEach(() => {
    vesselStore.clear();
    vesselStore.upsertPositions([
      {
        mmsi: 710999001,
        lat: -23.98123,
        lon: -46.30012,
        sog: 11.24,
        cog: 312.5,
        hdg: 310,
        st: 0,
        t: Math.floor(Date.now() / 1000) - 3,
      },
    ]);
  });
  afterEach(() => vi.restoreAllMocks());

  it("shows the live position in nautical format and the static details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(detail), { status: 200 })),
    );
    renderPanel();
    expect(screen.getByText("23°58.874'S 046°18.007'W")).toBeInTheDocument();
    expect(screen.getByText("11.2 kn")).toBeInTheDocument();
    expect(screen.getByText("313°")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "SIM-COLLISION-A" })).toBeInTheDocument();
    expect(await screen.findByText("BRSSZ")).toBeInTheDocument();
    expect(screen.getByText("200 m")).toBeInTheDocument();
  });

  it("falls back to the MMSI when the name is unknown", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>(() => {})),
    );
    renderPanel();
    expect(screen.getByRole("heading", { name: "MMSI 710999001" })).toBeInTheDocument();
    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  it("shows an error instead of crashing when the API fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ title: "Not Found", detail: "No vessel with MMSI 710999001." }),
            {
              status: 404,
            },
          ),
      ),
    );
    renderPanel();
    expect(await screen.findByRole("alert")).toHaveTextContent("No vessel with MMSI 710999001.");
  });

  it("closes from the button", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(detail), { status: 200 })),
    );
    const onClose = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Close vessel panel" }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
