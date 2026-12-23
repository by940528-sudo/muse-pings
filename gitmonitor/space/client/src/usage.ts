// Pure client-side computations for the 用量 tab, ported from the
// usage panel (its usage.ts) under the MERGE-PLAN.md contract: the
// tab reads the mirrored snapshot + history through getUsageData
// and does every calculation here — no AI, no server-side math.
// Member display names come from quota.ts (memberDisplayName,
// generated from the codename, never a lookup table).

export const WEEK_SECONDS = 7 * 24 * 3600;
export const DAY_SECONDS = 24 * 3600;

/** Dark-panel palette (identical values to theme.css's tokens;
 *  the usage rows use literal colors like the panel does). */
export const COLORS = {
  bg: "#0b0e13",
  surface: "#141a22",
  text: "#e8ecf1",
  dim: "#8b98a9",
  border: "#232b36",
  usage: "#f5b83d",
  /** Reference ticks at 1/7…6/7 of the week: the dim grey at
   *  moderate opacity — clearly visible against the dark card
   *  without reading as a gridline. */
  grid: "rgba(139, 152, 169, 0.38)",
  time: "#7aa2f7",
  sqrt: "#f472b6",
  danger: "#f87171",
  ok: "#34d399",
};

const BAI_CODE = /^bai(\d+)$/;

/**
 * Natural codename order for the member rows: bai codenames first,
 * ordered by their number (bai2 before bai10), then every other
 * codename in plain alphabetical order.
 */
export function compareCodename(a: string, b: string): number {
  const ma = BAI_CODE.exec(a);
  const mb = BAI_CODE.exec(b);
  if (ma && mb) return Number(ma[1]) - Number(mb[1]);
  if (ma) return -1;
  if (mb) return 1;
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Parse a snapshot row's raw reset_at string into epoch seconds.
 * Only a pure-digit string parses; "unknown", null, and anything
 * else yield null (the caller then draws no time marker).
 */
export function parseResetAt(resetAt: string | null): number | null {
  if (resetAt === null || !/^\d+$/.test(resetAt)) return null;
  const value = Number(resetAt);
  return Number.isSafeInteger(value) ? value : null;
}

// ---------- member history: recent-day segments ----------

/** One point of a member's usage history series. */
export interface HistoryPoint {
  ts: number;
  pct: number;
  reset: number;
}

/**
 * Merge one member's real history records with their seed records
 * into a single ascending series. The boundary is the earliest real
 * record's ts: seed records before that boundary are kept, seed
 * records at or after it are dropped (real data takes over from
 * there). With no real records the whole seed series is used; with
 * no seed records the whole real series is used.
 */
export function mergeMemberSeries<T extends HistoryPoint>(
  real: readonly T[],
  seed: readonly T[],
): T[] {
  const sortedReal = [...real].sort((a, b) => a.ts - b.ts);
  const sortedSeed = [...seed].sort((a, b) => a.ts - b.ts);
  const firstReal = sortedReal[0];
  if (!firstReal) return sortedSeed;
  if (sortedSeed.length === 0) return sortedReal;
  const keptSeed = sortedSeed.filter((r) => r.ts < firstReal.ts);
  return [...keptSeed, ...sortedReal].sort((a, b) => a.ts - b.ts);
}

/** One segment of a member's bar: a stretch of fill between two
 *  neighbouring window boundaries, in percent of the weekly
 *  limit. Segments carry no day number — the first (leftmost)
 *  segment is simply the most recent 24 hours. */
export interface Segment {
  /** left edge, percent */
  startPct: number;
  /** right edge, percent (the series' latest pct for the final,
   *  oldest segment) */
  endPct: number;
}

/** The pct reading at a moment inside the cycle: the in-cycle
 *  record nearest to `at`, or null when the nearest record is
 *  more than 24 hours away (the data is too sparse to say
 *  anything about that moment). */
function readingAt(
  inCycle: readonly { ts: number; pct: number }[],
  at: number,
): number | null {
  let best: { ts: number; pct: number } | null = null;
  let bestDist = Infinity;
  for (const r of inCycle) {
    const dist = Math.abs(r.ts - at);
    if (dist < bestDist) {
      bestDist = dist;
      best = r;
    }
  }
  if (!best || bestDist > DAY_SECONDS) return null;
  return best.pct;
}

/**
 * The bar's segments for the current cycle, counted backwards
 * from `now` — the caller passes the member's stamp time, not
 * the viewing moment (MERGE-PLAN rule 7): the series' readings
 * are stamp readings, so the windows must be anchored where the
 * latest reading actually stands. Segment 1, the leftmost, is
 * the consumption of the 24 hours up to the stamp; segment 2 is
 * the 24 hours before that; and so on. A segment's length is
 * the used-percent increase across its 24-hour window: the
 * reading at each window boundary is the in-cycle record
 * nearest to that moment, differenced against the next boundary.
 *
 * Window boundaries step back from `now` in 24-hour strides and
 * never cross the cycle start (reset − 7 days): the walk stops
 * there and the final, oldest segment is floored at the cycle
 * start, whose reading is likewise the in-cycle record nearest
 * to it. A boundary whose nearest record is more than 24 hours
 * away forms no segment of its own — its window merges into the
 * neighbouring one. A window with zero increase likewise forms
 * no segment. The segments tile the fill from 0 to the series'
 * latest pct exactly: the oldest segment always ends at the
 * latest pct, so the lengths sum to the current pct. A cycle
 * younger than 24 hours has a single segment — everything used
 * since the cycle began.
 */
export function recentSegments(
  series: readonly { ts: number; pct: number }[],
  reset: number,
  now: number,
): Segment[] {
  if (series.length === 0 || !Number.isFinite(reset)) return [];
  const sorted = [...series].sort((a, b) => a.ts - b.ts);
  const latest = sorted[sorted.length - 1];
  if (!latest) return [];
  const latestPct = latest.pct;
  if (latestPct <= 0) return [];
  const cycleStart = reset - WEEK_SECONDS;
  const inCycle = sorted.filter((r) => r.ts >= cycleStart && r.ts < reset);
  // Readings at the window boundaries, newest first: the reading
  // at `now` is the series' latest pct by construction; then one
  // reading per 24-hour stride back, down to the cycle start.
  const readings: number[] = [latestPct];
  for (let k = 1; ; k++) {
    const boundary = now - k * DAY_SECONDS;
    if (boundary <= cycleStart) break;
    const value = readingAt(inCycle, boundary);
    if (value !== null) readings.push(value);
  }
  const startValue = readingAt(inCycle, cycleStart);
  if (startValue !== null) readings.push(startValue);
  // Segment edges in fill space: each older reading becomes an
  // edge at (latest − reading). Drop edges at or outside the
  // fill's ends (a zero-increase window repeats its neighbour's
  // edge and dedupes away), sort ascending, then tile.
  const edgeSet = new Set<number>();
  for (const value of readings) {
    const edge = latestPct - value;
    if (edge > 0 && edge < latestPct) edgeSet.add(edge);
  }
  const edges = [...edgeSet].sort((a, b) => a - b);
  const segments: Segment[] = [];
  let start = 0;
  for (const edge of edges) {
    segments.push({ startPct: start, endPct: edge });
    start = edge;
  }
  segments.push({ startPct: start, endPct: latestPct });
  return segments;
}
