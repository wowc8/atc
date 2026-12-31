import { useMutation, useQuery } from "@tanstack/react-query";
import { invoke, isTauri } from "@tauri-apps/api/core";

interface QuitStatus {
  choice_required: boolean;
  busy: boolean;
  error: string | null;
}

/** Menu Quit remains cancelled until the user explicitly chooses to leave work. */
export function OrdinaryQuit() {
  const status = useQuery({
    queryKey: ["ordinary-quit"],
    queryFn: () => invoke<QuitStatus>("ordinary_quit_status"),
    enabled: isTauri(),
    retry: false,
    refetchInterval: 500,
  });
  const decision = useMutation({
    mutationFn: (choice: string) =>
      invoke("ordinary_quit_decide", { decision: choice }),
    onSuccess: () => void status.refetch(),
  });
  if (!isTauri() || !status.data || (!status.data.error && !status.data.busy))
    return null;
  const disabled = decision.isPending || status.data.busy;
  return (
    <section
      aria-label="Quit ATC"
      style={{
        position: "fixed",
        zIndex: 10000,
        bottom: 16,
        left: 16,
        maxWidth: 520,
        padding: 20,
        background: "#1f2937",
        color: "white",
        border: "1px solid #9ca3af",
      }}
    >
      {status.data.choice_required ? (
        <>
          <p role="alert">
            Provider work may still be running. History does not prove it
            stopped.
          </p>
          <p>
            Quitting closes ATC monitoring, terminal connections and backend
            resources. ATC will not stop agents or their commands. Work may
            continue using resources without ATC monitoring; continued execution
            and reconnection are not guaranteed. To stop work, keep ATC open and
            stop it separately before retrying Quit.
          </p>
          <button
            autoFocus
            disabled={disabled}
            onClick={() => decision.mutate("cancel")}
          >
            Keep ATC open
          </button>{" "}
          <button
            disabled={disabled}
            onClick={() => decision.mutate("leave_work_running")}
          >
            Quit and leave work running
          </button>
        </>
      ) : (
        <>
          <p role="status">
            {status.data.busy
              ? "Waiting for ATC resources to close…"
              : `Quit did not complete: ${status.data.error}`}
          </p>
          {!status.data.busy && (
            <>
              <p>
                No agent stop or maintenance transfer has been confirmed. A
                failed shutdown may leave ATC unavailable; retry checks the
                retained owner.
              </p>
              <button
                disabled={disabled}
                onClick={() => decision.mutate("retry")}
              >
                Retry Quit
              </button>
            </>
          )}
        </>
      )}
      {decision.error && <p role="alert">{String(decision.error)}</p>}
    </section>
  );
}
