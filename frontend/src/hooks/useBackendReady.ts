import { useCallback, useEffect, useState } from "react";

const BASE_URL =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window
    ? "http://127.0.0.1:8420"
    : "";

const INITIAL_INTERVAL_MS = 1_000;
const MAX_INTERVAL_MS = 5_000;
const MAX_ATTEMPTS = 60;

export interface BackendReadyState {
  ready: boolean;
  error: string | null;
  attempt: number;
  recheck: () => void;
}

/** Rechecking only observes readiness; it never starts or replays a transaction. */
export function useBackendReady(enabled: boolean): BackendReadyState {
  const [state, setState] = useState<Omit<BackendReadyState, "recheck">>({
    ready: false,
    error: null,
    attempt: 0,
  });
  const [revision, setRevision] = useState(0);
  const recheck = useCallback(() => {
    setState({ ready: false, error: null, attempt: 0 });
    setRevision((value) => value + 1);
  }, []);

  useEffect(() => {
    if (!enabled) {
      setState({ ready: true, error: null, attempt: 0 });
      return;
    }
    let attempt = 0;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll(): Promise<void> {
      if (cancelled) return;
      attempt += 1;
      setState((prev) => ({ ...prev, attempt }));
      try {
        if (typeof window !== "undefined" && "__TAURI_INTERNALS__" in window) {
          const { invoke } = await import("@tauri-apps/api/core");
          const startupError = await invoke<string | null>("backend_startup_error");
          if (cancelled) return;
          if (startupError) {
            setState({ ready: false, error: startupError, attempt });
            return;
          }
        }
        const res = await fetch(`${BASE_URL}/api/health`, { signal: AbortSignal.timeout(4_000) });
        if (res.ok) {
          const body = (await res.json()) as { status?: string };
          if (cancelled) return;
          if (body.status === "ok" || body.status === "degraded") {
            setState({ ready: true, error: null, attempt });
            return;
          }
        }
      } catch {
        // Network error — keep polling within this observation epoch.
      }
      if (cancelled) return;
      if (attempt >= MAX_ATTEMPTS) {
        setState({ ready: false, error: "Backend did not start in time. Recheck the connection after recovery.", attempt });
        return;
      }
      const delay = Math.min(INITIAL_INTERVAL_MS * attempt, MAX_INTERVAL_MS);
      timer = setTimeout(() => void poll(), delay);
    }
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [enabled, revision]);
  return { ...state, recheck };
}
