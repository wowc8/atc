import { useState, useEffect, useRef } from "react";
import { api } from "../../utils/api";
import {
  TerminalSlot,
  ExpandTerminalButton,
} from "../terminal/TerminalWorkspace";
import { useAppContext } from "../../context/AppContext";
import StatusBadge from "../common/StatusBadge";
import ConfirmPopover from "../common/ConfirmPopover";

import type { DeliveryStatusResponse, Leader, Project } from "../../types";
import "./LeaderConsole.css";

interface LeaderConsoleProps {
  projectId: string;
  leader: Leader | undefined;
  project?: Project;
  onRefresh: () => Promise<void> | void;
}

export default function LeaderConsole({
  projectId,
  leader,
  project,
  onRefresh,
}: LeaderConsoleProps) {
  const { state, dispatch } = useAppContext();
  const [goal, setGoal] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deliveryStatus, setDeliveryStatus] =
    useState<DeliveryStatusResponse | null>(null);

  const autoStarted = useRef(false);
  const userStopped = useRef(false);

  const isTerminalProvider =
    project?.agent_provider === "claude_code" ||
    project?.agent_provider === "codex";

  const isRunning =
    leader?.status === "planning" || leader?.status === "managing";
  const isIdle =
    !leader || leader.status === "idle" || leader.status === undefined;

  const terminalChannel = leader?.session_id
    ? `terminal:${leader.session_id}`
    : undefined;

  // Reset auto-start flag when the project changes so Leader
  // can auto-start for a newly navigated-to project.
  useEffect(() => {
    autoStarted.current = false;
    userStopped.current = false;
  }, [projectId]);

  // Auto-start only after an explicitly unpaused Leader inventory arrives.
  // A missing/unresolved Leader requires explicit Start; project metadata alone
  // cannot authorize work while recovery pause information is still loading.
  useEffect(() => {
    if (
      // Missing inventory is not proof of an unpaused, empty runtime. Project
      // metadata can render before the slower manager inspection completes.
      leader !== undefined &&
      leader.agents_paused === false &&
      isTerminalProvider &&
      isIdle &&
      !(
        leader?.runtime_status === "unavailable" &&
        (leader.persisted_status === "planning" ||
          leader.persisted_status === "managing")
      ) &&
      !loading &&
      !autoStarted.current &&
      !userStopped.current
    ) {
      autoStarted.current = true;
      void handleStart();
    }
  }, [
    isTerminalProvider,
    isIdle,
    loading,
    projectId,
    leader?.agents_paused,
    leader?.runtime_status,
    leader?.persisted_status,
  ]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleStart() {
    userStopped.current = false;
    setLoading(true);
    setError(null);
    setDeliveryStatus(null);
    try {
      const res = await api.post<DeliveryStatusResponse>(
        `/projects/${projectId}/leader/start`,
        { goal: goal.trim() || null },
      );
      setGoal("");
      setDeliveryStatus(res);
      // Update session_id immediately so the terminal can subscribe
      if (res.session_id) {
        dispatch({
          type: "SET_LEADERS",
          payload: {
            ...state.leaders,
            [projectId]: {
              ...(leader ?? {
                id: "",
                project_id: projectId,
                created_at: "",
                updated_at: "",
              }),
              status: "managing",
              session_id: res.session_id,
            } as Leader,
          },
        });
      }
      await onRefresh();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to start leader";
      setError(msg);
      console.error("Failed to start leader:", err);
    } finally {
      setLoading(false);
    }
  }

  async function handleStop() {
    // Set userStopped BEFORE any state changes to prevent the auto-start
    // useEffect from firing during the async gap or re-render.
    userStopped.current = true;
    setLoading(true);
    try {
      await api.post(`/projects/${projectId}/leader/stop`);
      autoStarted.current = true;
      // Optimistically update leader status to idle
      if (leader) {
        const updatedLeaders = {
          ...state.leaders,
          [projectId]: { ...leader, status: "idle" as const, session_id: null },
        };
        dispatch({ type: "SET_LEADERS", payload: updatedLeaders });
      }
      await onRefresh();
    } catch (err) {
      console.error("Failed to stop leader:", err);
      userStopped.current = false;
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="leader-console" data-testid="leader-console">
      <div className="leader-console__header">
        <h3>
          <ExpandTerminalButton
            projectId={projectId}
            agentId="leader"
            label="Leader"
          />
        </h3>
        <div className="leader-console__controls">
          {leader && <StatusBadge status={leader.status} size="sm" />}
          {!isRunning ? (
            <button
              className="btn btn-primary btn-sm"
              onClick={handleStart}
              disabled={loading}
            >
              {loading ? "Starting..." : "Start"}
            </button>
          ) : (
            <ConfirmPopover
              message="Stop the Leader session?"
              confirmLabel="Stop"
              onConfirm={handleStop}
              variant="danger"
            >
              <button className="btn btn-danger btn-sm" disabled={loading}>
                Stop
              </button>
            </ConfirmPopover>
          )}
        </div>
      </div>

      {error && (
        <div className="leader-console__error" role="alert">
          {error}
        </div>
      )}

      {deliveryStatus && (
        <div
          className="leader-console__error"
          data-testid="leader-delivery-state"
        >
          Delivery state: <strong>{deliveryStatus.delivery_state}</strong>
          {deliveryStatus.message ? ` — ${deliveryStatus.message}` : ""}
          {deliveryStatus.recovery
            ? ` Recovery: ${deliveryStatus.recovery}`
            : ""}
        </div>
      )}

      {!isRunning && !isTerminalProvider && (
        <div className="leader-console__start-form">
          <div className="form-group">
            <label htmlFor="leader-goal">Goal (optional)</label>
            <input
              id="leader-goal"
              type="text"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder="Describe the goal for this leader..."
              onKeyDown={(e) => {
                if (e.key === "Enter") handleStart();
              }}
            />
          </div>
        </div>
      )}

      {!isRunning && isTerminalProvider && loading && (
        <div className="leader-console__loading">Starting terminal...</div>
      )}

      {/* Terminal — always keep alive when running */}
      {(isRunning || (isTerminalProvider && !!terminalChannel)) && (
        <div className="leader-console__terminal">
          <TerminalSlot channel={terminalChannel} />
        </div>
      )}
    </div>
  );
}
