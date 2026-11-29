# Provider Helper Subagent Contract

## Purpose

Provider helper subagents are provider-native background workers that can assist
Tower, Leader, or Ace sessions without becoming part of the ATC command chain.
They are optional execution helpers only. Tower, Leader, and Ace remain the
operator-visible roles and the authoritative owners of ATC state.

## Hard boundaries

- ATC owns truth, persistence, visibility policy, token attribution, and allowed
  state mutation paths.
- Provider modules own provider-native helper execution mechanics.
- Shared ATC modules must not parse Codex/Claude helper syntax, prompts, event
  formats, or filesystem details.
- Helper output cannot directly mutate canonical ATC state. Any state change must
  go through existing ATC API/DB/event paths and be attributable to the parent
  Tower/Leader/Ace role.
- Audit logging is always on. Visibility controls only what is displayed.
- Token usage remains token-only. No cost/dollar semantics belong in helper
  records or helper token attribution.

## Settings removal

The Settings pane no longer exposes helper enablement, default visibility, or
an audit status control. The former `/api/settings/provider-helpers` GET/PUT
endpoints and `ProviderHelpersConfig` were removed because only those controls
read or wrote them; no runtime consumed the values. Legacy `provider_helpers`
keys in YAML are ignored during configuration loading for upgrade compatibility.

This removal does not disable native Codex subagents or remove provider helper
request/runtime contracts, durable audit tables/events, per-request visibility,
or token attribution. Those boundaries below remain independent of Settings.
Global UI controls must not be represented as runtime enforcement.

## Visibility modes

| Mode | Meaning |
|---|---|
| `hidden` | Normal workflow UI does not show helper panels; audit rows/events are still recorded. |
| `summary` | UI may show compact lifecycle/status/result records. |
| `full` | UI may show prompt, output, events, actions, timings, token details, warnings, and errors. |

Visibility is display-only. Changing it must not start, stop, cancel, or alter
helper execution.

## Hidden Tower busywork

Tower may use provider-native helper subagents for repetitive kickoff, health,
and recovery supervision so the user-facing assistant can stay in conversation
instead of manually running Tower internals in chat. Those helper runs are still
Tower-owned work: they inherit Tower's role boundary, use canonical ATC APIs/CLI
for state mutation, and write durable audit rows/events.

Tower kickoff/recovery helper requests must use hidden visibility. The normal UI
may show only Tower's aggregate state, completion status, or an escalation that
needs operator approval. Provider-specific mechanics, such as Codex `/subagent`
syntax, remain inside provider modules; shared ATC code uses provider-neutral
purposes such as `tower_kickoff_supervision` and `tower_recovery_supervision`.

## Provider-neutral request shape

The shared contract is `atc.providers.helpers.ProviderHelperRequest`:

```python
ProviderHelperRequest(
    provider="codex",
    parent_session_id="session-id",
    parent_role="tower",      # tower | leader | ace
    purpose="project_status_check",
    prompt="Summarize current blockers...",
    project_id="project-id",
    task_id=None,
    helper_id=None,
    visibility="hidden",      # hidden | summary | full
    allowed_tools=("read",),
    allowed_actions=(),
    metadata={},
)
```

Provider modules may translate this into provider-native helper mechanics, but
providers should emit provider-neutral audit records and events back to ATC.

## Durable audit model

Phase 3 adds two durable tables:

### `provider_helper_runs`

One row per helper run, including:

- `provider`
- `helper_id`
- `parent_session_id`
- `parent_role`
- `project_id`
- `task_id`
- `purpose`
- `visibility`
- `status`
- timestamps
- prompt/output/summary/error fields
- provider-neutral metadata JSON

### `provider_helper_events`

Append-only event timeline per helper run:

- `helper_run_id`
- `event_type`
- `timestamp`
- `message`
- `payload_json`

Typical event names:

- `helper_requested`
- `helper_started`
- `prompt_submitted`
- `provider_output_received`
- `action_requested`
- `action_completed`
- `token_usage_recorded`
- `helper_completed`
- `helper_failed`

## Token attribution

Provider helpers should attribute token usage to the parent session/project while
preserving helper metadata such as `helper_run_id`, `helper_purpose`, provider,
and external provider session IDs in token metadata/raw usage details. The usage
path stays provider-neutral and token-only.

## Settings boundary

Settings makes no helper fetch/update requests and has no dependency on a helper
settings endpoint. Provider-specific helper work continues to use the retained
runtime contracts and audit records rather than a global Settings toggle.
