import { useState, useCallback, useRef } from "react";

export interface UpdateInfo {
  version: string;
  date?: string;
  body?: string;
}

export type UpdateStatus =
  | "idle"
  | "checking"
  | "available"
  | "downloading"
  | "unavailable"
  | "error";

export interface UseUpdaterReturn {
  status: UpdateStatus;
  updateInfo: UpdateInfo | null;
  error: string | null;
  progress: number;
  version: string | null;
  channel: "stable" | "prerelease" | null;
  checkForUpdates: () => Promise<void>;
  downloadAndInstall: () => Promise<void>;
  dismissUpdate: () => void;
}

interface UpdaterAvailability {
  available: boolean;
  reason: string;
  version: string;
  channel: "stable" | "prerelease";
}

export const UPDATER_UNAVAILABLE =
  "In-app updates are unavailable in this build. Signed update delivery is not configured.";

/** Fail closed until native signature verification and release delivery are provisioned.
 * No polling, GitHub API fallback, download, installation, or process restart.
 */
export function useUpdater(): UseUpdaterReturn {
  const [status, setStatus] = useState<UpdateStatus>("unavailable");
  const [error, setError] = useState<string | null>(UPDATER_UNAVAILABLE);
  const [version, setVersion] = useState<string | null>(null);
  const [channel, setChannel] = useState<"stable" | "prerelease" | null>(null);
  const busy = useRef(false);

  const checkForUpdates = useCallback(async () => {
    if (busy.current) return;
    if (!("__TAURI_INTERNALS__" in window)) {
      setStatus("unavailable");
      setError(
        "In-app updates are available only in the desktop app, once signed delivery is configured.",
      );
      return;
    }
    busy.current = true;
    setStatus("checking");
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const result = await invoke<UpdaterAvailability>("updater_availability");
      setVersion(result.version);
      setChannel(result.channel);
      // A native availability flag alone cannot authorize installation. Enabling
      // delivery requires the separately reviewed contract in docs/signed-updater.md.
      setError(result.available ? UPDATER_UNAVAILABLE : result.reason);
      setStatus("unavailable");
    } catch {
      setStatus("error");
      setError(
        "Unable to verify signed update availability. No update was downloaded or installed.",
      );
    } finally {
      busy.current = false;
    }
  }, []);

  const downloadAndInstall = useCallback(async () => {
    // Guard legacy callers too: never import an updater/process plugin here.
    setStatus("unavailable");
    setError(UPDATER_UNAVAILABLE);
  }, []);

  const dismissUpdate = useCallback(() => {
    setStatus("unavailable");
  }, []);

  return {
    status,
    updateInfo: null,
    error,
    progress: 0,
    version,
    channel,
    checkForUpdates,
    downloadAndInstall,
    dismissUpdate,
  };
}
