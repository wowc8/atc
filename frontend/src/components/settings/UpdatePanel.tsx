import { useUpdater } from "../../hooks/useUpdater";
import InstallUpdateButton from "../common/InstallUpdateButton";

export function UpdatePanel() {
  const updater = useUpdater();
  const busy =
    updater.status === "checking" || updater.status === "downloading";
  return (
    <section
      className="panel settings-pane__section"
      aria-label="Application updates"
    >
      <h3>Application Updates</h3>
      {updater.version && (
        <p>
          Installed: {updater.version} ({updater.channel})
        </p>
      )}
      <p role="status">
        {updater.signedVersion
          ? `Signature verified update available: ${updater.signedVersion}`
          : (updater.error ??
            (busy
              ? "Checking and verifying updates…"
              : updater.updateInfo
                ? `New version available: ${updater.updateInfo.version}`
                : updater.status === "idle"
                  ? "You’re up to date on your release channel."
                  : "Check GitHub for a newer release."))}
      </p>
      <button
        className="btn"
        disabled={busy || updater.signedBusy}
        onClick={() => void updater.checkForUpdates()}
      >
        {busy ? "Checking…" : "Check for updates"}
      </button>
      <InstallUpdateButton
        key={updater.signedCandidateId ?? "unprepared"}
        canInstall={updater.canInstall}
        blocker={updater.installBlocker}
        onInstall={() => void updater.downloadAndInstall()}
      />
      <p>{updater.installBlocker}</p>
      <button
        className="btn"
        disabled={!updater.version || updater.signedBusy}
        onClick={() => void updater.prepareSignedUpdate()}
      >
        Prepare signed update (no install)
      </button>
      <button
        className="btn"
        disabled={!updater.version || updater.signedInstalling}
        onClick={() => void updater.cancelSignedUpdate()}
      >
        Discard signed candidate
      </button>
      <p aria-live="polite">{updater.signedState}</p>
      <p>
        Installation requires your confirmation and relaunches ATC. Agents
        remain paused.
      </p>
    </section>
  );
}
