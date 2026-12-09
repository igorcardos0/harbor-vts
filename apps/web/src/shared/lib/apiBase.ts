// Where the API lives. Empty means "same origin" (dev server proxy, or the Caddy front on the VPS).
// A build that is hosted apart from the API (Vercel) sets VITE_API_URL=https://api-host.
const base = String(import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

export const apiUrl = (path: string): string => `${base}/api${path}`;

export const wsUrl = (token: string): string => {
  const origin = base || `${location.protocol}//${location.host}`;
  const url = new URL("/ws/live", origin.replace(/^http/, "ws"));
  url.searchParams.set("token", token);
  return url.toString();
};
