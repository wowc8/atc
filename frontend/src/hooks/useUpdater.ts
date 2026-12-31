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
  signedCandidateId: number | null;
  signedVersion: string | null;
  bannerDismissed: boolean;
  installBlocker: string;
  checkForUpdates: () => Promise<void>;
  downloadAndInstall: () => Promise<void>;
  dismissUpdate: () => void;
  signedState: string;
  signedBusy: boolean;
  signedInstalling: boolean;
  prepareSignedUpdate: () => Promise<void>;
  cancelSignedUpdate: () => Promise<void>;
}
interface UpdaterAvailability {
  available: boolean;
  reason: string;
  version: string;
  channel: "stable" | "prerelease";
}
interface SignedCandidate {
  version: string;
  candidate_id: number;
}
export const UPDATER_UNAVAILABLE =
  "Installation is unavailable: signed-fixture acceptance and installed-app lifecycle validation are pending.";
const UpdaterContext = createContext<UseUpdaterReturn | null>(null);

function preparationError(error: unknown): string {
  // Native returns fixed codes. Never display raw IPC/plugin/network errors.
  const messages: Record<string, string> = {
    updater_feed_unavailable:
      "The signed update feed is unavailable for this channel.",
    updater_feed_invalid: "The signed update feed is invalid.",
    updater_transport_failed: "Could not fetch signed update data.",
    updater_platform_unavailable:
      "The signed update feed has no candidate for this platform.",
    updater_configuration_invalid: "Signed update configuration is invalid.",
    updater_signature_failed: "Signed update signature verification failed.",
    updater_timeout: "Signed update preparation timed out.",
    updater_cancelled: "Signed update preparation was cancelled.",
    updater_payload_too_large:
      "The signed update exceeds the download size limit.",
  };
  const message =
    typeof error === "string" && Object.hasOwn(messages, error)
      ? messages[error]
      : "Signed update preparation failed.";
  return `${message} Nothing installed.`;
}

/** One shell-owned controller shared by Settings and the banner. No automatic
 * network polling, install, or restart. Public release discovery is not trust. */
function useUpdaterController(): UseUpdaterReturn {
  const desktop =
    typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
  const [dismissed, setDismissed] = useState(false);
  const [signedState, setSignedState] = useState("Not prepared");
  const signedEpoch = useRef(0);
  const preparing = useRef<number | null>(null);
  const cancelling = useRef(false);
  const installing = useRef(false);
  const [signedBusy, setSignedBusy] = useState(false);
  const candidateRef = useRef<SignedCandidate | null>(null);
  const [candidate, setCandidate] = useState<SignedCandidate | null>(null);
  const forgetCandidate = () => {
    candidateRef.current = null;
    setCandidate(null);
  };
  const prepareSignedUpdate = async () => {
    if (
      !desktop ||
      installing.current ||
      cancelling.current ||
      preparing.current !== null
    )
      return;
    forgetCandidate();
    const epoch = ++signedEpoch.current;
    preparing.current = epoch;
    setSignedBusy(true);
    setSignedState(
      "Downloading and verifying signature; backend remains running…",
    );
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const result = await invoke<{
        version: string | null;
        state: string;
        install_enabled: boolean;
        candidate_id: number;
      }>("updater_prepare");
      if (epoch !== signedEpoch.current) return;
      if (
        result.state === "verified" &&
        result.install_enabled === true &&
        typeof result.version === "string" &&
        result.version.length > 0 &&
        Number.isSafeInteger(result.candidate_id) &&
        result.candidate_id > 0
      ) {
        const prepared = {
          version: result.version,
          candidate_id: result.candidate_id,
        };
        candidateRef.current = prepared;
        setCandidate(prepared);
      }
      setSignedState(
        result.state === "verified"
          ? `Signature verified for ${result.version}. ${result.install_enabled === true ? "Prepared; explicit confirmation is required. Nothing installed." : "Installation awaits signed-fixture acceptance; nothing installed."}`
          : "No newer signed update on this channel.",
      );
    } catch (error) {
      if (epoch === signedEpoch.current)
        setSignedState(preparationError(error));
    } finally {
      if (preparing.current === epoch) {
        preparing.current = null;
        setSignedBusy(cancelling.current);
      }
    }
  };
  const cancelSignedUpdate = async () => {
    if (!desktop || installing.current || cancelling.current) return;
    cancelling.current = true;
    forgetCandidate();
    const epoch = ++signedEpoch.current;
    // Cancellation and the outstanding prepare each retain admission until
    // acknowledged. Either IPC may settle first; neither permits a new prepare.
    setSignedBusy(true);
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("updater_cancel");
      if (epoch !== signedEpoch.current) return;
      setSignedState(
        "Cancelled. Candidate discarded; backend and files unchanged.",
      );
    } catch {
      if (epoch !== signedEpoch.current) return;
      setSignedState(
        "Cancellation could not be confirmed. Candidate cannot be installed from this controller.",
      );
    } finally {
      cancelling.current = false;
      setSignedBusy(preparing.current !== null);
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
  const canInstall =
    desktop &&
    native.data?.available === true &&
    candidate !== null &&
    !signedBusy;
  // ConfirmPopover captures this render's candidate. A stale confirmation must
  // never authorize a newer preparation, even before React renders a busy state.
  const downloadAndInstall = async () => {
    if (installing.current) return;
    if (!canInstall || !candidate || candidateRef.current !== candidate) {
      setAttemptedInstall(true);
      return;
    }
    installing.current = true;
    ++signedEpoch.current;
    forgetCandidate();
    setSignedBusy(true);
    setSignedState(
      "Installing verified candidate through native maintenance; do not quit ATC…",
    );
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("updater_install_confirmed", {
        confirmed: true,
        candidateId: candidate.candidate_id,
      });
      setSignedState(
        "Waiting for native relaunch into the verified update. Agents remain paused. This window cannot confirm the new app is ready.",
      );
    } catch {
      // IPC failure may follow mutation. Do not promise unchanged files, retry,
      // relaunch, or replace the authoritative native recovery decision.
      setSignedState(
        "Installation did not complete or could not be confirmed. Check native recovery status before another attempt; agents will not resume automatically.",
      );
      // Only a rejected transaction returns control to this old controller.
      // Successful native handoff exits this shell; IPC resolution is not an
      // installed-version/readiness receipt and must not reopen its controls.
      installing.current = false;
      setSignedBusy(false);
    }
  };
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
    if (
      !desktop ||
      installing.current ||
      cancelling.current ||
      preparing.current !== null ||
      native.isFetching ||
      releases.isFetching
    )
      return;
    if (!native.data) {
      const result = await native.refetch();
      if (!result.data) return;
    }
    // Signed preparation is authoritative for Settings and works independently
    // of public GitHub release discovery (including isolated test feeds).
    await Promise.all([prepareSignedUpdate(), releases.refetch()]);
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
    // Public GitHub metadata never grants candidate custody or admission.
    canInstall,
    signedCandidateId: candidate?.candidate_id ?? null,
    signedVersion: candidate?.version ?? null,
    installBlocker:
      native.data?.available === true
        ? signedBusy
          ? "A signed update operation is in progress."
          : candidate
            ? `Signature verified for ${candidate.version}; confirm to install.`
            : "Prepare and verify a signed candidate before installation."
        : UPDATER_UNAVAILABLE,
    checkForUpdates,
    downloadAndInstall,
    signedState,
    signedBusy,
    signedInstalling: installing.current,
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
