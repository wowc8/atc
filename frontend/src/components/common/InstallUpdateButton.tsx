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
      message="Download and install this update, then restart ATC? Save your work first. Active work must finish before installation."
      confirmLabel="Install and restart"
      onConfirm={onInstall}
    >
      <button className="btn">Download and install</button>
    </ConfirmPopover>
  );
}
