import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import ErrorBoundary from "./components/common/ErrorBoundary";
import { initSentry } from "./utils/sentry";
import "./theme.css";
import { initializeBackendEndpoint } from "./utils/backendEndpoint";
import { invoke } from "@tauri-apps/api/core";

function ShellReady() {
  React.useEffect(() => {
    if (!("__TAURI_INTERNALS__" in window)) return;
    const frame = requestAnimationFrame(() => {
      void invoke("update_shell_ui_ready").catch(() => { /* Native continuation times out closed. */ });
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  return null;
}

// Initialise Sentry before rendering (no-op if consent not given or no DSN)
initSentry();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      retry: 1,
    },
  },
});

async function bootstrap() {
  const root = document.getElementById("root")!;
  try {
    await initializeBackendEndpoint();
  } catch {
    root.textContent = "Backend endpoint selection failed. Check ATC_SERVER_PORT and restart ATC. No backend connection was attempted.";
    return;
  }
ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <App />
        <ShellReady />
      </QueryClientProvider>
    </ErrorBoundary>
  </React.StrictMode>,
);
}
void bootstrap();
