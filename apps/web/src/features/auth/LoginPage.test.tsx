import { createStore, Provider } from "jotai";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "./LoginPage";

function setup() {
  // A fresh store per test: the session atom must not leak from one test to the next.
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

async function fill(password: string) {
  await userEvent.type(screen.getByLabelText("Password"), password);
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it("shows a clear message for a wrong password, without saying which part was wrong", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ title: "Unauthorized" }), { status: 401 })),
    );
    setup();
    await fill("nope");
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong e-mail or password.");
  });

  it("explains rate limiting", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ title: "Too many" }), { status: 429 })),
    );
    setup();
    await fill("x");
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
  });

  it("explains that the server is unreachable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("failed");
      }),
    );
    setup();
    await fill("x");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the server");
  });

  it("signs in, stores the session and goes to the console", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              access_token: "tok",
              token_type: "bearer",
              expires_in: 28800,
              user: { id: "1", email: "operator@harbor.local", role: "operator" },
            }),
            { status: 200 },
          ),
      ),
    );
    setup();
    await fill("harbor-dev");
    await waitFor(() => expect(screen.getByText("console")).toBeInTheDocument());
    expect(JSON.parse(localStorage.getItem("harbor.session") ?? "{}").token).toBe("tok");
  });

  it("fills the demo account with one click", async () => {
    setup();
    await userEvent.click(screen.getByRole("button", { name: /Viewer/ }));
    expect(screen.getByLabelText("E-mail")).toHaveValue("viewer@harbor.local");
    expect(screen.getByLabelText("Password")).toHaveValue("harbor-dev");
  });
});
