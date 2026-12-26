import { useUpdater } from "../../hooks/useUpdater";

export function UpdatePanel() {
  const updater = useUpdater();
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
      <p role="status">{updater.error}</p>
      <button
        className="btn"
        disabled={updater.status === "checking"}
        onClick={() => void updater.checkForUpdates()}
      >
        {updater.status === "checking"
          ? "Checking availability…"
          : "Check update availability"}
      </button>
      <button
        className="btn"
        disabled
        title="Signed update delivery is not configured"
      >
        Download and install
      </button>
      <p>No updates will be installed and ATC will not restart.</p>
    </section>
  );
}
