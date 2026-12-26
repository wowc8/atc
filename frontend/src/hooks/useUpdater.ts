import {
  createContext,
  createElement,
  useContext,
  useState,
  useRef,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import {
  githubReleases,
  newerRelease,
  type UpdateInfo,
} from "./releaseUpdates";
export type { UpdateInfo } from "./releaseUpdates";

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
  canInstall: boolean;
  bannerDismissed: boolean;
  installBlocker: string;
  checkForUpdates: () => Promise<void>;
  downloadAndInstall: () => Promise<void>;
  dismissUpdate: () => void;
  signedState: string;
  prepareSignedUpdate: () => Promise<void>;
  cancelSignedUpdate: () => Promise<void>;
}
interface UpdaterAvailability {
  available: boolean;
  reason: string;
  version: string;
  channel: "stable" | "prerelease";
}
export const UPDATER_UNAVAILABLE =
  "Installation is unavailable: signed-fixture acceptance and installed-app lifecycle validation are pending.";
const UpdaterContext = createContext<UseUpdaterReturn | null>(null);

/** One shell-owned controller shared by Settings and the banner. No automatic
 * network polling, install, or restart. Public release discovery is not trust. */
function useUpdaterController(): UseUpdaterReturn {
  const desktop =
    typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
  const [dismissed, setDismissed] = useState(false);
  const [signedState, setSignedState] = useState("Not prepared");
  const signedEpoch = useRef(0);
  const prepareSignedUpdate = async () => {
    const epoch = ++signedEpoch.current;
    setSignedState("Downloading and verifying signature; backend remains running…");
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const result = await invoke<{version: string | null; state: string}>("updater_prepare");
      if (epoch !== signedEpoch.current) return;
      setSignedState(result.state === "verified"
        ? `Signature verified for ${result.version}. Installation awaits signed-fixture acceptance; nothing installed.`
        : "No newer signed update on this channel.");
    } catch {
      if (epoch === signedEpoch.current) setSignedState("Signed update unavailable or signature verification failed. Nothing installed.");
    }
  };
  const cancelSignedUpdate = async () => {
    ++signedEpoch.current;
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("updater_cancel");
      setSignedState("Cancelled. Candidate discarded; backend and files unchanged.");
    } catch {
      setSignedState("Cancellation could not be confirmed. Nothing installed by this build.");
    }
  };
  const [attemptedInstall, setAttemptedInstall] = useState(false);
  const native = useQuery({
    queryKey: ["updater", "native"],
    enabled: desktop,
    retry: false,
    staleTime: Infinity,
    queryFn: async () => {
      const { invoke } = await import("@tauri-apps/api/core");
      return invoke<UpdaterAvailability>("updater_availability");
    },
  });
  const releases = useQuery({
    queryKey: ["updater", "releases"],
    enabled: false,
    retry: false,
    queryFn: async () => githubReleases(AbortSignal.timeout(20_000)),
  });
  let updateInfo: UpdateInfo | null = null;
  let invalidVersion = false;
  if (native.data && releases.data) {
    try {
      updateInfo = newerRelease(native.data.version, releases.data);
    } catch {
      invalidVersion = true;
    }
  }
  const error =
    native.isError || releases.isError || invalidVersion
      ? "Unable to check for updates. Check your connection and try again; nothing was installed."
      : null;
  const checkForUpdates = async () => {
    setDismissed(false);
    setAttemptedInstall(false);
    if (!desktop || native.isFetching || releases.isFetching) return;
    if (!native.data) {
      const result = await native.refetch();
      if (!result.data) return;
    }
    await releases.refetch();
  };
  return {
    status: !desktop
      ? "unavailable"
      : native.isFetching || releases.isFetching
        ? "checking"
        : error
          ? "error"
          : updateInfo
            ? "available"
            : releases.isSuccess
              ? "idle"
              : "unavailable",
    updateInfo,
    bannerDismissed: dismissed,
    error: !desktop
      ? "Update checking is available in the desktop app."
      : (error ?? (attemptedInstall ? UPDATER_UNAVAILABLE : null)),
    progress: 0,
    version: native.data?.version ?? null,
    channel: native.data?.channel ?? null,
    // Even a native flag must not bypass signature/feed/lifecycle provisioning.
    canInstall: false,
    installBlocker: UPDATER_UNAVAILABLE,
    checkForUpdates,
    downloadAndInstall: async () => {
      setAttemptedInstall(true);
    },
    signedState,
    prepareSignedUpdate,
    cancelSignedUpdate,
    dismissUpdate: () => setDismissed(true),
  };
}
export function UpdaterProvider({ children }: { children: ReactNode }) {
  const controller = useUpdaterController();
  return createElement(
    UpdaterContext.Provider,
    { value: controller },
    children,
  );
}
export function useUpdater(): UseUpdaterReturn {
  const controller = useContext(UpdaterContext);
  if (!controller) throw new Error("useUpdater requires UpdaterProvider");
  return controller;
}
