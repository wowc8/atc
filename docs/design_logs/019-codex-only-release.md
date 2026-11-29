# 019 — Codex-only release surface

## Decision

Ship a Codex-only supported user workflow now; defer provider switching. This
supersedes the user-facing switching rollout in decision 013, not its internal
provider/scope contracts.

- Remove provider selection from Settings and Create Project.
- Remove Claude command and OpenCode URL inputs. Keep Codex command, tmux,
  provider helper audit/visibility settings, and truthful runtime status.
- New project requests explicitly select Codex; both shipped YAML and model
  defaults use Codex for a fresh runtime.
- Keep provider adapters, registry, compatibility APIs, historical records, and
  usage collectors. This is a release-surface policy, not removal of multi-provider
  architecture or an API-level prohibition.

## Legacy settings and session safety

The settings loader merges config.local.yaml over config.yaml. A saved
`agent_provider.default: claude_code` (or another non-Codex provider) therefore
continues to select that runtime. Do not normalize it on read: startup and
reconnect compare provider identities and an automatic change could invalidate
live sessions. Settings explicitly warn that legacy configuration is preserved.
Saving the Codex command or tmux name does not send a provider-default update,
trigger switching events, or stop/restart sessions.

Migration is an explicit offline operator action: back up data, finish work,
stop every Tower/Leader/Ace session, quit ATC, edit the runtime configuration's
config.local.yaml, then restart:

```yaml
agent_provider:
  default: codex
```

Packaged desktop configuration lives in HOME. Development uses the backend's
configuration directory (normally its working directory). Authenticate Codex
before starting new sessions. Saved project metadata and old session identities
remain historical compatibility data; migration does not rewrite them. Until
migration, new runtime sessions still honor the legacy global default. This
exception is intentional and is not advertised as a supported provider choice.

## Non-goals and release verification

No database migrations, active-session conversion, token/usage changes, budget
controls, provider-adapter deletions, release tags, publication, or repository
visibility changes. Existing usage history remains visible, including legacy
provider/model labels. A public release still needs normal CI, packaged desktop
runtime/auth smoke testing, security/secret review and signing/update checks;
this scoped UI change is not release certification.
