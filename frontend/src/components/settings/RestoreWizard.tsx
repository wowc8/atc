import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../utils/api";
import { validateInventory, type Inventory } from "./RestoreInventory";
import { RecoveryActivation } from "./RecoveryActivation";
import { RestoreActivation } from "./RestoreActivation";
import { RecoveryTransactionStatus } from "./RecoveryTransactionStatus";
import "./RestoreWizard.css";

interface Plan {
  version: 1;
  state: "staging_plan";
  destination: string;
  activation_allowed: false;
  document: {
    version: 1;
    request: {
      projects: Record<string, string | null>;
      roots: string[];
      root_mappings: string[][];
    };
    approval: {
      approval_sha256: string;
      artifact: { archive_sha256: string; database_sha256: string };
      plan: {
        activation_allowed: false;
        projects: {
          project_id: string;
          action: string;
          destination: string | null;
        }[];
        contexts: {
          reference: { record_id: string };
          status: string;
          destination: string | null;
        }[];
      };
    };
  };
}
interface StageResult {
  version: 1;
  home: string;
  state: "paused_review";
  activation_allowed: false;
  identity: { instance_id: string; generation: string; mode: "review" };
  project_count: number;
}

const text = (value: unknown): value is string =>
  typeof value === "string" &&
  value.length > 0 &&
  [...value].every((character) => character.charCodeAt(0) >= 32);
const hash = (value: unknown): value is string =>
  typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const uuid = (value: unknown): value is string =>
  typeof value === "string" &&
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(
    value,
  );

export function validatePlan(
  value: unknown,
  inventory: Inventory,
  request: Plan["document"]["request"],
): Plan {
  const result = value as Plan | null;
  const document = result?.document;
  const approval = document?.approval;
  const projects = approval?.plan?.projects;
  const contexts = approval?.plan?.contexts;
  if (
    result?.version !== 1 ||
    result.state !== "staging_plan" ||
    result.activation_allowed !== false ||
    !text(result.destination) ||
    !result.destination.startsWith("/") ||
    document?.version !== 1 ||
    approval?.plan?.activation_allowed !== false ||
    approval.artifact?.archive_sha256 !== inventory.archive_sha256 ||
    approval.artifact?.database_sha256 !== inventory.database_sha256 ||
    !hash(approval.approval_sha256) ||
    !document.request?.projects ||
    Object.keys(document.request.projects).length !==
      Object.keys(request.projects).length ||
    !Object.entries(request.projects).every(
      ([id, path]) =>
        Object.hasOwn(document.request.projects, id) &&
        document.request.projects[id] === path,
    ) ||
    JSON.stringify(document.request.roots) !== JSON.stringify(request.roots) ||
    JSON.stringify(document.request.root_mappings) !==
      JSON.stringify(request.root_mappings) ||
    !Array.isArray(projects) ||
    projects.length !== inventory.projects.length ||
    !projects.every(
      (p) =>
        p &&
        text(p.project_id) &&
        Object.hasOwn(request.projects, p.project_id) &&
        p.destination === request.projects[p.project_id] &&
        p.action === (p.destination === null ? "detach" : "map"),
    ) ||
    new Set(projects.map((p) => p.project_id)).size !== projects.length ||
    !Array.isArray(contexts) ||
    contexts.length !== inventory.context_count ||
    !contexts.every(
      (c) =>
        c &&
        text(c.reference?.record_id) &&
        text(c.status) &&
        (c.destination === null || text(c.destination)),
    )
  )
    throw new Error("Unsupported restore plan response");
  return result;
}

export function validateStage(value: unknown, plan: Plan): StageResult {
  const result = value as StageResult | null;
  if (
    result?.version !== 1 ||
    result.state !== "paused_review" ||
    result.activation_allowed !== false ||
    result.home !== plan.destination ||
    result.identity?.mode !== "review" ||
    !uuid(result.identity.instance_id) ||
    !uuid(result.identity.generation) ||
    !Number.isSafeInteger(result.project_count) ||
    result.project_count !== plan.document.approval.plan.projects.length
  )
    throw new Error(
      "Unverified staging response; inspect the destination offline",
    );
  return result;
}

