import { createStore, Provider } from "jotai";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
  localStorage.clear();
});

async function setup(guestLogin: string) {
  vi.stubEnv("VITE_GUEST_LOGIN", guestLogin);
  vi.resetModules();
  const { LoginPage } = await import("./LoginPage");
  render(
    <Provider store={createStore()}>
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<p>console</p>} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
}

describe("guest access", () => {
  it("is hidden unless the build enables it", async () => {
    await setup("");
    expect(screen.queryByRole("button", { name: "Continue as guest" })).toBeNull();
  });

  it("signs in with one click as a read-only viewer", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            access_token: "t",
            token_type: "bearer",
            expires_in: 7200,
            user: { id: "guest-1", email: "guest", role: "viewer" },
          }),
          { status: 200 },
        ),
    );
    vi.stubGlobal("fetch", fetchMock);
    await setup("true");
    await userEvent.click(screen.getByRole("button", { name: "Continue as guest" }));
    await waitFor(() => expect(screen.getByText("console")).toBeInTheDocument());
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/guest",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
