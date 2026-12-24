# 021 — Expanded terminal workspace

## Decision

Make Tower, Leader and Ace names explicit expand buttons. Expansion occupies the
app content area below navigation, not OS fullscreen. The first tab row selects
Tower or a project; projects add a second row containing only their Leader and
Ace records. Remember the last selected agent per project. Restore returns to the
same mounted route, local form drafts, layout and scroll position. Utility-route
navigation closes expansion and keeps Tower chrome off Usage/Context.

## Ownership and lifetime

`TerminalWorkspaceProvider` belongs to the persistent app shell. Each visited
`terminal:<session-id>` has exactly one `PooledTerminal` and one `useTerminal`
owner. `TerminalSlot` registers destinations; expanded destinations take priority.
A stable DOM host moves between destinations and an inert off-screen parking
area. The portal container identity never changes. Presentation changes do not
recreate xterm, subscribe again, request replacement snapshots, or perform agent
lifecycle writes. Existing ResizeObserver fitting delivers container dimensions.
The original route remains mounted but hidden and inert while expanded.

The pool is **record-scoped, not an unbounded session archive**:

- Only visited/mounted channels allocate terminals. Retained Ace records,
  including disconnected/error records, retain existing browser history across
  tabs, restore, and route navigation for this app-shell lifetime.
- Delete an Ace or project and its owners are disposed; replace/clear a Tower or
  Leader session identity and the superseded owner is disposed. Stale manager or
  Tower rows in the global sessions array do not keep obsolete channels alive.
- There is no arbitrary LRU/TTL eviction of legitimate retained agents. Memory
  scales with visited, currently retained records, with the existing bounded
  xterm scrollback per instance, rather than with every historical session ID.
- Reload/app exit ends this in-memory lifetime. Provider/tmux retention remains
  authoritative for subsequent bootstrap; browser history and an unsent PTY draft
  are not a new durable transcript/archive or an app-managed draft store.
- Missing records show an unavailable message instead of silently switching to a
  different live terminal. Browsing never starts, stops or restarts an agent.

This is an intentional lifecycle exception to the keep-alive rule: keep terminals
alive during presentation changes, but release owners for deleted/superseded
identities rather than leaking sockets, WebGL contexts and history buffers.

## Real data path

`AppProvider.fetchAll` already reads `/api/projects`, then each project's
`/aces` and `/manager`, initially and every 15 seconds, plus WebSocket updates.
The workspace does not rely solely on globally preloaded fixtures: selecting a
project mounts a keyed TanStack Query for those same two read-only endpoints,
refetches even cached projects on entry, and refreshes every 15 seconds while
selected. Both paths use shared request IDs, with independent last-applied
watermarks for Ace and Leader inventories. Starting a newer request does not
invalidate a pending completion: repeated overlapping polls still make progress
when response latency exceeds the polling interval. A newer successful completion
supersedes older responses only for its own resource; failures do not advance that
resource's watermark.

Each BEGIN captures reducer-owned live revisions for project membership, Leader,
and individual session IDs (including deletion tombstones). Completions preserve
only entities changed by live/non-inventory actions since their own BEGIN, while
merging and authoritatively deleting unchanged Aces. Leader reconciliation uses
its own revision, so continuous Ace activity cannot starve Leader replacement or
deletion. Inventory completions do not advance live revisions: request watermarks
order them without causing overlapping reads to invalidate each other. Project
removal/recreation invalidates pre-removal requests; completed request snapshots
are released. This protects newer identities and terminal owners without
retaining unrelated stale records. Cached query results are never republished:
only actual requests may dispatch inventory responses.

The scoped action independently publishes successful endpoint inventories without
replacing other projects or non-Ace roles. Missing manager (`null` or HTTP 404)
clears its entry in both paths. Other manager errors retain its existing entry but
do not discard a successful Ace inventory; likewise, an Ace failure does not
discard a successful manager read. Failed endpoints never masquerade as deletion.
The workspace displays a stale-data warning for partial failures. A late read
cannot resurrect a deleted project. Normal WebSocket/current-route state continues
to drive status.

## Accessibility

Expand controls have explicit accessible names. Both tablists support roving
Tab focus, Left/Right and Home/End, with IDs/`aria-controls` linked to the shared
terminal panel and `aria-labelledby` referencing selected tabs. Both rows scroll
horizontally for overflow. Restore returns focus to the initiating control where
it remains mounted. Escape is not intercepted from the terminal: it belongs to
the provider interaction, not to workspace dismissal.

## Validation and scope

- Unit coverage: stable ownership/DOM, last agent, route draft continuity,
  keyboard navigation, ARIA links, read-only non-current project fetching,
  missing Leader/Ace/project, stopped retained Ace, deletion and session
  replacement disposal, scoped inventory updates and deleted-project race guard.
  Regression coverage also exercises manager 404/500, independent endpoint
  success/failure, batched WebSocket creation/Leader replacement versus late
  inventories (preserving terminal DOM/owners), fresh deletion disposal, and
  overlapping global/workspace reads in both orderings. Liveness regressions
  model repeated 15-second-poll/16-second-response overlap, continuous Ace status
  activity with Leader replacement/deletion, selective Ace merge/deletion with
  live tombstones, independent success watermarks, and project recreation.
- Freshness follow-up validation: all 232 frontend tests (30 files), production
  TypeScript/Vite build, formatting checks, and all 28 deterministic browser checks
  passed. Existing test-harness `act`/canvas/localStorage warnings and Vite's large
  chunk warning remain. ESLint could not run because the repository has no ESLint
  9 flat configuration; this is not claimed as a lint pass.
- `frontend/expanded-terminal-smoke.mjs`: actual app + actual pooled xterm with
  deterministic mocked REST/WebSocket. Beta has no agents in the initial global
  load; only a fresh selection read reveals them. Assert both tab-row overflow,
  single subscription/channel, resize delivery, sticky scroll/bottom follow,
  unsent input continuation, route layout/scroll restore, no browsing lifecycle
  writes, Usage/Context isolation and Dashboard baseline.
- Evidence: `frontend/test-results/expanded-terminal/report.json`, screenshots and
  logs (local, not committed). This validates presentation/transport contracts,
  **not** live provider execution, native desktop behavior, or new tmux retention.

Rerun from `frontend/`: `npm test`, `npm run build`, then with an owned Vite server
on port 5198: `ATC_SMOKE_URL=http://127.0.0.1:5198 node expanded-terminal-smoke.mjs`.
Stop only that owned validation server afterward. No backend/provider mechanics,
launch settings or persistence schemas change. Delivery is an open PR for parent
review; no merge, release, installation or live-agent interruption is authorized
by this implementation checkpoint.
