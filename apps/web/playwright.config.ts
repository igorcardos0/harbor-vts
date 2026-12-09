import { defineConfig, devices } from "@playwright/test";

/**
 * The E2E suite drives the real stack (Kafka, PostGIS, processor, alert engine, API, web) fed by
 * the simulator: nothing is mocked. Start it first (`make e2e-stack`) or point E2E_BASE_URL at one.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false, // the tests share one stack and one set of alerts
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1440, height: 800 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
