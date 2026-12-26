import type { ApiResponse } from "./api";
import type { api } from "./api";
export type MonitorView = ApiResponse<typeof api, "getMonitorView">;
export type MonitorWindow = MonitorView["windows"][number];
export type MonitorCounts = MonitorView["counts"];
export type SnapshotData = ApiResponse<typeof api, "getSnapshot">;
export type SnapshotItem = SnapshotData["items"][number];
export type BlockDepth = 0 | 1 | 2;
export type SnapshotIndex = Map<string, SnapshotItem>;
export interface SnapshotGraph {
  index: SnapshotIndex;
  rowsByRef: Map<string, SnapshotItem[]>;
}
export function buildSnapshotGraph(items: SnapshotItem[]): SnapshotGraph {
  const index: SnapshotIndex = new Map();
  const rowsByRef = new Map<string, SnapshotItem[]>();
  for (const item of items) {
    index.set(item.id, item);
    if (item.kind === "board") {
      const list = rowsByRef.get(item.ref) ?? [];
      list.push(item);
      rowsByRef.set(item.ref, list);
    }
  }
  return { index, rowsByRef };
}
export function directBlockers(
  item: SnapshotItem,
  graph: SnapshotGraph,
): SnapshotItem[] {
  const out = new Map<string, SnapshotItem>();
  const addOpen = (id: string) => {
    const found = graph.index.get(id);
    if (!found || found.state !== "open") return;
    if (found.id === item.id) return;
    if (
      found.ref === item.ref &&
      (found.kind === "board" || item.kind === "board")
    ) {
      return;
    }
    out.set(found.id, found);
  };
  for (const id of item.blockedBy) addOpen(id);
  if (item.kind === "issue" || item.kind === "pull") {
    for (const row of graph.rowsByRef.get(item.ref) ?? []) {
      if (row.state !== "open") continue;
      for (const id of row.blockedBy) addOpen(id);
    }
  }
  return [...out.values()];
}
export function effectiveBlockDepth(
  item: SnapshotItem,
  graph: SnapshotGraph,
  path: ReadonlySet<string> = new Set(),
): BlockDepth {
  if (item.state !== "open") return 0;
  let deepest = -1;
  for (const blocker of directBlockers(item, graph)) {
    let d: number;
    if (path.has(blocker.id)) {
      d = 0;
    } else {
      const next = new Set(path);
      next.add(blocker.id);
      d = effectiveBlockDepth(blocker, graph, next);
    }
    if (d > deepest) deepest = d;
  }
  if (deepest < 0) return 0;
  return deepest >= 1 ? 2 : 1;
}
export function boardRowLabel(item: SnapshotItem): string {
  const owner = item.owner;
  if (!owner || owner === "pool") return "待接";
  return memberDisplayName(owner);
}
export function workStatusLabel(item: SnapshotItem): string | null {
  switch (item.workStatus) {
    case "doing":
      return item.workOwners.length > 0
        ? item.workOwners.map(memberDisplayName).join("、")
        : null;
    case "ready":
      return item.workOwners.length > 0
        ? item.workOwners.map(memberDisplayName).join("、")
        : "待接";
    case "blocked":
      return "被阻塞";
    case "awaiting_close":
    case "no_row":
      return "待关";
    default:
      return null;
  }
}
export const POOL_LIMIT = 5000;
export type Level = "ok" | "warn" | "alert";
export interface LevelInfo {
  level: Level;
  label: string;
  color: string;
}
export function levelOf(remaining: number): LevelInfo {
  if (remaining <= 0) return { level: "alert", label: "已经打满", color: "#f87171" };
  const frac = remaining / POOL_LIMIT;
  if (frac <= 0.2) return { level: "alert", label: "余量告急", color: "#f87171" };
  if (frac <= 0.5) return { level: "warn", label: "消耗过半", color: "#f5b83d" };
  return { level: "ok", label: "余量充足", color: "#34d399" };
}
const clockFmt = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Tokyo",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const dayClockFmt = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Tokyo",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const fullFmt = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Tokyo",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
export function formatClock(ts: number): string {
  return clockFmt.format(new Date(ts));
}
export function formatDayClock(ts: number): string {
  return dayClockFmt.format(new Date(ts));
}
export function formatFull(ts: number): string {
  return fullFmt.format(new Date(ts));
}
export function formatCountdown(ms: number): string {
  const totalSec = Math.max(0, Math.round(ms / 1000));
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  if (min >= 60) return `${Math.floor(min / 60)} 小时 ${min % 60} 分`;
  if (min > 0) return `${min} 分 ${sec} 秒`;
  return `${sec} 秒`;
}
export function formatRelative(tsMs: number, now: number): string {
  const diff = now - tsMs;
  if (diff < 60_000) return "刚刚";
  if (diff < 3600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  return `${Math.floor(diff / 3600_000)} 小时前`;
}
export function formatCountdownShort(ms: number): string {
  const min = Math.max(0, Math.round(ms / 60_000));
  if (min >= 60) return `约 ${Math.floor(min / 60)} 小时 ${min % 60} 分`;
  if (min > 0) return `约 ${min} 分钟`;
  return "不足 1 分钟";
}
const CN_DIGITS = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九"];
function chineseNumeral(n: number): string {
  if (n < 10) return CN_DIGITS[n] ?? String(n);
  if (n < 20) return `十${n % 10 === 0 ? "" : (CN_DIGITS[n % 10] ?? "")}`;
  if (n < 100) {
    return `${CN_DIGITS[Math.floor(n / 10)] ?? ""}十${n % 10 === 0 ? "" : (CN_DIGITS[n % 10] ?? "")}`;
  }
  return String(n);
}
export function memberDisplayName(who: string): string {
  if (who === "clerk") return "文员";
  if (who === "patrol") return "巡查";
  const match = /^bai(\d+)$/.exec(who);
  if (!match) return who;
  return `白${chineseNumeral(Number(match[1]))}`;
}
export interface CurvePoint {
  ts: number;
  used: number;
}
export interface CurveWindow {
  startMs: number;
  resetAt: number;
  total: number;
  segments: Array<Array<CurvePoint>>;
}
export function curveWindowsFromView(
  windows: MonitorWindow[],
  cycles: number,
): CurveWindow[] {
  return windows.slice(-cycles).map((w) => ({
    startMs: w.start * 1000,
    resetAt: w.resetAt,
    total: w.total,
    segments: w.segments.map((run) =>
      run.map(([sec, used]) => ({ ts: sec * 1000, used })),
    ),
  }));
}
export interface OverlayPoint {
  x: number;
  y: number;
  ts: number;
  used: number;
}
export interface OverlayWindow {
  startMs: number;
  paths: Array<Array<OverlayPoint>>;
  top: { pathIdx: number; x: number } | null;
}
export function buildWindows(windows: CurveWindow[]): OverlayWindow[] {
  return windows.map((w) => {
    let top: OverlayWindow["top"] = null;
    const paths = w.segments.map((run, pathIdx) => {
      const points: Array<OverlayPoint> = run.map((p) => ({
        x: Math.min(60, Math.max(0, (p.ts - w.startMs) / 60_000)),
        y: (p.used / POOL_LIMIT) * 100,
        ts: p.ts,
        used: p.used,
      }));
      const topIdx = points.findIndex((p) => p.y >= 100);
      if (topIdx < 0) return points;
      if (top == null) {
        const cutPoint = points[topIdx];
        if (cutPoint) top = { pathIdx, x: cutPoint.x };
      }
      return points.slice(0, topIdx + 1);
    });
    return { startMs: w.startMs, paths, top };
  });
}
export interface CrosshairEntry {
  startMs: number;
  used: number | null;
  isCurrent: boolean;
}
export function crosshairEntries(
  windows: CurveWindow[],
  xMinutes: number,
): CrosshairEntry[] {
  const sorted = [...windows].sort((a, b) => a.startMs - b.startMs);
  return sorted.map((w, i) => {
    const targetMs = w.startMs + xMinutes * 60_000;
    let used: number | null = null;
    for (const run of w.segments) {
      const first = run[0];
      const last = run[run.length - 1];
      if (!first || !last || targetMs < first.ts || targetMs > last.ts) continue;
      for (let k = 0; k < run.length; k++) {
        const p = run[k]!;
        if (p.ts === targetMs) {
          used = p.used;
          break;
        }
        const next = run[k + 1];
        if (next && p.ts < targetMs && targetMs < next.ts) {
          used =
            p.used +
            ((next.used - p.used) * (targetMs - p.ts)) / (next.ts - p.ts);
          break;
        }
      }
      break;
    }
    return { startMs: w.startMs, used, isCurrent: i === sorted.length - 1 };
  });
}
export interface PieSlice {
  key: string;
  name: string;
  value: number;
  kind: "item" | "other" | "unattributed";
}
export function pieDisplaySlices(
  pie: Array<{ key: string; count: number }>,
): PieSlice[] {
  const unattributedEntry = pie.find((b) => b.key === "unattributed");
  const rest = pie
    .filter((b) => b.key !== "unattributed")
    .map((b) => ({ key: b.key, count: Math.round(b.count) }))
    .sort((a, b) => b.count - a.count);
  const out: PieSlice[] = rest.slice(0, 7).map((b) => ({
    key: b.key,
    name: memberDisplayName(b.key),
    value: b.count,
    kind: "item",
  }));
  const tail = rest.slice(7);
  if (tail.length) {
    out.push({
      key: "__other__",
      name: "其他",
      value: tail.reduce((sum, b) => sum + b.count, 0),
      kind: "other",
    });
  }
  out.push({
    key: "unattributed",
    name: "未归因",
    value: Math.round(unattributedEntry?.count ?? 0),
    kind: "unattributed",
  });
  return out;
}
