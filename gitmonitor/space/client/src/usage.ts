export const WEEK_SECONDS = 7 * 24 * 3600;
export const DAY_SECONDS = 24 * 3600;
export const COLORS = {
  bg: "#0b0e13",
  surface: "#141a22",
  text: "#e8ecf1",
  dim: "#8b98a9",
  border: "#232b36",
  usage: "#f5b83d",
  grid: "rgba(139, 152, 169, 0.38)",
  time: "#7aa2f7",
  sqrt: "#f472b6",
  danger: "#f87171",
  ok: "#34d399",
};
const BAI_CODE = /^bai(\d+)$/;
export function compareCodename(a: string, b: string): number {
  const ma = BAI_CODE.exec(a);
  const mb = BAI_CODE.exec(b);
  if (ma && mb) return Number(ma[1]) - Number(mb[1]);
  if (ma) return -1;
  if (mb) return 1;
  return a < b ? -1 : a > b ? 1 : 0;
}
export function parseResetAt(resetAt: string | null): number | null {
  if (resetAt === null || !/^\d+$/.test(resetAt)) return null;
  const value = Number(resetAt);
  return Number.isSafeInteger(value) ? value : null;
}
export interface HistoryPoint {
  ts: number;
  pct: number;
  reset: number;
}
export interface Segment {
  startPct: number;
  endPct: number;
}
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
  const readings: number[] = [latestPct];
  for (let k = 1; ; k++) {
    const boundary = now - k * DAY_SECONDS;
    if (boundary <= cycleStart) break;
    const value = readingAt(inCycle, boundary);
    if (value !== null) readings.push(value);
  }
  const startValue = readingAt(inCycle, cycleStart);
  if (startValue !== null) readings.push(startValue);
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
