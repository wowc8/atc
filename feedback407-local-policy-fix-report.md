# Feedback407 local policy regression fix

Baseline verified: branch `sol/feedback-integrated-publication-0627`, HEAD
`0f444715711632a8fa89bbce839cdb58b983d974`. Tracked tree clean; pre-existing
untracked `tests/native-maintenance/target/` retained. Historical report, original
fixtures, receipts and acceptance baseline remain untouched.

## Design before implementation

Use the existing explicit routing-source binding, not archived configuration:
private restored construction requires the validated retained SourceConstruction;
cold selected-home startup requires the matching completed selection records in
both roots. Read current config.yaml/config.local.yaml only at that exact trusted
local source. No ancestor search, archived config reference, checkpoint config,
SQL config, YAML copy, or new on-disk receipt. Revalidate source authority before
reading; reject unavailable/invalid bindings before constructing runtime resources.

An explicit allowlist retains current local provider, Tower, heartbeat, resource,
token, GitHub, QA, backup, logging and Sentry settings. Database stays in the owned
destination; endpoint remains destination/default plus the existing desktop port
override. Read only canonical owned roots and regular owned non-writable-by-others,
non-symlink single-link config files. Missing optional YAML means the explicitly
bound local home's existing default policy, not destination defaults. Restored
callers cannot bypass policy with injected Settings. Configuration is read once
for the application lifetime, as on ordinary startup; later Start uses those same
settings. No service/admission/pause semantics change.

Affected contracts: architecture restored generation/config exclusion and owned
monitoring; retained dual-root construction; completed cold selection; source YAML
trust versus inert archive/config reference. Fresh recovery and non-restored
startup keep their existing configuration paths. Older selections already have
the required source binding, so no receipt migration or user policy choice is
needed. Missing source binding fails closed. No automatic repair of historical
records or support for guessing policy across a chain of restored homes.

## Validation plan

Add synthetic, non-socket tests for both construction and completed selection,
malicious destination/archive references, missing/invalid source, local overrides,
provider commands, disabled backup/services, failed and idempotent authorized Start,
and ordinary startup. Run focused existing dual-root and service tests only; no
GUI, providers, native processes, build/signing, sockets or installed artifacts.
Results and exact file summary will be appended after implementation.

## Implemented result

The new policy resolver uses existing binding authority without changing receipt
schemas. It rejects review/prepared/generated source roots, source aliases,
unsafe local file ownership/modes/links, stale or lost private source custody,
incomplete/mismatching cold selection, missing selection on a generated home,
and injected Settings on a bound restored home. Destination YAML is skipped
entirely, even malformed YAML. Config references/checkpoint config are never read.
An empty optional configuration at an explicitly trusted original local source
still has its ordinary default semantics; an unavailable binding never does.

The explicit sections are tower, resource_monitor, github, token_tracker,
heartbeat, logging, sentry, agent_provider, qa_loop and backup. Current source
local overrides merge with current source base exactly as before. Top-level API
keys, database and server sections are not imported from YAML by this mechanism.
Existing environment-based auth and desktop port behavior remain in the normal
settings loader. No trusted YAML or credentials are copied to the destination.

The same application-lifetime settings survive activation and later Start.
Activation continues to unfence without scheduling services. Failed provider
Start starts none; successful Start schedules only eligible services once.
Enabled backup uses the retained interval; disabled backup stays unscheduled.
Source file edits after factory construction do not silently change that live
application's settings; the next cold startup reads current trusted source policy.

## Exact changed files

- `src/atc/backup/local_policy.py` — new, 98 lines: source-bound resolver,
  explicit sections, trusted file checks and fail-closed classification.
- `src/atc/backup/restored_runtime.py` — +9 lines: revalidated capability getter.
- `src/atc/api/app.py` — +6/-1: resolve policy after lease/review checks and
  before settings/resources; reject restored Settings injection.
