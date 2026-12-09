import { atom } from "jotai";
import { setToken, type LoginResponse, type User } from "../../shared/lib/apiClient";

const KEY = "harbor.session";

export interface Session {
  token: string;
  user: User;
  /** Epoch ms when the token expires. */
  expiresAt: number;
}

function load(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const session = JSON.parse(raw) as Session;
    return session.expiresAt > Date.now() ? session : null;
  } catch {
    return null; // storage blocked or corrupted: just ask for a login
  }
}

export function persist(session: Session | null): void {
  try {
    if (session) localStorage.setItem(KEY, JSON.stringify(session));
    else localStorage.removeItem(KEY);
  } catch {
    /* private mode: the session simply lives until the tab closes */
  }
  setToken(session?.token ?? null);
}

export function toSession(response: LoginResponse, now: number = Date.now()): Session {
  return {
    token: response.access_token,
    user: response.user,
    expiresAt: now + response.expires_in * 1000,
  };
}

const initial = load();
setToken(initial?.token ?? null);

export const sessionAtom = atom<Session | null>(initial);

/** The role is shown/hidden in the UI only; the API enforces it on every call. */
export const canAcknowledge = (user: User): boolean => user.role !== "viewer";
