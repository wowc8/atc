import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";

interface Selection {
  state: string;
  home: string;
  agents_paused: boolean;
  auto_resume: boolean;
  restart_required: boolean;
}

/** New data-only home, never an attempt to regain custody of an unknown process. */
export function FreshSourceRecovery({ available }: { available: boolean }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState("");
  const [store, setStore] = useState("");
  const configuring = useRef(false);
  const configure = useMutation({
    retry: false,
    mutationFn: async () => {
      if (configuring.current)
        throw new Error("Do not retry uncertain configuration");
      configuring.current = true;
      const saved = await invoke<string>(
        "recovery_fresh_store_configure_confirmed",
        { store, confirmed: true },
      );
      if (saved !== store) throw new Error("Store configuration not verified");
      return saved;
    },
  });
  const [operation, setOperation] = useState("");
  const [transaction, setTransaction] = useState("");
  const [consent, setConsent] = useState(false);
  const [launchConsent, setLaunchConsent] = useState(false);
  const attempted = useRef(false);
  const launched = useRef(false);
  const prepare = useMutation({
    mutationKey: ["native-recovery-activation"],
    retry: false,
    onMutate: async () => {
      await client.cancelQueries({ queryKey: ["native-recovery-transaction"] });
      await client.invalidateQueries({
        queryKey: ["native-recovery-transaction"],
        refetchType: "none",
      });
    },
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["native-recovery-transaction"] }),
    mutationFn: async () => {
      if (!consent || attempted.current)
        throw new Error("Fresh consent and offline custody checks required");
      attempted.current = true;
      const result = await invoke<Selection>(
        "recovery_fresh_prepare_confirmed",
        {
          source,
          operation,
          transaction,
          confirmed: true,
        },
      );
      if (
        result?.state !== "fresh_home_selected" ||
        typeof result.home !== "string" ||
        result.agents_paused !== true ||
        result.auto_resume !== false ||
        result.restart_required !== true
      )
        throw new Error(
          "Unverified fresh-home selection; do not retry or remove blockers",
        );
      return result;
    },
  });
  const launch = useMutation({
    retry: false,
    mutationFn: async () => {
      if (!prepare.data || !launchConsent || launched.current)
        throw new Error("Explicit relaunch consent required");
      launched.current = true;
      await invoke("recovery_fresh_launch_confirmed", { confirmed: true });
    },
  });
  return (
    <section aria-label="Fresh paused home recovery">
      <h4>Recover a separate paused home</h4>
      <p>
        This copies only the preserved pre-restore database into a new private
        home. Destination changes, settings and executable payloads are not
        copied. Original homes and their recovery blockers remain untouched. No
        agents resume.
      </p>
      <p>
        Available only with both original backend leases exclusive and no
        session/helper rows in the originals or checkpoint. Historical
        disconnected/error rows do not prove process exit and are refused. This
        is not full non-empty-runtime crash recovery. The private desktop store
        must not overlap either original home. For a legacy source rooted at
        your entire user home, select an existing private, canonical directory
        outside both originals on durable storage below. Saving explicitly
        writes a launch preference in desktop app-data (inside your user home),
        not backend config or original recovery markers. Finder launches reuse
        it without ATC_FRESH_RECOVERY_STORE. The store must be empty; existing
        selections are not adopted or migrated. Missing media or changed
        identity blocks startup, never falls back. Preparation still rejects
        overlapping original homes and requires separate consent.
      </p>
      {!open && (
        <button disabled={!available} onClick={() => setOpen(true)}>
          Recover into a fresh paused home
        </button>
      )}
      {open && (
        <>
          <fieldset
            disabled={
              !available ||
              attempted.current ||
              prepare.isPending ||
              configure.isPending ||
              !!configure.error
            }
          >
            <label>
              Durable recovery store
              <input
                value={store}
                onChange={(e) => setStore(e.target.value)}
                disabled={configuring.current}
              />
            </label>
            <button
              disabled={
                !store.startsWith("/") ||
                configuring.current ||
                configure.isPending
              }
              onClick={() => configure.mutate()}
            >
              Save durable store for future launches
            </button>
            {configure.data && (
              <p role="status">
                Saved durable store: {configure.data}. No recovery or relaunch
                performed.
              </p>
            )}
            {configure.error && (
              <p role="alert">
                {String(configure.error)} Configuration uncertain; do not retry
                or remove recovery files.
              </p>
            )}
            <label>
              Preserved source home
              <input
                value={source}
                onChange={(e) => setSource(e.target.value)}
              />
            </label>
            <label>
              Fresh recovery operation ID
              <input
                value={operation}
                onChange={(e) => setOperation(e.target.value)}
              />
            </label>
            <label>
              Fresh recovery transaction ID
              <input
                value={transaction}
                onChange={(e) => setTransaction(e.target.value)}
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={consent}
                onChange={(e) => setConsent(e.target.checked)}
              />
              I consent to discard destination changes from the new copy and
              select a separate paused home. Keep all original homes and
              blockers.
            </label>
            <button
              disabled={
                !consent ||
                !source.startsWith("/") ||
                !operation ||
                !transaction
              }
              onClick={() => prepare.mutate()}
            >
              Prepare and select fresh paused home
            </button>
            <button
              onClick={() => {
                setOpen(false);
                setConsent(false);
              }}
            >
              Cancel fresh recovery
            </button>
          </fieldset>
          {prepare.isPending && (
            <p role="status">
              Checking exclusive leases and preserved checkpoint… Do not close
              this desktop.
            </p>
          )}
          {prepare.error && (
            <p role="alert">
              {String(prepare.error)} Recovery may be incomplete. Do not retry
              or remove blockers. Live or uncertain process authority cannot be
              recovered here.
            </p>
          )}
          {prepare.data && (
            <div>
              <p role="status">
                Fresh home selected: {prepare.data.home}. Agents remain paused.
                The old homes were not repaired. Relaunch is required.
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={launchConsent}
                  disabled={launched.current}
                  onChange={(e) => setLaunchConsent(e.target.checked)}
                />
                I consent to relaunch this desktop into the selected fresh
                paused home.
              </label>
              <button
                disabled={
                  !launchConsent || launched.current || launch.isPending
                }
                onClick={() => launch.mutate()}
              >
                Relaunch into fresh paused home
              </button>
              {launch.error && (
                <p role="alert">
                  {String(launch.error)} Launch not verified. Do not remove
                  selection or recovery files.
                </p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
