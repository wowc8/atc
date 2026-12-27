import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { api } from "../../utils/api";
import {
  recoveryActivationKey,
  recoveryStatusKey,
} from "./RecoveryTransactionStatus";

interface ActivationDocument {
  version: 1;
  destination: string;
  identity: { instance_id: string; generation: string; mode: "review" };
  archive_sha256: string;
  mapping_approval_sha256: string;
  consent_sha256: string;
  projects: {
    project_id: string;
    action: string;
    destination: string | null;
  }[];
  chosen_local_roots: string[];
  agents_paused: true;
  auto_resume: false;
  runtime_enabled: false;
}
interface Props {
  operation: string;
  home: string;
  identity: ActivationDocument["identity"];
  archiveSha256: string;
  mappingApprovalSha256: string;
  onBusy: (busy: boolean) => void;
}
const digest = (value: unknown) =>
  typeof value === "string" && /^[0-9a-f]{64}$/.test(value);

export function RestoreActivation(props: Props) {
  const queryClient = useQueryClient();
  const [confirmed, setConfirmed] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const [transaction, setTransaction] = useState<string | null>(null);
  const attempted = useRef(false);
  const plan = useMutation({
    retry: false,
    mutationFn: async () => {
      const value = await api.post<ActivationDocument>(
        "/backup/recovery/activation/plan",
        { operation_id: props.operation },
      );
      if (
        value?.version !== 1 ||
        value.destination !== props.home ||
        value.identity?.instance_id !== props.identity.instance_id ||
        value.identity?.generation !== props.identity.generation ||
        value.identity.mode !== "review" ||
        value.archive_sha256 !== props.archiveSha256 ||
        value.mapping_approval_sha256 !== props.mappingApprovalSha256 ||
        !digest(value.consent_sha256) ||
        value.agents_paused !== true ||
        value.auto_resume !== false ||
        value.runtime_enabled !== false ||
        !Array.isArray(value.projects) ||
        !value.projects.every(
          (p) =>
            p &&
            typeof p.project_id === "string" &&
            ((p.action === "detach" && p.destination === null) ||
              (p.action === "map" &&
                typeof p.destination === "string" &&
                p.destination.startsWith("/"))),
        ) ||
        !Array.isArray(value.chosen_local_roots) ||
        !value.chosen_local_roots.every(
          (root) => typeof root === "string" && root.startsWith("/"),
        )
      ) {
        throw new Error(
          "Unverified activation plan; no activation was requested",
        );
      }
      return value;
    },
  });
  const activate = useMutation({
    mutationKey: recoveryActivationKey,
    retry: false,
    onMutate: async () => {
      // A pre-handoff read must not become the post-handoff status.
      await queryClient.cancelQueries({ queryKey: recoveryStatusKey });
      await queryClient.invalidateQueries({
        queryKey: recoveryStatusKey,
        refetchType: "none",
      });
    },
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: recoveryStatusKey }),
    mutationFn: async () => {
      if (!confirmed || !plan.data || attempted.current)
        throw new Error("Fresh explicit consent required");
      attempted.current = true;
      props.onBusy(true);
      try {
        const prepared = await api.post<{
          version: number;
          state: string;
          transaction_id: string;
          document: ActivationDocument;
          agents_paused: boolean;
          runtime_enabled: boolean;
        }>("/backup/recovery/activation/prepare", {
          operation_id: props.operation,
          document: plan.data,
          confirmed: true,
        });
        if (
          prepared?.version !== 1 ||
          prepared.state !== "activation_prepared" ||
          !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(
            prepared.transaction_id,
          ) ||
          prepared.document?.consent_sha256 !== plan.data.consent_sha256 ||
          prepared.document.destination !== props.home ||
          prepared.agents_paused !== true ||
          prepared.runtime_enabled !== false
        ) {
          throw new Error("Unverified activation reservation");
        }
        setTransaction(prepared.transaction_id);
        const result = await invoke<{
          state: string;
          home: string;
          agents_paused: boolean;
          auto_resume: boolean;
          native_generation: number;
        }>("recovery_activate_confirmed", {
          operation: props.operation,
          transaction: prepared.transaction_id,
          confirmed: true,
        });
        if (
          result?.state !== "destination_activated" ||
          result.home === props.home ||
          typeof result.home !== "string" ||
          !result.home.startsWith("/") ||
          result.agents_paused !== true ||
          result.auto_resume !== false ||
          !Number.isSafeInteger(result.native_generation)
        ) {
          throw new Error("Unverified activation acknowledgement");
        }
        return result;
      } finally {
        props.onBusy(false);
      }
    },
  });
  if (!isTauri())
    return (
      <p>
        Activation requires the ATC desktop native owner. No reservation has
        been made.
      </p>
    );
  if (cancelled)
    return (
      <p>
        Activation cancelled before reservation. The review home is unchanged.
      </p>
    );
  return (
    <section aria-label="Activate restored home">
      <h4>Activate restored home</h4>
      {transaction && (
        <p>
          Recovery binding — operation: <code>{props.operation}</code>;
          transaction: <code>{transaction}</code>. Preserve these IDs if
          acknowledgement is lost.
        </p>
      )}
      <p>
        Close any restricted review first. Activation stops the current backend
        and selects a separate restored normal home. Agents remain paused; no
        sessions resume automatically.
      </p>
      {!plan.data && (
        <button
          className="btn"
          disabled={plan.isPending || plan.isError}
          onClick={() => plan.mutate()}
        >
          Review activation
        </button>
      )}
      {plan.data && (
        <>
          <p>
            Reviewed artifact: <code>{plan.data.archive_sha256}</code>
          </p>
          <p>
            Staged home: <code>{plan.data.destination}</code>
          </p>
          <ul>
            {plan.data.projects.map((p) => (
              <li key={p.project_id}>
                {p.project_id}: {p.action} {p.destination}
              </li>
            ))}
          </ul>
          <p>
            Approved roots:{" "}
            {plan.data.chosen_local_roots.join(", ") || "None (all detached)"}
          </p>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              disabled={attempted.current}
              onChange={(e) => setConfirmed(e.target.checked)}
            />
            I consent to stop the current backend and activate this exact
            restored mapping with agents paused.
          </label>
          <button
            className="btn"
            disabled={!confirmed || attempted.current || activate.isPending}
            onClick={() => activate.mutate()}
          >
            Activate with agents paused
          </button>
        </>
      )}
      {!attempted.current && (
        <button
          className="btn"
          onClick={() => {
            setConfirmed(false);
            setCancelled(true);
          }}
        >
          Cancel activation
        </button>
      )}
      {activate.isPending && (
        <p role="status">
          Activating… Keep the app open. Do not retry this transaction.
        </p>
      )}
      {activate.data && (
        <p role="status">
          Restored home active: {activate.data.home}. Agents remain paused.
          Reconnect to the backend before continuing.
        </p>
      )}
      {(plan.error || activate.error) && (
        <p role="alert">
          {(plan.error || activate.error)!.message}
          {attempted.current
            ? " Activation may be incomplete or already admitted. Do not retry or remove safety markers; use native recovery status."
            : ""}
        </p>
      )}
    </section>
  );
}
