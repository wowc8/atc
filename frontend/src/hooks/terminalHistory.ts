export const TERMINAL_SCROLLBACK_LINES = 100000;

export interface TerminalCursor {
  epoch: string;
  end: number;
}

/** Sequence filtering keeps reconnect replay from duplicating live frames. */
export function acceptTerminalFrame(
  cursor: TerminalCursor | null,
  frame: {
    type: string;
    epoch: string;
    start?: number;
    end: number;
    text: string;
  },
): boolean {
  if (
    typeof frame.epoch !== "string" ||
    !Number.isSafeInteger(frame.end) ||
    frame.end < 0
  )
    return false;
  if (frame.type === "snapshot") return true;
  return (
    frame.type === "output" &&
    !!cursor &&
    frame.epoch === cursor.epoch &&
    frame.start === cursor.end &&
    frame.end >= cursor.end
  );
}