/** Frozen inputs after planning; no retry after an uncertain publication. */
export function RestoreWizard() {
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState("");
  const [roots, setRoots] = useState("");
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [destinations, setDestinations] = useState<Record<string, string>>({});
  const [confirmed, setConfirmed] = useState(false);
  const [activationBusy, setActivationBusy] = useState(false);
  const [operationId, setOperationId] = useState(() => crypto.randomUUID());
  const inspect = useMutation({
    mutationFn: async () =>
      validateInventory(await api.post<unknown>("/backup/inspect", { path })),
    retry: false,
  });
  const plan = useMutation({
    mutationFn: async () => {
      const request = {
        projects: Object.fromEntries(
          inspect.data!.projects.map(({ project_id }) => [
            project_id,
            choices[project_id] === "detach"
              ? null
              : (destinations[project_id] ?? "").trim(),
          ]),
        ),
        roots: roots
          .split("\n")
          .map((r) => r.trim())
          .filter(Boolean),
        root_mappings: [],
      };
      const result = await api.post<Plan>("/backup/recovery/plan", {
        path,
        operation_id: operationId,
        archive_sha256: inspect.data!.archive_sha256,
        ...request,
      });
      return validatePlan(result, inspect.data!, request);
    },
    retry: false,
  });
  const stage = useMutation({
    mutationFn: async () => {
      const result = await api.post<StageResult>("/backup/recovery/stage", {
        path,
        operation_id: operationId,
        destination: plan.data!.destination,
        document: plan.data!.document,
        confirmed: true,
      });
      return validateStage(result, plan.data!);
    },
    retry: false,
  });
  const busy =
    inspect.isPending || plan.isPending || stage.isPending || activationBusy;
  const error = inspect.error ?? plan.error ?? stage.error;
  const complete = inspect.data?.projects.every(
    ({ project_id }) =>
      choices[project_id] === "detach" ||
      (choices[project_id] === "map" &&
        destinations[project_id]?.trim() &&
        roots.trim()),
  );
  function reset() {
    inspect.reset();
    plan.reset();
    stage.reset();
    setChoices({});
    setDestinations({});
    setRoots("");
    setConfirmed(false);
    setOperationId(crypto.randomUUID());
  }
  if (!open)
    return (
      <>
        <RecoveryTransactionStatus />
        <button className="btn" onClick={() => setOpen(true)}>
          Prepare review-only restore
        </button>
      </>
    );
  return (
    <div
      aria-label="Restore preparation"
      data-testid="restore-wizard"
      className="restore-wizard"
    >
      <RecoveryTransactionStatus />
      <p>
        Prepare a separate review home. Your current data and running agents
        stay unchanged.
      </p>
      <p>
        Use only trusted local backups. External files are not included or
        checked.
      </p>
      <fieldset disabled={busy || !!stage.data || stage.isError}>
        <legend>1. Choose backup</legend>
        <div className="form-group">
          <label htmlFor="prepare-backup-path">Backup file path</label>
          <input
            id="prepare-backup-path"
            value={path}
            disabled={!!inspect.data}
            onChange={(e) => {
              setPath(e.target.value);
              inspect.reset();
            }}
            placeholder="/absolute/path/backup.atcb"
          />
        </div>
        {!inspect.data && (
          <button
            className="btn"
            disabled={!path.trim()}
            onClick={() => inspect.mutate()}
          >
            Inspect backup
          </button>
        )}
        {inspect.data && (
          <>
            <details>
              <summary>Backup identity</summary>
              <code>{inspect.data.archive_sha256}</code>
            </details>
            <p>
              {inspect.data.projects.length} projects;{" "}
              {inspect.data.context_count} stored context entries.
            </p>
            <fieldset disabled={!!plan.data}>
              <legend>2. Choose project locations</legend>
              <div className="form-group">
                <label htmlFor="prepare-roots">
                  Local roots (one absolute path per line)
                </label>
                <textarea
                  id="prepare-roots"
                  aria-label="Local roots"
                  value={roots}
                  onChange={(e) => setRoots(e.target.value)}
                  placeholder="/Users/you/Projects"
                />
              </div>
              {inspect.data.projects.map(
                ({ project_id, original_repo_path }) => (
                  <div key={project_id} className="form-group">
                    <p>
                      {project_id}:{" "}
                      {original_repo_path ?? "No repository saved"}
                    </p>
                    <label htmlFor={`decision-${project_id}`}>
                      Project {project_id}
                    </label>
                    <select
                      id={`decision-${project_id}`}
                      aria-label={`Decision for ${project_id}`}
                      value={choices[project_id] ?? ""}
                      onChange={(e) =>
                        setChoices({ ...choices, [project_id]: e.target.value })
                      }
                    >
                      <option value="">Choose…</option>
                      <option value="map">Map to local folder</option>
                      <option value="detach">Detach repository</option>
                    </select>
                    {choices[project_id] === "map" && (
                      <>
                        <label htmlFor={`destination-${project_id}`}>
                          Destination for {project_id}
                        </label>
                        <input
                          id={`destination-${project_id}`}
                          value={destinations[project_id] ?? ""}
                          onChange={(e) =>
                            setDestinations({
                              ...destinations,
                              [project_id]: e.target.value,
                            })
                          }
                          placeholder="/Users/you/Projects/repo"
                        />
                      </>
                    )}
                  </div>
                ),
              )}
              <button
                className="btn"
                disabled={!complete}
                onClick={() => plan.mutate()}
              >
                Review restore plan
              </button>
            </fieldset>
          </>
        )}
        {plan.data && (
          <div>
            <h4>3. Review and prepare</h4>
            <p>
              New review home: <code>{plan.data.destination}</code>
            </p>
            <p>
              Approved local roots:{" "}
              {plan.data.document.request.roots.join(", ") ||
                "None (all detached)"}
            </p>
            <ul>
              {plan.data.document.approval.plan.projects.map((project) => (
                <li key={project.project_id}>
                  {project.project_id}: {project.action} {project.destination}
                </li>
              ))}
            </ul>
            <details>
              <summary>Context path review</summary>
              <ul>
                {plan.data.document.approval.plan.contexts.map(
                  (context, index) => (
                    <li key={index}>
                      {context.reference.record_id}: {context.status}{" "}
                      {context.destination}
                    </li>
                  ),
                )}
              </ul>
            </details>
            <p>
              Unresolved references remain unavailable. No external files will
              be copied, and no restored sessions will start.
            </p>
            <label>
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              I approve these project choices, local roots and the new
              review-home destination. This is not an active restore.
            </label>
            <button
              className="btn"
              disabled={!confirmed}
              onClick={() => stage.mutate()}
            >
              Create review home
            </button>
          </div>
        )}
      </fieldset>
      {busy && (
        <p role="status">
          Preparing… Do not close Settings until this finishes.
        </p>
      )}
      {error && (
        <p role="alert" className="settings-page__error">
          {error.message}
        </p>
      )}
      {stage.isError && (
        <p>
          Preparation may have left a blocked or completed review home at{" "}
          {plan.data?.destination}. Check it offline before starting again;
          never remove its safety markers.
        </p>
      )}
      {stage.data && (
        <div role="status" data-testid="restore-preparation-result">
          <p>
            Review home created: <code>{stage.data.home}</code>
          </p>
          <p>
            Recovery generation: <code>{stage.data.identity.generation}</code>
          </p>
          <p>
            Verified {stage.data.project_count} projects in the staged database.
          </p>
          <RecoveryActivation home={stage.data.home} />
          <RestoreActivation
            operation={operationId}
            home={stage.data.home}
            identity={stage.data.identity}
            archiveSha256={inspect.data!.archive_sha256}
            mappingApprovalSha256={plan.data!.document.approval.approval_sha256}
            onBusy={setActivationBusy}
          />
          <p>
            For offline review, use the portable recovery CLI with this home and
            an unused port (not 8420). See the recovery guide.
          </p>
        </div>
      )}
      <button
        className="btn"
        disabled={busy}
        onClick={() => {
          reset();
          setOpen(false);
        }}
      >
        Close preparation
      </button>
    </div>
  );
}
