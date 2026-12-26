import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../utils/api";

export interface Inventory {
  version: 1;
  state: "inventory_review";
  archive_sha256: string;
  database_sha256: string;
  projects: { project_id: string; original_repo_path: string | null }[];
  context_count: number;
  staging_allowed: false;
  activation_allowed: false;
}

export function validateInventory(value: unknown): Inventory {
  const result = value as Inventory | null;
  const text = (v: unknown): v is string =>
    typeof v === "string" && v.length > 0 && !v.includes("\0");
  const hash = (v: unknown) =>
    typeof v === "string" && /^[0-9a-f]{64}$/.test(v);
  if (
    !result ||
    result.version !== 1 ||
    result.state !== "inventory_review" ||
    result.activation_allowed !== false ||
    result.staging_allowed !== false ||
    !hash(result.archive_sha256) ||
    !hash(result.database_sha256) ||
    !Number.isSafeInteger(result.context_count) ||
    result.context_count < 0 ||
    !Array.isArray(result.projects) ||
    !result.projects.every(
      (p) =>
        p &&
        text(p.project_id) &&
        (p.original_repo_path === null || text(p.original_repo_path)),
    ) ||
    new Set(result.projects.map((p) => p.project_id)).size !==
      result.projects.length
  ) {
    throw new Error("Unsupported backup review response");
  }
  return result;
}

export function RestoreInventory() {
  const [path, setPath] = useState("");
  const inspection = useMutation({
    mutationFn: async (selectedPath: string) => {
      const result = await api.post<Inventory>("/backup/inspect", {
        path: selectedPath,
      });
      return validateInventory(result);
    },
    retry: false,
  });

  return (
    <details>
      <summary>Review a backup</summary>
      <p className="settings-page__description">
        Choose a trusted local backup to review. This does not restore or
        activate it.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          inspection.mutate(path);
        }}
      >
        <div className="form-group">
          <label htmlFor="restore-inventory-path">Local backup path</label>
          <input
            id="restore-inventory-path"
            type="text"
            value={path}
            placeholder="/absolute/path/backup.atcb"
            disabled={inspection.isPending}
            onChange={(event) => {
              setPath(event.target.value);
              inspection.reset();
            }}
            required
          />
        </div>
        <button
          className="btn"
          type="submit"
          disabled={!path.trim() || inspection.isPending}
        >
          {inspection.isPending ? "Reviewing…" : "Review backup"}
        </button>
      </form>
      {inspection.error && (
        <p className="settings-page__error" role="alert">
          {inspection.error.message}
        </p>
      )}
      {inspection.data && (
        <div>
          <p role="status">
            {inspection.data.projects.length}{" "}
            {inspection.data.projects.length === 1 ? "project" : "projects"} ·{" "}
            {inspection.data.context_count} context entries
          </p>
          <p className="settings-page__description">
            No data has been restored. External files and repository
            availability have not been checked.
          </p>
          <ul aria-label="Backup projects">
            {inspection.data.projects.map((project) => (
              <li key={project.project_id}>
                {project.project_id}:{" "}
                <span>
                  {project.original_repo_path ?? "No repository path"}
                </span>
              </li>
            ))}
          </ul>
          <details>
            <summary>Artifact details</summary>
            <p>
              Archive SHA-256: <code>{inspection.data.archive_sha256}</code>
            </p>
            <p>
              Database SHA-256: <code>{inspection.data.database_sha256}</code>
            </p>
          </details>
        </div>
      )}
    </details>
  );
}
