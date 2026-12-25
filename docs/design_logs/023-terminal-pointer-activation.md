# 023 — Intentional terminal input and bootstrap viewport

## Decision

Tower, Leader and Ace share the same `useTerminal` input boundary in both normal
and expanded views. Typing is disabled until a trusted primary pointer press
anywhere inside that terminal. The container shows a subtle outline and `Input
active` badge; otherwise it says `Click to type`. Outside pointer/focus, window
blur, detach, channel replacement and pooled destination moves revoke activation.
Mounting, output, replay, fitting and restoring never authorize or focus input.
Only the intentional inside pointer handler calls xterm focus. Selection and
scrolling remain available while inactive. Keyboard tab focus alone does not
activate typing. Explicit application command controls (`sendInput`) remain
intentional commands, separate from xterm keyboard/programmatic `onData` input.

`disableStdin` prevents ordinary inactive keyboard/paste processing. A second
`onData` guard rejects programmatic xterm input and any hidden/inert/off-screen
owner even if focus was retained. The pool only invokes the hook's deactivation
operation when moving the existing host; it does not duplicate input ownership,
restart sessions, create additional subscriptions, or change backend capture.

Wheel handling belongs to that same container boundary, independently of typing
activation. xterm handles scrolling first; a non-passive bubbling listener cancels
the browser's outer default wheel action only inside a terminal. Shared viewport
overscroll containment also prevents chaining at either end. Normal app scrolling
outside terminal containers is untouched.

The first completed asynchronous history write fits and positions at the latest
prompt. This bootstrap-only flag survives early queued writes/zero-size mounts,
is cancelled by operator wheel intent, and is not reset by output, reconnect or
pool moves. Subsequent output uses xterm's native follow/anchor behavior. Fits
preserve a scrolled-up top line with a temporary xterm marker (disposed after
fitting), avoiding xterm's default viewport shift when pane rows grow or shrink.
History is retained; there is no new snapshot request on expand/restore. Channel changes
reset bootstrap independently of their queued terminal reset.

## Regression coverage and scope

- `terminal-interaction-smoke.mjs` mounts the actual shared hook and real xterm
  for all three roles: delayed 1500-line snapshots, a delayed initial Ace size
  fit, latest prompt visibility and retained beginning, keyboard/programmatic
  pre-click rejection, content-area click routing, outside revocation, subtle
  active cue, inactive/active upper/lower wheel boundaries on an overflowing
  page, outside-page scrolling, manual stream/replay anchor, resumed follow and
  no reconnect/stream focus theft. Both browser scripts dispatch a deterministic
  window `blur` event for each role and verify revoked input; this covers the
  handler boundary, not native OS/application switching.
- `expanded-terminal-smoke.mjs` retains the original 28-check baseline and adds
  actual regular role component input checks, manual anchor across expansion and
  restore, inactive programmatic input, project switching without focus theft,
  and parked-owner focus/authorization rejection. Draft continuation now requires
  a fresh content click after returning; tab selection alone is not activation.
- Workspace unit mocks implement the deactivation seam; ownership tests assert
  that expansion/restoration revoke activation without replacing terminal DOM.
- Run `npm test`, `npm run build`, and both browser scripts from `frontend/` with
  an owned Vite server: `npm run dev -- --host 127.0.0.1 --port 5198 --strictPort`.
  `ATC_SMOKE_URL` overrides the browser origin; `ATC_INTERACTION_EVIDENCE` overrides
  the interaction report/screenshot directory. Also rerun
  `node terminal-history-smoke.mjs` for cursor replay/gap/channel regressions.

## Validation

- Full frontend suite: 30 files / 232 tests passed; production build passed.
- Real-xterm interaction smoke: 43/43 checks passed.
- Expanded workspace smoke: 46/46 checks passed, including all original 28
  baseline check names. The new resize regression first failed (top history 66
  shifted to 25 on expansion); the marker fix preserves history 66 on expansion
  and restore, with only sub-row scroll rounding (1000px → 1005px).
- Terminal history smoke: 10/10 checks passed, including 6500-line retention,
  cursor replay, duplicate rejection, gap recovery and channel replacement.
- Existing React test `act`/Node localStorage warnings and Vite's large-chunk
  warning remain non-failing; no unrelated cleanup is included.

Browser transport and REST are deterministic mocks; ANSI color/reset sequences
in the new long snapshot are synthetic, not a claimed provider recording. Existing
local Codex retained snapshots inspected for reuse contained no ANSI escape bytes;
no genuine retained ANSI fixture was available in those evidence files. These
checks establish frontend input/viewport/ownership behavior, not live provider,
tmux retention, native desktop or production-session acceptance. No production
backend or agent session is contacted. Delivery stops at an open PR for Astra's
independent review; no merge, release or session restart is authorized.
