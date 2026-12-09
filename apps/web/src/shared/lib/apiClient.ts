import type { components } from "../types/api";
import { apiUrl } from "./apiBase";

export type LoginResponse = components["schemas"]["LoginResponse"];
export type User = components["schemas"]["UserOut"];
export type VesselDetail = components["schemas"]["VesselDetail"];
export type VesselPosition = components["schemas"]["VesselPosition"];
export type SearchHit = components["schemas"]["SearchHit"];
export type Stats = components["schemas"]["Stats"];
export type Alert = components["schemas"]["AlertOut"];
export type AlertPage = components["schemas"]["AlertPage"];
export type Track = components["schemas"]["Track"];

/** RFC 9457 problem document sent by the API on every error. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly title: string,
    detail: string | undefined,
    readonly correlationId?: string,
  ) {
    super(detail ?? title);
    this.name = "ApiError";
  }
}

let onUnauthorized: () => void = () => {};
/** Called when a request that carried a token comes back 401 (expired or revoked session). */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

let currentToken: string | null = null;
export function setToken(token: string | null): void {
  currentToken = token;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (currentToken) headers.set("Authorization", `Bearer ${currentToken}`);
  let response: Response;
  try {
    response = await fetch(apiUrl(path), { ...init, headers });
  } catch {
    throw new ApiError(0, "Network error", "Cannot reach the server. Is the API running?");
  }
  if (!response.ok) {
    let body: { title?: string; detail?: string; correlation_id?: string } = {};
    try {
      body = await response.json();
    } catch {
      /* not JSON */
    }
    if (response.status === 401 && currentToken) onUnauthorized();
    throw new ApiError(
      response.status,
      body.title ?? response.statusText,
      typeof body.detail === "string" ? body.detail : undefined,
      body.correlation_id,
    );
  }
  // 204 No Content (DELETE) has no body: reading it as JSON would throw after a success.
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const guestLogin = (): Promise<LoginResponse> => api("/auth/guest", { method: "POST" });

export const login = (email: string, password: string): Promise<LoginResponse> =>
  api("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });

export const bboxParam = (b: [number, number, number, number]): string => b.join(",");
