import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";

export async function openRecoveryInventory(home: string, confirmed: boolean) {
  const inventory = await invoke<{
    activation_allowed: false;
    schema: string;
    tables: Record<string, unknown>;
    projects: unknown[];
    context: unknown[];
  }>("recovery_review_open", { home, confirmed });
  if (
    !inventory ||
    inventory.activation_allowed !== false ||
    inventory.schema !== "supported_exact_schema" ||
    !Array.isArray(inventory.projects) ||
    !Array.isArray(inventory.context)
  )
    throw new Error("Invalid restricted inventory");
  return inventory;
}

export function RecoveryActivation({ home }: { home: string }) {
  // Read-only IPC/preservation accepted in feedback-restore-webview-latest.md.
  // This enables inventory review only, never restore activation or agent resume.
  return <RecoveryReviewControls home={home} accepted={true} />;
}

export function RecoveryReviewControls({
  home,
  accepted,
}: {
  home: string;
  accepted: boolean;
}) {
  const [confirmedHome, setConfirmedHome] = useState<string | null>(null);
  const confirmed = confirmedHome === home;
  const [openedHome, setOpenedHome] = useState<string | null>(null);
  const [closedHome, setClosedHome] = useState<string | null>(null);
  const open = useMutation({
    mutationFn: (request: { home: string; confirmed: boolean }) =>
      openRecoveryInventory(request.home, request.confirmed),
    onSuccess: (_inventory, request) => setOpenedHome(request.home),
  });
  const close = useMutation({
    mutationFn: () => invoke<void>("recovery_review_close"),
    onSuccess: () => {
      setClosedHome(openedHome);
      setOpenedHome(null);
      open.reset();
    },
  });
  const busy = open.isPending || close.isPending;
  return (
    <section aria-label="Recovery activation">
      <p>
        Open this separate home in restricted review only. Current agents remain
        in the source installation; restored agents never resume.
      </p>
      <label>
        <input
          type="checkbox"
          checked={confirmed}
          disabled={busy || openedHome !== null}
          onChange={(e) => setConfirmedHome(e.target.checked ? home : null)}
        />
        I confirm opening {home} for read-only recovery review.
      </label>
      <button
        disabled={
          !isTauri() || !accepted || !confirmed || busy || openedHome !== null
        }
        onClick={() => {
          close.reset();
          open.mutate({ home, confirmed });
        }}
      >
        {closedHome === home
          ? "Reopen restricted recovery review"
          : "Open restricted recovery review"}
      </button>
      {openedHome && (
        <button disabled={busy} onClick={() => close.mutate()}>
          Close restricted recovery review
        </button>
      )}
      <p role="status">
        {!accepted
          ? "Packaged review activation is gated pending native sidecar acceptance."
          : openedHome
            ? `Restricted review open: ${openedHome}`
            : "Restricted review closed."}
        The prepared home and persistent review marker are preserved.
      </p>
      {open.error && <p role="alert">{String(open.error)}</p>}
      {close.error && <p role="alert">{String(close.error)}</p>}
      {openedHome && open.data && (
        <details open>
          <summary>Recovery inventory</summary>
          <pre>{JSON.stringify(open.data, null, 2)}</pre>
        </details>
      )}
      <a
        href="https://github.com/wowc8/atc/blob/sol/restore-activation/docs/design_logs/031-settings-review-home-preparation.md"
        target="_blank"
        rel="noreferrer"
      >
        Recovery guide
      </a>
    </section>
  );
}
