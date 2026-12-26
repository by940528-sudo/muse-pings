// Counter assignment for the two offset core counters.
//
// "a" is the counter /rate_limit reports, "b" the second counter
// only the issues-endpoint probe sees. Their reset phases drift:
// a window re-anchors after idle, so both grids wander across the
// hour together. The ONLY trustworthy identity is the one the
// publisher recorded at read time (payload window.counter).
//
// A window without that mark is broken data (identity conflict
// upstream — the publisher warns about it in payload.warnings),
// never something to guess at: phase clustering used to assign
// unmarked windows by continuity, which silently mixed the two
// sets whenever a phase jumped. Unmarked windows are now
// isolated — excluded from both counters — and counted so the
// caller can report them through the diagnostics channel.

export type Counter = "a" | "b";

export interface CounterWindow {
  start: number; // epoch seconds
  resetAt: number; // epoch seconds
  counter?: Counter | null;
}

export interface CounterSelection<T> {
  /** Windows carrying exactly this counter's mark, input order. */
  windows: T[];
  /** Windows with no counter mark, isolated from both sets. */
  unmarked: T[];
}

/** Split one counter's marked windows out; unmarked isolated. */
export function selectCounterWindows<T extends CounterWindow>(
  windows: readonly T[],
  counter: Counter,
): CounterSelection<T> {
  const selected: T[] = [];
  const unmarked: T[] = [];
  for (const w of windows) {
    if (w.counter === counter) selected.push(w);
    else if (w.counter !== "a" && w.counter !== "b") unmarked.push(w);
  }
  return { windows: selected, unmarked };
}
