import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useAtom } from "jotai";
import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { LoginPage } from "../features/auth/LoginPage";
import { persist, sessionAtom } from "../features/auth/session";
import { ConsolePage } from "../features/live-map/ConsolePage";
import { PlaybackPage } from "../features/playback/PlaybackPage";
import { ApiError, setUnauthorizedHandler } from "../shared/lib/apiClient";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      // A 401/403/404 will not get better by asking again.
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
      refetchOnWindowFocus: false,
    },
  },
});

function Protected({ children }: { children: React.ReactNode }) {
  const [session] = useAtom(sessionAtom);
  return session ? children : <Navigate to="/login" replace />;
}

export function App() {
  const [, setSession] = useAtom(sessionAtom);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      persist(null);
      queryClient.clear();
      setSession(null);
    });
  }, [setSession]);

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/"
            element={
              <Protected>
                <ConsolePage />
              </Protected>
            }
          />
          <Route
            path="/playback"
            element={
              <Protected>
                <PlaybackPage />
              </Protected>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
