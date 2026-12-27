import { useQuery } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { RetainedSourceRecovery } from "./RetainedSourceRecovery";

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
  const status = useQuery({
    queryKey: ["native-recovery-transaction"],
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
          status.error || status.data?.recovery_required ? "alert" : "status"
        }
      >
        {status.isPending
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
        disabled={status.isFetching}
        onClick={() => void status.refetch()}
      >
        Refresh recovery status
      </button>
      <RetainedSourceRecovery
        available={
          !status.error &&
          !status.isFetching &&
          status.data?.state === "recovery_required"
        }
      />
    </section>
  );
}
