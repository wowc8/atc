import { describe, expect, it } from "vitest";
import {
  acceptTerminalFrame,
  TERMINAL_SCROLLBACK_LINES,
} from "../terminalHistory";

describe("terminal replay", () => {
  it("retains responses longer than the former 5000 row cap", () => {
    expect(TERMINAL_SCROLLBACK_LINES).toBe(100000);
  });
  it("accepts contiguous replay but rejects duplicates and gaps", () => {
    const cursor = { epoch: "reader", end: 20 };
    const frame = {
      type: "output",
      epoch: "reader",
      start: 20,
      end: 40,
      text: "answer",
    };
    expect(acceptTerminalFrame(cursor, frame)).toBe(true);
    expect(acceptTerminalFrame({ epoch: "reader", end: 40 }, frame)).toBe(
      false,
    );
    expect(acceptTerminalFrame({ epoch: "reader", end: 10 }, frame)).toBe(
      false,
    );
    expect(acceptTerminalFrame({ epoch: "old", end: 20 }, frame)).toBe(false);
  });
});
