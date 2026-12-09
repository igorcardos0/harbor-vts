/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev the browser talks to the Vite server, which forwards /api and /ws to the FastAPI app.
// That keeps one origin (no CORS in dev) and lets the WebSocket use the same host as the page.
const API = process.env.VITE_API_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: API, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, "") },
      "/ws": { target: API, ws: true },
    },
  },
  test: {
    globals: true, // lets Testing Library clean up the DOM after each test
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    css: false,
    // Playwright specs run with `pnpm run e2e`, not in Vitest.
    exclude: ["e2e/**", "node_modules/**", "dist/**", "storybook-static/**"],
  },
});
