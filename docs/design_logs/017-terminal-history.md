# Terminal history retention and replay

ATC terminals are a retained terminal view, **not an infinite conversation archive**.

- New Codex Tower/Leader/Ace runtimes use `--no-alt-screen` in the Codex provider. The alternate screen has no ordinary scrollback; inline output allows tmux to retain printed responses.
- New shared tmux windows inherit a 100,000-line history limit set **before** pane creation. Existing panes keep their original limit and running agents are not restarted or changed.
- Subscription captures use `capture-pane -S - -e -J`: all history still retained by tmux plus the screen, preserving indentation, ANSI colors and wrapped text. Previously only the visible screen was captured.
- xterm retains 100,000 scrollback rows. Narrower terminals can wrap logical lines into multiple rows, so xterm and tmux bounds are not identical.
- Each reader keeps at most 8 Mi decoded characters of complete output frames in memory. Reconnect sends a reader epoch and character cursor; contiguous frames are replayed without clearing local scrollback. Replay and live delivery are serialized per session. A backend/reader restart or evicted cursor causes a replacement snapshot with a visible replay-unavailable notice. This cache is not durable storage.
- UTF-8 is decoded incrementally across FIFO reads. The UI no longer rewrites separator content.
- Sticky scrollback and bottom-follow remain; initial-mount and reattach container resize are both observed. Keep-alive behavior is unchanged.

## Truth and limitations

This cannot recover text already discarded by tmux, alternate-screen redraws, cleared history, provider truncation, or output printed before capture was attached. A tmux screen snapshot is not an atomic raw-byte checkpoint: output concurrent with initial snapshot capture may overlap the first live redraw. Exact cursor replay applies after that bootstrap, not to reconstruction of prior screen mutations. Terminal control sequences still have their normal terminal semantics; this is not a tamper-proof transcript. For an authoritative permanent conversation archive, use provider-native session records; ATC does not yet expose a provider-neutral transcript viewer.

## Validation

`tests/unit/test_terminal_history.py`, `test_terminal_replay.py`, `test_terminal_transport.py`, `test_terminal_subscription_order.py`, and `test_terminal_provider_history.py` protect retained-history capture, whitespace/UTF-8, bounded replay/eviction, ordered delivery and provider launch behavior. `frontend/terminal-history-smoke.mjs` exercises the real hook/xterm in an isolated fixture (no live backend or agent changes); run with the frontend dev server at port 5198. `frontend/terminal-history-baseline-smoke.mjs` separately checks dashboard views, Codex defaults, form validation, and utility navigation using deterministic REST/WebSocket fixtures. Evidence is written to `frontend/test-results/terminal-history/`.
