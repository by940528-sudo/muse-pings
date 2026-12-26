export type Counter = "a" | "b";
export interface CounterWindow {
  start: number;
  resetAt: number;
  counter?: Counter | null;
}
export interface CounterSelection<T> {
  windows: T[];
  unmarked: T[];
}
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
