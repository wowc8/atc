import { useIsMutating, useQuery } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { RetainedSourceRecovery } from "./RetainedSourceRecovery";
import { FreshSourceRecovery } from "./FreshSourceRecovery";

export const recoveryStatusKey = ["native-recovery-transaction"] as const;
export const recoveryActivationKey = ["native-recovery-activation"] as const;

interface RecoveryStatus {
  state: string;
  recovery_required: boolean;
  activation_allowed: false;
  auto_resume: false;
  reason: string;
}

export async function readRecoveryStatus(): Promise<RecoveryStatus> {
  const status = await invoke<RecoveryStatus>("recovery_transaction_status");
  if (
    !status ||
    typeof status.state !== "string" ||
    typeof status.recovery_required !== "boolean" ||
    status.activation_allowed !== false ||
    status.auto_resume !== false ||
    typeof status.reason !== "string"
  )
    throw new Error(
      "Unverified native recovery status; activation remains blocked.",
    );
  return status;
}

/** Read-only native reconciliation; never retries a mutation or adopts a process. */
export function RecoveryTransactionStatus() {
  const activating = useIsMutating({ mutationKey: recoveryActivationKey }) > 0;
  const status = useQuery({
    queryKey: recoveryStatusKey,
    queryFn: readRecoveryStatus,
    enabled: isTauri(),
    retry: false,
    refetchOnWindowFocus: true,
  });
  if (!isTauri()) return null;
  return (
    <section aria-label="Native recovery status">
      <p
        role={
          !activating &&
          !status.isFetching &&
          (status.error || status.data?.recovery_required)
            ? "alert"
            : "status"
        }
      >
        {activating
          ? "Activation in progress; native recovery status is not current. Reconnecting…"
          : status.isPending || status.isFetching
            ? "Checking native recovery custody…"
            : status.error
              ? String(status.error)
              : status.data?.reason}
      </p>
      <p>
        Do not remove transaction files or resume agents to bypass recovery. No
        automatic restore or agent resume is performed.
      </p>
      <button
        disabled={activating || status.isFetching}
        onClick={() => void status.refetch()}
      >
        Refresh recovery status
      </button>
      <RetainedSourceRecovery
        available={
          !activating &&
          !status.error &&
          !status.isFetching &&
          status.data?.state === "recovery_required"
        }
      />
      <FreshSourceRecovery
        available={
          !activating &&
          !status.error &&
          !status.isFetching &&
          status.data?.state === "custody_unavailable"
        }
      />
    </section>
  );
}
