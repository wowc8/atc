import { useEffect, useRef, useCallback } from "react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import "./terminalInteraction.css";
import {
  acceptTerminalFrame,
  TERMINAL_SCROLLBACK_LINES,
} from "./terminalHistory";
import type { TerminalCursor } from "./terminalHistory";

interface UseTerminalOptions {
  /** WebSocket channel to subscribe to for terminal data (e.g. "terminal:abc-123") */
  channel?: string;
  /** Whether the terminal should be active */
  enabled?: boolean;
}

interface TerminalViewport {
  buffer: {
    active: {
      baseY: number;
      viewportY: number;
    };
  };
}

/**
 * xterm should follow streaming output only while the user is already at the
 * bottom. If the operator scrolls up to inspect earlier thinking/log lines,
 * new writes must not yank the viewport back down on every chunk.
 */
export function isTerminalViewportAtBottom(
  term: TerminalViewport,
  toleranceRows = 1,
): boolean {
  const buffer = term.buffer.active;
  return buffer.baseY - buffer.viewportY <= toleranceRows;
}

/**
 * Hook that manages an xterm.js Terminal instance and connects it to the
 * ATC WebSocket for streaming PTY output.
 *
 * Returns a ref callback to attach to a container div.
 */
export function useTerminal({ channel, enabled = true }: UseTerminalOptions) {
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectRef = useRef<ReturnType<typeof setTimeout>>(undefined);
  const channelRef = useRef<string | undefined>(channel);
  const cursorRef = useRef<TerminalCursor | null>(null);
  const cursorChannelRef = useRef(channel);
  // Buffer for data received before the terminal is opened (attached to DOM).
  // xterm.js throws "Cannot read properties of undefined (reading 'dimensions')"
  // when write() is called on a terminal that hasn't been opened yet.
  const pendingWritesRef = useRef<string[]>([]);
  const termOpenRef = useRef(false);
  const resizeObserverRef = useRef<ResizeObserver | null>(null);
  const fitFrameRef = useRef<number | null>(null);
  const activeRef = useRef(false);
  // Only bootstrap may explicitly position at the prompt. Pointer scrolling
  // cancels this even if the first asynchronous write has not finished yet.
  const initialPromptRef = useRef(true);

  const deactivate = useCallback(() => {
    activeRef.current = false;
    const term = termRef.current;
    if (term) {
      term.options.disableStdin = true;
      term.blur();
    }
    containerRef.current?.setAttribute("data-terminal-active", "false");
  }, []);

  const canAcceptInput = useCallback(() => {
    const el = containerRef.current;
    if (!activeRef.current || !el || el.closest("[inert], [aria-hidden='true']")) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0 && rect.bottom > 0 &&
      rect.top < window.innerHeight && getComputedStyle(el).visibility !== "hidden";
  }, []);

  const sendTerminalResize = useCallback((term: Terminal) => {
    const ws = wsRef.current;
    const ch = channelRef.current;
    if (
      ws?.readyState === WebSocket.OPEN &&
      ch &&
      term.cols > 0 &&
      term.rows > 0
    ) {
      ws.send(
        JSON.stringify({
          channel: ch,
          type: "resize",
          data: { cols: term.cols, rows: term.rows },
        }),
      );
    }
  }, []);

  const fitTerminal = useCallback(() => {
    const fit = fitRef.current;
    const term = termRef.current;
    if (!fit || !term || !containerRef.current) return;
    // xterm's row resize otherwise moves a scrolled-up viewport by the row
    // delta. A marker also follows line reflow when the pane width changes.
    const buffer = term.buffer.active;
    const anchor = !isTerminalViewportAtBottom(term)
      ? term.registerMarker(buffer.viewportY - buffer.baseY - buffer.cursorY)
      : undefined;
    try {
      fit.fit();
      if (anchor && !anchor.isDisposed) term.scrollToLine(anchor.line);
      sendTerminalResize(term);
    } catch {
      // Terminal renderer may not be fully initialized
    } finally {
      anchor?.dispose();
    }
  }, [sendTerminalResize]);

  const scheduleFit = useCallback(() => {
    if (fitFrameRef.current !== null) {
      cancelAnimationFrame(fitFrameRef.current);
    }
    fitFrameRef.current = requestAnimationFrame(() => {
      fitFrameRef.current = null;
      fitTerminal();
    });
  }, [fitTerminal]);

  const writeToTerminal = useCallback((term: Terminal, data: string) => {
    try {
      // xterm preserves a scrolled-up viewport and follows at the bottom itself.
      // Only initial hydration is positioned explicitly. Wheel intent cancels
      // even that callback; subsequent output uses xterm's own bottom follow.
      term.write(data, () => {
        if (term !== termRef.current || !initialPromptRef.current) return;
        initialPromptRef.current = false;
        fitTerminal();
        term.scrollToBottom();
      });
    } catch {
      // If xterm is between open/renderer states, retry after attach settles.
      pendingWritesRef.current.push(data);
    }
  }, [fitTerminal]);

  const flushPendingWrites = useCallback(() => {
    const term = termRef.current;
    if (!termOpenRef.current || !term) return;
    const pending = pendingWritesRef.current;
    if (pending.length === 0) return;
    pendingWritesRef.current = [];
    for (const data of pending) {
      writeToTerminal(term, data);
    }
  }, [writeToTerminal]);

  // Keep channel ref in sync for use in non-reactive callbacks
  channelRef.current = channel;

  // Create terminal once
  useEffect(() => {
    if (!enabled) return;

    const term = new Terminal({
      disableStdin: true,
      cursorBlink: true,
      fontSize: 13,
      fontFamily:
        '"SF Mono", "Fira Code", "Fira Mono", "Roboto Mono", monospace',
      theme: {
        background: "#0d1117",
        foreground: "#e6edf3",
        cursor: "#58a6ff",
        selectionBackground: "#388bfd33",
        black: "#0d1117",
        red: "#f85149",
        green: "#3fb950",
        yellow: "#d29922",
        blue: "#58a6ff",
        magenta: "#bc8cff",
        cyan: "#39d353",
        white: "#e6edf3",
      },
      scrollback: TERMINAL_SCROLLBACK_LINES,
      convertEol: true,
    });

    const fit = new FitAddon();
    term.loadAddon(fit);

    termRef.current = term;
    fitRef.current = fit;

    const pointer = (event: PointerEvent) => {
      if (!event.isTrusted) return;
      const el = containerRef.current;
      if (!el?.contains(event.target as Node) || event.button !== 0 ||
          el.closest("[inert], [aria-hidden='true']")) {
        deactivate();
        return;
      }
      activeRef.current = true;
      term.options.disableStdin = false;
      el.setAttribute("data-terminal-active", "true");
      term.focus();
    };
    const focus = (event: FocusEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) deactivate();
    };
    const wheel = (event: WheelEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) return;
      initialPromptRef.current = false;
      // xterm handles the wheel first; cancel the browser's outer default
      // action even at boundaries and before typing activation.
      event.preventDefault();
    };
    document.addEventListener("pointerdown", pointer, true);
    document.addEventListener("focusin", focus);
    document.addEventListener("wheel", wheel, { passive: false });
    window.addEventListener("blur", deactivate);

    // If container already mounted, open immediately. Mark the terminal as
    // writable only after xterm has had a chance to initialize dimensions.
    if (containerRef.current) {
      term.open(containerRef.current);
      if (typeof ResizeObserver !== "undefined") {
        const observer = new ResizeObserver(() => scheduleFit());
        observer.observe(containerRef.current);
        resizeObserverRef.current = observer;
      }
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          try {
            fitTerminal();
          } catch {
            /* not ready */
          }
          termOpenRef.current = true;
          flushPendingWrites();
        });
      });
    }

    return () => {
      document.removeEventListener("pointerdown", pointer, true);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("wheel", wheel);
      window.removeEventListener("blur", deactivate);
      deactivate();
      initialPromptRef.current = true;
      if (fitFrameRef.current !== null) {
        cancelAnimationFrame(fitFrameRef.current);
        fitFrameRef.current = null;
      }
      resizeObserverRef.current?.disconnect();
      resizeObserverRef.current = null;
      term.dispose();
      termRef.current = null;
      fitRef.current = null;
      termOpenRef.current = false;
      pendingWritesRef.current = [];
      cursorRef.current = null;
    };
  }, [enabled, fitTerminal, flushPendingWrites, scheduleFit, deactivate]);

  // Fit on browser resize. Container-level resize is handled in attachRef via
  // ResizeObserver so flex split dragging also refits the xterm dimensions.
  useEffect(() => {
    if (!enabled) return;
    const handleResize = () => scheduleFit();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [enabled, scheduleFit]);

  // WebSocket connection for terminal channel.
  // The `cancelled` flag gates every callback so that React StrictMode
  // double-mount cannot cause two live subscriptions.  Without these guards
  // the first WebSocket's `onopen` can fire (and subscribe) before the
  // cleanup's `ws.close()` takes effect, leading to duplicate lines.
  useEffect(() => {
    if (!enabled || !channel) return;

    if (cursorChannelRef.current !== channel) {
      cursorChannelRef.current = channel;
      cursorRef.current = null;
      pendingWritesRef.current = [];
      initialPromptRef.current = true;
      deactivate();
      if (termRef.current && termOpenRef.current) termRef.current.write("\x1bc");
    }
    let cancelled = false;
    let recovering = false;

    function connect() {
      if (cancelled) return;
      const isTauriEnv =
        typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
      const protocol = isTauriEnv
        ? "ws:"
        : window.location.protocol === "https:"
          ? "wss:"
          : "ws:";
      const host = isTauriEnv ? "127.0.0.1:8420" : window.location.host;
      const ws = new WebSocket(`${protocol}//${host}/ws`);
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        ws.send(
          JSON.stringify({
            channel: "subscribe",
            data: [channel],
            resume: cursorRef.current
              ? { [channel!]: cursorRef.current }
              : undefined,
          }),
        );
        // Send initial terminal dimensions so tmux pane matches display
        const term = termRef.current;
        if (term) sendTerminalResize(term);
      };

      ws.onmessage = (evt) => {
        if (cancelled) return;
        try {
          const msg = JSON.parse(evt.data);
          if (msg.channel === channel && msg.data) {
            let raw: string;
            if (typeof msg.data === "string") {
              raw = msg.data;
            } else {
              const frame = msg.data;
              if (typeof frame.text !== "string") return;
              if (!acceptTerminalFrame(cursorRef.current, frame)) {
                // Already-applied frames are harmless replay duplicates. A gap
                // or a new reader epoch requires replacement, not silent loss.
                const cursor = cursorRef.current;
                if (
                  !recovering &&
                  (!cursor ||
                    frame.epoch !== cursor.epoch ||
                    frame.end > cursor.end)
                ) {
                  recovering = true;
                  ws.send(
                    JSON.stringify({
                      channel: "subscribe",
                      data: [channel],
                      resume: { [channel!]: cursor ?? { epoch: "", end: 0 } },
                    }),
                  );
                }
                return;
              }
              recovering = false;
              cursorRef.current = { epoch: frame.epoch, end: frame.end };
              raw = frame.text;
              if (frame.type === "snapshot") {
                // Replace rather than append a second copy of retained history.
                // Queue reset with the write so unopened terminals work as well.
                pendingWritesRef.current = [];
                raw =
                  "\x1bc" +
                  (frame.gap
                    ? "[ATC: replay unavailable; showing only history still retained by tmux.]\r\n"
                    : "") +
                  raw;
              }
            }
            // PTY text is evidence: do not shorten separators or rewrite content.
            const transformed = raw;
            // Buffer writes if terminal isn't opened yet to avoid xterm.js
            // "dimensions" error from syncScrollArea on unopened terminals.
            const term = termRef.current;
            if (termOpenRef.current && term) {
              writeToTerminal(term, transformed);
            } else {
              pendingWritesRef.current.push(transformed);
            }
          }
        } catch {
          /* ignore malformed */
        }
      };

      ws.onclose = () => {
        if (!cancelled) {
          reconnectRef.current = setTimeout(connect, 3000);
        }
      };

      ws.onerror = () => ws.close();
    }

    connect();

    return () => {
      cancelled = true;
      clearTimeout(reconnectRef.current);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [channel, enabled, sendTerminalResize, writeToTerminal, deactivate]);

  // Handle user input → send to backend via WebSocket
  useEffect(() => {
    if (!enabled || !channel) return;
    const term = termRef.current;
    if (!term) return;

    const dataDisposable = term.onData((data) => {
      if (!canAcceptInput()) return;
      const ws = wsRef.current;
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ channel, data }));
      }
    });

    // Send terminal dimensions to backend so tmux pane matches xterm.js size
    const resizeDisposable = term.onResize((evt) => {
      const ws = wsRef.current;
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(
          JSON.stringify({
            channel,
            type: "resize",
            data: { cols: evt.cols, rows: evt.rows },
          }),
        );
      }
    });

    return () => {
      dataDisposable.dispose();
      resizeDisposable.dispose();
    };
  }, [channel, enabled, canAcceptInput]);

  // Ref callback for container div — handles initial open and re-attach
  // after the container is re-mounted (e.g. minimize → restore).
  const attachRef = useCallback(
    (el: HTMLDivElement | null) => {
      deactivate();
      containerRef.current = el;
      el?.setAttribute("data-terminal-active", "false");
      if (!el) {
        resizeObserverRef.current?.disconnect();
        resizeObserverRef.current = null;
        return;
      }
      if (termRef.current) {
        const term = termRef.current;
        // If the terminal's element is missing or is a detached DOM node,
        // re-open on the new container.
        if (!term.element || !el.contains(term.element)) {
          term.open(el);
        }
        resizeObserverRef.current?.disconnect();
        resizeObserverRef.current = null;
        if (typeof ResizeObserver !== "undefined") {
          const observer = new ResizeObserver(() => scheduleFit());
          observer.observe(el);
          resizeObserverRef.current = observer;
        }
        // Delay fit to ensure container has dimensions.
        // Double-RAF avoids the xterm.js "Cannot read properties of undefined
        // (reading 'dimensions')" error that occurs when fit() runs before
        // the terminal renderer is fully initialized.
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            try {
              fitTerminal();
            } catch {
              // Terminal may not be fully initialized yet — safe to ignore
            }
            termOpenRef.current = true;
            // Send initial dimensions to backend so tmux pane matches
            const t = termRef.current;
            if (t) sendTerminalResize(t);
            // Flush any data that arrived before the terminal was opened
            flushPendingWrites();
          });
        });
      }
    },
    [fitTerminal, flushPendingWrites, scheduleFit, sendTerminalResize, deactivate],
  );

  const writeLine = useCallback((text: string) => {
    termRef.current?.writeln(text);
  }, []);

  const fit = useCallback(() => {
    fitTerminal();
  }, [fitTerminal]);

  /**
   * Re-send the subscribe message to the backend, triggering a fresh
   * terminal snapshot. Useful when the terminal container was hidden on
   * first mount (e.g. a collapsed panel) and xterm.js may have silently
   * dropped content written to a zero-size renderer.
   */
  const requestSnapshot = useCallback(() => {
    const ws = wsRef.current;
    const ch = channelRef.current;
    if (ws?.readyState === WebSocket.OPEN && ch) {
      ws.send(
        JSON.stringify({
          channel: "subscribe",
          data: [ch],
        }),
      );
    }
  }, []);

  /** Send text + Enter to the terminal's PTY via WebSocket. */
  const sendInput = useCallback(
    (text: string) => {
      const ws = wsRef.current;
      if (ws?.readyState === WebSocket.OPEN && channel) {
        ws.send(JSON.stringify({ channel, data: text + "\r" }));
      }
    },
    [channel],
  );

  return {
    deactivate,
    attachRef,
    terminal: termRef,
    writeLine,
    fit,
    sendInput,
    requestSnapshot,
  };
}
