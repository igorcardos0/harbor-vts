import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

async function load(apiUrl: string) {
  vi.stubEnv("VITE_API_URL", apiUrl);
  vi.resetModules();
  return import("./apiBase");
}

describe("apiBase", () => {
  it("uses the same origin when no API URL is set", async () => {
    const { apiUrl, wsUrl } = await load("");
    expect(apiUrl("/stats")).toBe("/api/stats");
    expect(wsUrl("t")).toBe(`ws://${location.host}/ws/live?token=t`);
  });

  it("points at a separate API host, with wss for https", async () => {
    const { apiUrl, wsUrl } = await load("https://api.example.com/");
    expect(apiUrl("/stats")).toBe("https://api.example.com/api/stats");
    expect(wsUrl("a b")).toBe("wss://api.example.com/ws/live?token=a+b");
  });
});