- `src/atc/config.py` — +10/-4: validated policy replaces both YAML inputs;
  ordinary loading and existing endpoint environment override remain unchanged.
- `tests/unit/test_restored_local_policy.py` — new, 426 lines, 20 cases: missing
  destination YAML, malicious/malformed archive/destination config, local commands
  and service settings, local overrides, construction/cold bindings, refusal,
  real activation with synthetic commit records, failed Start, config-aware
  idempotent Start, separate fresh classification and ordinary defaults.
- `docs/ARCHITECTURE.md` — +12 lines: settings-source contract.
- `docs/design_logs/058-restored-trusted-local-policy.md` — new, 16 lines:
  decision and trust boundaries.
- `feedback407-local-policy-fix-report.md` — this new design/result report.

No existing tests, fixtures, receipts, evidence, baseline, native or frontend
files were edited. Pre-existing untracked `tests/native-maintenance/target/`
remains untouched. HEAD and branch remain the reviewed baseline; no index,
commit, push, merge, build, signing, release or installed-artifact changes.

## Red/green and safe verification

Python test runner:
`/Users/mcole_studio/AI_Stack/agents/stack_overflow/test-results/atc-rc29-final-audit/review-venv/bin/python`
with `PYTHONPATH=src:/private/tmp/atc-feedback407-current-venv/lib/python3.14/site-packages`.
These existing packages were read without installation or environment mutation.
The initially inspected environments lacked pytest; inherited unrelated
PYTHONPATH caused a sitecustomize warning until the test path was explicit.
No execution denial occurred and no permissions were escalated.

Red: isolated `/private/tmp/feedback407-head0f444715-hufdn1ew/src`, replacing
all three changed pre-existing source modules with `git show HEAD:<path>` bytes,
then running the new `-k factory_without_destination_yaml` tests against it:
**2 failed**, construction and cold, both because auto_backup_enabled was True
instead of the trusted source's False. This never started lifespan/providers.
Earlier independent factory probes also demonstrated the destination malicious
command replacing `/usr/bin/false` on the reviewed baseline. Original checkout
and historical baselines remained unchanged throughout.

Green final exact selection:

```
python -m pytest tests/unit/test_restored_local_policy.py \
  tests/unit/test_destination_construction.py \
  tests/unit/test_service_lifecycle_transition.py \
  tests/unit/test_restored_service_pause.py \
  tests/unit/test_restored_startup_routing.py -q
```

**52 passed in 1.25s**. All service loop bodies/provider creation used safe mocks
or blocked loop bodies; no sockets, provider/native processes or GUI were used.
The runner emits its pre-existing unset asyncio fixture-loop-scope deprecation.

Ruff check passed on all four changed production files and the new test file;
`git diff --check` passed. Scoped strict mypy (four production files,
`--follow-imports=silent`) initially reported only missing PyYAML stubs in the
available environment. Without installing anything, the same check with
`--disable-error-code=import-untyped` passed: no issues in four files. This is a
qualified type check, not a claim the environment's unmodified full check passed.

## Remaining parent-owned acceptance

Independent diff review precedes any build. Installed/native activation, cold
selection, status readback, harmless terminal behavior, live Start/service-state
and manual Backup acceptance remain unperformed. No actual provider, cloud or
backup operation was run. The full suite was not run because it contains socket,
subprocess/native and broader tests outside this authorization.

Historical socket-bearing private-runtime tests in `test_restored_runtime.py`
that construct a candidate without any live source binding now encounter the
intentional fail-closed factory refusal. They were not executed or rewritten;
their old fixture/receipt assumptions are not authorization to restore defaults.
The new missing-binding tests and existing valid retained dual-root factory
cases cover this boundary safely. Parent review should account for these legacy
expectations before any broader test acceptance.

Nested restored sources are explicitly refused rather than searching or guessing
which prior source owns executable policy. Lost-custody recovery remains separate.
No user-facing policy choice, receipt migration or automatic repair was added.
