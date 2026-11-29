# Remove unused Provider Helper Subagents settings

## Decision

Remove the entire helper settings section, its fetch/update requests, state,
labels, types and styling, the settings-only GET/PUT API and models, and the
unused global config model/default block. The old controls only read/wrote
in-memory configuration; no runtime consumed `provider_helpers`.

## Compatibility and scope

- Ignore legacy `provider_helpers` YAML keys on load, without rewriting user files.
- Preserve native Codex subagents, helper runtime/request contracts, per-request
  visibility, durable helper audit storage/events, and token/usage attribution.
- Do not restart or convert sessions, change live services, or alter migrations.
- This supersedes the helper-settings preservation statement in design log 019.

## Verification

Regression coverage requires Settings to load with the removed endpoint absent,
render no helper controls, save Codex/tmux fields, retain GitHub/resource/backup
surfaces, and make no helper network requests. Backend tests require both removed
methods to return 404 and old YAML keys to load harmlessly while token settings
remain active. Browser evidence pairs changed Settings with baseline Usage
charts, period filters, and Codex sync; API/WebSocket fixtures are mocked and
therefore do not claim real agent execution.
