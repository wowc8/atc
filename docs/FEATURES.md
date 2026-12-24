# Features

> Feature guide: what exists, how it works, how to use it.

## Current Status: Scaffold

The project is in the initial scaffold phase. Features below describe the planned
architecture. Implementation status is tracked per feature.

## Expanded Terminal Workspace

**Status**: Implemented (frontend presentation; no agent lifecycle changes).

Click a Tower, Leader or Ace name to expand its terminal into the app content
area. The top row browses Tower/projects; projects show a second row for their
Leader and Aces, remembering the last agent per project. Both rows support
keyboard navigation and horizontal overflow. Selecting a project refreshes its
agent inventory through read-only APIs, including projects not currently routed.
Missing/stopped agents are explicit; browsing never launches or restarts them.

Restore view returns to the mounted original route, preserving local drafts,
layout and scroll. The same terminal DOM/socket/history moves rather than being
recreated; container resizing refits it without replacement snapshots. Retained
Ace history survives navigation for the app-shell lifetime; deleted records and
superseded Tower/Leader sessions release their owners. Reload ends browser-local
retention. Usage/Context close expansion and omit Tower chrome. See
[workspace ownership and validation](design_logs/021-expanded-terminal-workspace.md).

## Tower Controller

**Status**: Stub

The Tower is the singleton top-level controller that:
- Receives high-level goals from the user
- Creates Leader sessions with context packages
- Monitors aggregate resource usage
- Tracks per-project token usage without budget enforcement
- Maintains cross-project memory

## Leader (Project Manager)

**Status**: Stub

One per project. The Leader:
- Receives a context package from Tower
- Decomposes goals into task graphs
- Spawns and assigns Ace sessions
- Monitors ace output and re-assigns on failure
- Reports status and token usage deltas back to Tower

## Ace Sessions

**Status**: Stub

Task-scoped Claude Code sessions that:
- Execute assigned tasks
- Report status via Claude Code hooks
- Run locally or remotely via SSH tunnels

## Real-Time Dashboard

**Status**: Stub

Web UI showing:
- TowerBar with live status, token usage, notifications
- Project/Ace list with status indicators
- Leader console with terminal + task board
- Project task Kanban columns keep a fixed internal window sized for three full task cards, then scroll within the Kanban block for additional tasks
- Completed task cards display durable completion recency: same-day completions show `0 days ago` plus the completion time, while older completions show the day count
- Ace terminal tabs with keep-alive off-screen pattern
- Completed Ace sessions remain available for operator follow-up while a project has four or fewer Aces; when more than four Ace sessions exist, the oldest completed Ace is retired while the task keeps its `assigned_ace_id` session reference and completion timestamp
- Token usage, resource, and GitHub analytics charts

## Token Tracking Without Budget Enforcement

ATC budget controls have been removed: no Budget tab, limit editor, budget status,
budget API, budget warning notifications, or budget-triggered session pauses/spawn blocks.
Token counters, provider collectors, telemetry aggregation, CLI token reports, and
the Usage page/API are preserved. Resource/concurrency guards and provider-native
context/output token limits remain independent.

Existing `project_budgets` rows and historical notifications remain intact for
database/backup compatibility but are inert. Old YAML `budget` settings are ignored
on load. No migration deletes user data. Sessions already paused before upgrading
are not automatically resumed: ATC cannot safely distinguish the reason for a pause.

## Token Usage Telemetry

**Status**: Foundation + Codex provider runtime sync implemented

Provider-neutral token usage infrastructure with:
- Append-only `usage_events` token increment rows
- Provider/model/source metadata for usage attribution
- Separate cached-input and reasoning-output token fields for providers that expose them
- Durable `usage_source_offsets` high-water state for provider collectors to avoid double-counting
- Shared `TokenUsageRecorder` interface used by provider-specific collectors
- Boundary rule: provider-specific parsing, filesystem paths, and event formats stay in provider modules; shared tracking only records normalized token increments

Codex-specific collection lives in `src/atc/providers/codex/usage.py`:
- Discovers/parses Codex session JSONL files under the Codex provider boundary
- Extracts Codex `token_count` cumulative token snapshots
- Maps Codex session metadata/cwd back to ATC sessions without creating orphan usage rows
- Converts cumulative Codex totals into provider-neutral token increments
- Reuses shared high-water state so restart/re-read sync passes do not double-count
- Starts with the backend when `token_tracker.codex_enabled` is true
- Supports manual deterministic sync through `POST /api/usage/tokens/sync-codex` or `atc usage sync-codex`
- Exposes operator visibility on the Usage page: running/enabled state, last sync, files seen, last inserted event count, source glob, and manual sync trigger

## GitHub Integration

**Status**: Stub

PR and CI tracking via `gh` CLI:
- PR status monitoring
- CI check results
- Rate limit awareness

## Failure Logging

**Status**: Implemented

Structured failure log with:
- `failure_logs` DB table (created in initial migration)
- `failure_log()` async helper for fire-and-forget logging
- REST API: `GET /api/failure-logs`, `GET /api/failure-logs/{id}`, `PATCH /api/failure-logs/{id}/resolve`, `GET /api/failure-logs/unresolved-count`
- LogViewer slide-out panel accessible from TowerBar
- Level/category filtering and resolved toggle
- "Copy for Claude" button on each entry (formats as Markdown)
- Real-time WebSocket notifications via `failure_logs` channel
- Unresolved failure badge in TowerBar
