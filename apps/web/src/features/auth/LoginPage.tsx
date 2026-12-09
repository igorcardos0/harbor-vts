import { useAtom } from "jotai";
import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { ApiError, guestLogin, login } from "../../shared/lib/apiClient";
import { persist, sessionAtom, toSession } from "./session";

const ALL_DEMO = [
  { email: "viewer@harbor.local", label: "Viewer", hint: "read only" },
  { email: "operator@harbor.local", label: "Operator", hint: "+ acknowledge alerts" },
  { email: "admin@harbor.local", label: "Admin", hint: "+ manage zones" },
];

// A public build lists only the accounts the server seeds (VITE_DEMO_ROLES=viewer).
// The password shown for the demo accounts; public builds set VITE_DEMO_PASSWORD to the seeded one.
const DEMO_PASSWORD = String(import.meta.env.VITE_DEMO_PASSWORD ?? "harbor-dev");
// Public builds offer a one-click, read-only visit (the API must run with GUEST_LOGIN=true).
const GUEST = String(import.meta.env.VITE_GUEST_LOGIN ?? "") === "true";
const ROLES = String(import.meta.env.VITE_DEMO_ROLES ?? "")
  .split(",")
  .map((r) => r.trim().toLowerCase())
  .filter(Boolean);
const DEMO = ROLES.includes("none")
  ? []
  : ALL_DEMO.filter((d) => ROLES.length === 0 || ROLES.includes(d.label.toLowerCase()));

export function LoginPage() {
  const [session, setSession] = useAtom(sessionAtom);
  const navigate = useNavigate();
  const [email, setEmail] = useState("operator@harbor.local");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (session) return <Navigate to="/" replace />;

  async function enter(request: () => ReturnType<typeof login>, wrongCredentials: string) {
    setBusy(true);
    setError(null);
    try {
      const next = toSession(await request());
      persist(next);
      setSession(next);
      navigate("/", { replace: true });
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.status === 401
            ? wrongCredentials
            : e.status === 429
              ? "Too many attempts. Wait a minute and try again."
              : e.message
          : "Unexpected error.",
      );
    } finally {
      setBusy(false);
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    return enter(() => login(email, password), "Wrong e-mail or password.");
  };
  const visit = () => enter(guestLogin, "Guest access is not available.");

  return (
    <main className="grid min-h-full place-items-center bg-[radial-gradient(ellipse_at_top,#12304a,#08121d_70%)] p-4">
      <form
        onSubmit={submit}
        className="w-full max-w-sm space-y-5 rounded-xl border border-line bg-panel/90 p-7 shadow-2xl"
        aria-labelledby="login-title"
      >
        <header className="space-y-1">
          <div className="flex items-center gap-2 text-accent">
            <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true">
              <path d="M16 3l9 25-9-5-9 5z" fill="currentColor" />
            </svg>
            <span className="text-sm font-semibold tracking-widest uppercase">Harbor VTS</span>
          </div>
          <h1 id="login-title" className="text-xl font-semibold">
            Operator console
          </h1>
          <p className="text-sm text-muted">Vessel traffic monitoring · Port of Santos (demo)</p>
        </header>

        <label className="block space-y-1.5 text-sm">
          <span className="text-muted">E-mail</span>
          <input
            type="email"
            required
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-full rounded-md border border-line bg-bg px-3 py-2 outline-none focus:border-accent"
          />
        </label>
        <label className="block space-y-1.5 text-sm">
          <span className="text-muted">Password</span>
          <input
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="w-full rounded-md border border-line bg-bg px-3 py-2 outline-none focus:border-accent"
          />
        </label>

        {error && (
          <p
            role="alert"
            className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger"
          >
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-accent px-3 py-2 font-medium text-bg transition hover:brightness-110 disabled:opacity-60"
        >
          {busy ? "Signing in…" : "Sign in"}
        </button>

        {GUEST && (
          <div className="space-y-2 border-t border-line pt-4 text-xs text-muted">
            <button
              type="button"
              onClick={visit}
              disabled={busy}
              className="w-full rounded-md border border-accent px-3 py-2 text-sm font-medium text-accent transition hover:bg-accent/10 disabled:opacity-60"
            >
              Continue as guest
            </button>
            <p>Read-only visit, no account needed. The session lasts two hours.</p>
          </div>
        )}

        {DEMO.length > 0 && (
          <div className="border-t border-line pt-4 text-xs text-muted">
            <p className="mb-2">
              Demo accounts (password <code className="text-ink">{DEMO_PASSWORD}</code>):
            </p>
            <ul className="space-y-1">
              {DEMO.map((d) => (
                <li key={d.email}>
                  <button
                    type="button"
                    onClick={() => {
                      setEmail(d.email);
                      setPassword(DEMO_PASSWORD);
                    }}
                    className="text-left hover:text-ink"
                  >
                    <span className="text-accent">{d.label}</span> · {d.hint}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>
    </main>
  );
}
