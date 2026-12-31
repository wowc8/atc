import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";

/** Exact retained-owner continuation, never crash-time process adoption. */
export function RetainedSourceRecovery({ available }: { available: boolean }) {
  const [operation, setOperation] = useState("");
  const [transaction, setTransaction] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const attempted = useRef(false);
  const recovery = useMutation({
    retry: false,
    mutationFn: async () => {
      if (!available || !confirmed || attempted.current)
        throw new Error("Retained custody and explicit consent required");
      attempted.current = true;
      const result = await invoke<{
        state: string;
        agents_paused: boolean;
        auto_resume: boolean;
      }>("recovery_source_rollback_confirmed", {
        operation,
        transaction,
        confirmed: true,
      });
      if (
        result?.state !== "source_rollback_committed" ||
        result.agents_paused !== true ||
        result.auto_resume !== false
      )
        throw new Error("Unverified rollback acknowledgement");
      return result;
    },
  });
  return (
    <section aria-label="Retained source recovery">
      <h4>Return to preserved source</h4>
      <p>
        Only an uncommitted restore still owned by this desktop process can be
        rolled back here. This stops the exact retained destination and restarts
        the preserved source with agents paused. Enter the operation and
        transaction IDs from the activation reservation. These IDs are not
        process ownership authority.
      </p>
      {!available && (
        <p>
          Retained recovery custody is unavailable or unverified. Recovery after
          a desktop crash, selected-home transfer, or lost activation
          acknowledgement requires further reconciliation; do not remove
          blockers or adopt processes from files.
        </p>
      )}
      {available && (
        <fieldset
          disabled={!available || attempted.current || recovery.isPending}
        >
          <label>
            Recovery operation ID
            <input
              value={operation}
              onChange={(e) => setOperation(e.target.value)}
            />
          </label>
          <label>
            Recovery transaction ID
            <input
              value={transaction}
              onChange={(e) => setTransaction(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />
            I consent to stop the retained candidate and return to the preserved
            source with agents paused.
          </label>
          <button
            disabled={!confirmed || !operation || !transaction}
            onClick={() => recovery.mutate()}
          >
            Return to source with agents paused
          </button>
        </fieldset>
      )}
      {recovery.isPending && (
        <p role="status">
          Reconciling retained source custody… Keep this desktop open.
        </p>
      )}
      {recovery.data && (
        <p role="status">
          Source rollback committed. Agents remain paused. Reconnect to the
          backend before continuing.
        </p>
      )}
      {recovery.error && (
        <p role="alert">
          {String(recovery.error)} Recovery may be incomplete or already
          admitted. Do not retry, restart agents, or remove transaction files.
        </p>
      )}
    </section>
  );
}
