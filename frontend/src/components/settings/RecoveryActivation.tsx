import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";

export function RecoveryActivation({ home }: { home: string }) {
  const [confirmed, setConfirmed] = useState(false);
  const open = useMutation({
    mutationFn: async () => {
      const result = await invoke<string>("recovery_review_open", {
        home,
        confirmed,
      });
      const inventory = JSON.parse(result);
      if (inventory.activation_allowed !== false)
        throw new Error("Invalid restricted inventory");
      return inventory;
    },
  });
  // Source command is implemented; packaged descriptor inheritance/trust remains unaccepted.
  const accepted = false;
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
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        I confirm opening {home} for read-only recovery review.
      </label>
      <button
        disabled={!isTauri() || !accepted || !confirmed || open.isPending}
        onClick={() => open.mutate()}
      >
        Open restricted recovery review
      </button>
      <p role="status">
        Packaged review activation is gated pending native sidecar acceptance.
        The prepared home and persistent review marker are preserved.
      </p>
      {open.error && <p role="alert">{String(open.error)}</p>}
      {open.data && (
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
