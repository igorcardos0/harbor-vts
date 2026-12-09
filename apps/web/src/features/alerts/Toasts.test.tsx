import { act, render, screen } from "@testing-library/react";
import { createStore, Provider } from "jotai";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AlertFrameItem } from "../live-map/useLiveSocket";
import { toastsAtom } from "./alertsStore";
import { Toasts } from "./Toasts";

const alert: AlertFrameItem = {
  id: "a1",
  type: "collision_risk",
  severity: "high",
  change: "opened",
  mmsi: 710999001,
  other_mmsi: 710999002,
  zone_id: null,
  data: { cpa_nm: 0.1, tcpa_min: 5.2 },
  updated_at: "2026-12-09T12:00:00Z",
};

describe("Toasts", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("announces a serious alert in an assertive live region and then goes away", () => {
    const store = createStore();
    store.set(toastsAtom, [{ key: 1, alert }]);
    const { container } = render(
      <Provider store={store}>
        <Toasts />
      </Provider>,
    );
    expect(container.querySelector('[aria-live="assertive"]')).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("HIGH · Collision risk");
    expect(screen.getByRole("alert")).toHaveTextContent("CPA 0.10 NM · TCPA 5.2 min");

    act(() => {
      vi.advanceTimersByTime(9500);
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows at most three at a time", () => {
    const store = createStore();
    store.set(
      toastsAtom,
      [1, 2, 3, 4, 5].map((key) => ({ key, alert: { ...alert, id: `a${key}` } })),
    );
    render(
      <Provider store={store}>
        <Toasts />
      </Provider>,
    );
    expect(screen.getAllByRole("alert")).toHaveLength(3);
  });
});
