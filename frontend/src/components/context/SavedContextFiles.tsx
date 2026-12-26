import { useQuery } from "@tanstack/react-query";
import { api } from "../../utils/api";
import type { ContextScope } from "../../types";

interface Props {
  scope: ContextScope;
  projectId?: string;
  sessionId?: string;
}
interface SavedFile {
  name: string;
  status: "available" | "missing" | "unavailable" | "too_large" | "unsupported";
  content: string | null;
}
interface FileSnapshot {
  status: "available" | "unavailable";
  source: "repository" | "deployment";
  message: string;
  files: SavedFile[];
}
const fileStatus = {
  missing: "Not found in this folder.",
  unavailable: "Cannot read this file safely or access is unavailable.",
  too_large: "Too large to preview (64 KB limit).",
  unsupported: "Only regular UTF-8 text files are supported.",
};

export default function SavedContextFiles({
  scope,
  projectId,
  sessionId,
}: Props) {
  const path =
    scope === "project"
      ? projectId
        ? `/projects/${encodeURIComponent(projectId)}/context-files`
        : undefined
      : scope !== "global" && sessionId
        ? `/sessions/${encodeURIComponent(sessionId)}/context-files`
        : undefined;
  const { data, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ["saved-context-files", scope, path],
    queryFn: () => api.get<FileSnapshot>(path!),
    enabled: !!path,
  });
  return (
    <section
      className="panel context-page__sources"
      aria-label="Saved instruction files"
    >
      <h2>
        {scope === "project" ? "Project files" : "Saved instruction files"}
      </h2>
      {scope === "global" ? (
        <p>
          Global context is saved in the app, not in a shared file folder.
          Browse Global entries above and saved Tower memory separately.
        </p>
      ) : !path ? (
        <p>
          Select{" "}
          {scope === "project" ? "a project" : "an available session owner"} to
          browse saved files.
        </p>
      ) : (
        <>
          <p>
            {scope === "project"
              ? "AGENTS.md and CLAUDE.md in the project's saved repository folder."
              : "Verified local instructions saved for this session. Remote instructions are not available here."}{" "}
            Read-only; not a live view of the agent's prompt.
          </p>
          <button
            type="button"
            disabled={isFetching}
            onClick={() => void refetch()}
          >
            Refresh files
          </button>
          {isLoading ? (
            <p role="status">Loading saved files...</p>
          ) : error ? (
            <p role="alert">Could not load saved files: {error.message}</p>
          ) : data?.status === "unavailable" ? (
            <p>{data.message}</p>
          ) : (
            <div className="context-page__file-list">
              {data?.files.map((file) => (
                <details key={file.name}>
                  <summary>
                    {file.name}
                    {file.status === "available" ? "" : " — unavailable"}
                  </summary>
                  {file.status === "available" ? (
                    file.content === "" ? (
                      <p>This file is empty.</p>
                    ) : (
                      <pre aria-label={`${file.name} content`}>
                        {file.content}
                      </pre>
                    )
                  ) : (
                    <p>{fileStatus[file.status]}</p>
                  )}
                </details>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
