import ConfirmPopover from "./ConfirmPopover";

interface Props {
  canInstall: boolean;
  blocker: string;
  onInstall: () => void;
}
/** Shared confirmation boundary. Disabled builds never offer an actionable install. */
export default function InstallUpdateButton({
  canInstall,
  blocker,
  onInstall,
}: Props) {
  if (!canInstall)
    return (
      <button
        className="btn"
        disabled
        title={blocker}
        aria-label="Download and install"
      >
        Download and install
      </button>
    );
  return (
    <ConfirmPopover
      message="Install the prepared, signature-verified update? Save your work first. Native maintenance must admit the update; active or unknown work blocks installation. Agents remain paused. This does not automatically restart the app shell."
      confirmLabel="Install verified update"
      onConfirm={onInstall}
    >
      <button className="btn">Download and install</button>
    </ConfirmPopover>
  );
}
