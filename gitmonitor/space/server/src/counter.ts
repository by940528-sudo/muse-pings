// Counter assignment for the two offset core counters.
//
// "a" is the counter /rate_limit reports, "b" the second counter
// only the issues-endpoint probe sees. Their reset phases drift:
// a window re-anchors after idle, so both grids wander across the
// hour together (observed start minutes 15-52, offset ~20 min).
// Splitting by a fixed start-minute line therefore mixes the two
// sets whenever a phase drifts across the line -- the published
// window now carries the counter identity recorded at read time
// (payload window.counter), and that identity is authoritative.
//
// Legacy windows (published before identities were recorded) have
// no counter field. Those are clustered by phase continuity, the
// same lane rule the publisher's panel view uses
// (gitmonitor/panel.py assign_lanes): in reset order, a window
// joins the lane whose last reset it starts at/after (60s slack),
// preferring the lane whose reset phase is closest to its own;
// otherwise it opens a new lane (at most two). Drift is gradual,
// so continuity tracks a grid across any fixed minute line.
// Labeled windows anchor their lane's identity; an unlabeled lane
// takes the remaining identity, and when neither lane is labeled
// the names fall back to the historical phases (a ~ :38, b ~ :20
// start minute) by closest circular distance -- naming only, the
// partition itself never depends on it.

export type Counter = "a" | "b";

export interface CounterWindow {
  start: number; // epoch seconds
  resetAt: number; // epoch seconds
  counter?: Counter | null;
}

const HOUR = 3600;
const SLACK = 60; // seconds; same as panel.py assign_lanes

/** Circular distance between two reset phases, in seconds. */
function phaseDist(a: number, b: number): number {
  const d = Math.abs(a - b) % HOUR;
  return Math.min(d, HOUR - d);
}

interface Lane {
  counter: Counter | null;
  lastReset: number;
}

/**
 * Assign every window to counter "a" or "b". Returns a map from
 * the input window object to its counter. Input need not be
 * sorted; assignment walks in reset order.
 */
export function assignCounters<T extends CounterWindow>(
  windows: readonly T[],
): Map<T, Counter> {
  const sorted = [...windows].sort((x, y) => x.resetAt - y.resetAt);
  const lanes: Lane[] = [];
  const laneOf = new Map<T, Lane>();
  for (const w of sorted) {
    const label = w.counter === "a" || w.counter === "b" ? w.counter : null;
    let best: Lane | null = null;
    for (const lane of lanes) {
      if (label && lane.counter && lane.counter !== label) continue;
      const joins = w.start >= lane.lastReset - SLACK;
      // A labeled window always may join its own counter's lane,
      // even after a phase jump overlaps the previous window.
      // An unlabeled window overlapping both lanes (phase jump)
      // is placed by closest phase rather than opening a third
      // lane -- there are exactly two counters.
      if (!joins && !(label && lane.counter === label) &&
          !(lanes.length >= 2 && !label)) {
        continue;
      }
      if (
        best === null ||
        (label !== null && lane.counter === label && best.counter !== label) ||
        phaseDist(lane.lastReset, w.resetAt) <
          phaseDist(best.lastReset, w.resetAt)
      ) {
        best = lane;
      }
    }
    if (best === null) {
      if (lanes.length >= 2) {
        // Unreachable given the overlap fallback above, except a
        // labeled window whose label conflicts with both lanes
        // (identity recorded wrong upstream): trust the label and
        // attach to the closest-phase lane without renaming it.
        best = lanes.reduce((x, y) =>
          phaseDist(x.lastReset, w.resetAt) <=
          phaseDist(y.lastReset, w.resetAt)
            ? x
            : y,
        );
        laneOf.set(w, best);
        continue;
      }
      best = { counter: label, lastReset: w.resetAt };
      lanes.push(best);
    }
    if (label && best.counter === null) best.counter = label;
    best.lastReset = Math.max(best.lastReset, w.resetAt);
    laneOf.set(w, best);
  }
  // Name unlabeled lanes: one labeled lane leaves the other name;
  // none labeled falls back to historical phase anchors.
  const unlabeled = lanes.filter((l) => l.counter === null);
  if (unlabeled.length === 1) {
    unlabeled[0]!.counter = lanes.some((l) => l.counter === "a") ? "b" : "a";
  } else if (unlabeled.length === 2) {
    const anchorA = 38 * 60;
    const anchorB = 20 * 60;
    const [l0, l1] = unlabeled as [Lane, Lane];
    const straight =
      phaseDist(l0.lastReset, anchorA) + phaseDist(l1.lastReset, anchorB);
    const swapped =
      phaseDist(l0.lastReset, anchorB) + phaseDist(l1.lastReset, anchorA);
    if (straight <= swapped) {
      l0.counter = "a";
      l1.counter = "b";
    } else {
      l0.counter = "b";
      l1.counter = "a";
    }
  }
  const out = new Map<T, Counter>();
  for (const w of windows) {
    const label = w.counter === "a" || w.counter === "b" ? w.counter : null;
    out.set(w, label ?? laneOf.get(w)?.counter ?? "a");
  }
  return out;
}

/** Windows of one counter, in the input's order. */
export function windowsForCounter<T extends CounterWindow>(
  windows: readonly T[],
  counter: Counter,
): T[] {
  const assigned = assignCounters(windows);
  return windows.filter((w) => assigned.get(w) === counter);
}
