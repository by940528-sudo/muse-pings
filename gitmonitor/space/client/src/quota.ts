// Shared quota math and formatting for the app and the widget.
// All display times are Asia/Tokyo. The quota tab, the snapshot tab
// and the widget all read the gitmonitor payload through the two
// actions getMonitorView / getSnapshot; the derivations below are
// the client half of that pipeline (curve point lists, pie display
// slices, snapshot block depths) and nothing else — no sample
// streams, no local window cutting, no second aggregation.

import type { ApiResponse } from "./api";
import type { api } from "./api";

export type MonitorView = ApiResponse<typeof api, "getMonitorView">;
export type MonitorWindow = MonitorView["windows"][number];
export type MonitorCounts = MonitorView["counts"];

export type SnapshotData = ApiResponse<typeof api, "getSnapshot">;
export type SnapshotItem = SnapshotData["items"][number];

export type BlockDepth = 0 | 1 | 2;

/** 快照条目全集索引：item id → 条目本体，阻塞链解析用。 */
export type SnapshotIndex = Map<string, SnapshotItem>;

/**
 * 快照条目图：全集索引（id → 条目，含板行条目）＋板行按 ref 的
 * 分组。单子的阻塞关系不在单子自己的 blocked_by 上（那是
 * GitHub 侧的阻塞，当前恒为空），而是经它的板行传递：板行按
 * ref 挂靠到单子/PR（与发布方 _work_status 分组同一把钥匙），
 * 板行的 blocked_by 指向别的板行——阻塞图就是这张图。
 */
export interface SnapshotGraph {
  index: SnapshotIndex;
  /** 板行条目按 ref 分组（ref 与单子/PR 条目的 ref 相同即挂靠）。 */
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

/**
 * 一个条目的直接阻塞层（去重、只含还开着的条目，全页一处口径）：
 * - 单子/PR：自身 blocked_by 指向的条目，加上名下每条开着的板行
 *   所 blocked_by 指向的条目——单子等的是它的行，行等的是这些；
 * - 板行：自身 blocked_by 指向的条目。
 * 子卡片挂的就是这一层，深度也从这一层往下数，两处恒一致。
 *
 * 自依赖不变量（钉死，不许回归）：一个逻辑单元——单子/PR 与它
 * 名下按 ref 挂靠的全部板行——不能依赖自己。同一 ref 组内的边
 * （单子等自己的行、行等同单的另一行、条目 blocked_by 里出现自
 * 己的 id）一律不是阻塞边，在这一处统一剔除：那是同一件活内部
 * 的先后次序，不是「被别的事挡住」。真实回归样本（2026-12-22
 * 用户截图）：ops#848 名下行 7648 的 blocked_by 指向同单行
 * 7632，旧推导把 7632 算成 #848 的阻塞者，页面上就成了 #848 被
 * #848 自己阻塞。跨单的边不受影响：A 的行等 B 的行照常算，B 的
 * 行再等它同单的行也不给 A 的链加深（链上下一节仍按同一函数
 * 逐节过滤）。回归断言在 client/tests/quota-segments.test.ts (h)。
 */
export function directBlockers(
  item: SnapshotItem,
  graph: SnapshotGraph,
): SnapshotItem[] {
  const out = new Map<string, SnapshotItem>();
  const addOpen = (id: string) => {
    const found = graph.index.get(id);
    if (!found || found.state !== "open") return;
    // 自依赖剔除：目标就是条目自己，或目标与条目同属一个 ref 组
    // 且任一侧是板行（＝单子与它自己的行、或同单的两行）→ 不是
    // 阻塞边。不同单子永不共享 ref，所以同 ref 的两个 issue/pull
    // 只可能是同一条目本身，已被 id 判断覆盖。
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

/**
 * 全页唯一的阻塞深度口径（纯函数）：单子/PR 页签的分类计数、列表
 * 行圆点、嵌套子卡片圆点都只许用它算——同一张单子在页面任何位置
 * 的颜色与归属恒一致。深度＝开着的阻塞链的最长长度：
 * - 没有直接阻塞者＝0（未阻塞，绿）；
 * - 直接阻塞者本身不被阻塞＝1（一层阻塞，黄）；
 * - 阻塞者还被阻塞＝更深，≥2 一律记 2（多层阻塞，红）。
 * 链条经 directBlockers 逐层走（单子→板行→板行…，或单子自身
 * blocked_by 指向的条目），path 防环：回头路按深度 0 算、不加深；
 * 条目本身不是 open 时深度恒 0。
 * 分类计数与 payload counts 对齐：三类单子之和＝counts 的
 * open_issues、PR 类＝open_pulls（PR 不走深度、按 kind 分）。
 */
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

/**
 * 板行子卡片的状态标签：行主是成员代号→显示名（谁在干这行）；
 * 在池里（owner 为 pool）或无主→「待接」。
 */
export function boardRowLabel(item: SnapshotItem): string {
  const owner = item.owner;
  if (!owner || owner === "pool") return "待接";
  return memberDisplayName(owner);
}

/**
 * 单子行编号下的状态标签（纯函数，全页一处口径）：数据是发布方
 * 按板行派生的 work_status / work_owners——优先级 doing＞blocked
 * ＞ready＞awaiting_close＞no_row（发布方 _work_status 定）。映射
 * 沿本页签几天前那版的三分口径：
 * - doing → 在干的人（workOwners 逐个显示名、「、」连接）：谁在干；
 * - ready → 有行主显示行主（已派给人、等他开工，如 bai0），
 *   无行主（池行）才「待接」；
 * - awaiting_close →「待关」（行全办完、单子还开着）；
 * - no_row →「待关」（名下已无活行，与老口径 boardState 为空同）；
 * - blocked →「被阻塞」（名下板行被未解阻塞卡住，不是待接）；
 * - 空串/未知 → null（不编造标签）。
 * 是否显示由行组件按阻塞深度再把一道关：单子自身深度 ≥1 时不
 * 显示（老规矩：阻塞单子的这个位置留空），与本函数的取值无关。
 */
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
  /** Hex used for the status dot, hero number and curve stroke. */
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

/**
 * Relative age against the render moment: 刚刚 under a minute,
 * N 分钟前 under an hour, otherwise whole hours floored — never
 * days, so the count can exceed 24 （如 "30 小时前").
 */
export function formatRelative(tsMs: number, now: number): string {
  const diff = now - tsMs;
  if (diff < 60_000) return "刚刚";
  if (diff < 3600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  return `${Math.floor(diff / 3600_000)} 小时前`;
}

/** Minute-granularity countdown for tight spaces (widget captions). */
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

/** bai7 -> 白七, bai10 -> 白十; 系统 actor 显示其职能名。 */
export function memberDisplayName(who: string): string {
  if (who === "clerk") return "文员";
  if (who === "patrol") return "巡查";
  const match = /^bai(\d+)$/.exec(who);
  if (!match) return who;
  return `白${chineseNumeral(Number(match[1]))}`;
}

// ---------------------------------------------------------------------------
// 曲线推导：payload 窗口的分段点列直接就是图上的线——一窗一线，
// 点列吃窗口自带的 segments（每段是 [[epoch 秒， 累计 used], …]，
// 每窗第一段第一点恒为 [窗 start, 0]）。x =（时刻 − 窗 start）/60
// 分钟（0–60），y = used/5000×100%。每段单独成路径：段与段之间
// 断线（缺测断线），绝不跨段连线、绝不补 0、绝不钳平或改点值。
// 周期切片在服务端 getMonitorView 已按档位取尾 N 窗完成；这里的
// slice(-cycles) 只是同一口径的防御性重申（响应窗数 ≤ cycles 时
// 恒等），保证 1 档画出的恒是 8 档的最后一窗。

export interface CurvePoint {
  /** 时刻（epoch 毫秒）＝段点自带的 epoch 秒 ×1000，真值。 */
  ts: number;
  /** 该时刻的累计 used，原样（不钳平、不改值）。 */
  used: number;
}

export interface CurveWindow {
  /** 窗起点（epoch 毫秒），作这条线的键。 */
  startMs: number;
  /** 窗重置时刻（epoch 秒，真值）。 */
  resetAt: number;
  /** 窗总量（发布方真值）。 */
  total: number;
  /** 分段点列：段序与段内点序都与 payload 原样一致，段间不连接。 */
  segments: Array<Array<CurvePoint>>;
}

/**
 * 响应窗口 → 曲线窗：取尾 cycles 个（与服务端切片同口径），逐窗
 * 把 segments 的 [秒， used] 点对换成 {ts 毫秒， used}，其余原样。
 */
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
  /** 时刻（epoch 毫秒）与该时刻的已用（used 原样）：每个点都是
   * payload 的真值点（含段首锚点 [窗 start, 0]，它带 ts、已用
   * 0），触摸读数按横坐标取各窗的值。 */
  ts: number;
  used: number;
}

export interface OverlayWindow {
  /** 窗起点（epoch 毫秒），作这条线的键。 */
  startMs: number;
  /** 每段一条路径：路径之间不产连接点，图上天然断线。 */
  paths: Array<Array<OverlayPoint>>;
  /** 第一次到达 100% 的截断点（所在段下标与 x）；没顶满为 null。
   * 该点是其段路径的最后一个点，圆点画在它上面。 */
  top: { pathIdx: number; x: number } | null;
}

/**
 * 曲线窗 → 绘图窗：逐段把点列映射到 (x 分钟， y 百分比)，每段在
 * 第一次到达 100% 的点处截断（该点保留、其后同段点不再画），截
 * 断只发生在含顶满点的那一段；其余段点列原样。段内不补点、不
 * 外推——线停在每段最后一个真实点处。
 */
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

// ---------------------------------------------------------------------------
// 横坐标读数（悬浮窗）：给定窗内分钟位置 x（0–60），逐窗给出该
// 横坐标处这条线的已用——全部窗都列（8 档即 8 条），按窗起始时间
// 升序（最旧在上、当前窗在下）。取值口径：目标时刻落在某段两
// 个相邻真值点之间时按两点线性插值（读的是画出的线在该横坐标
// 的值）；落在段间缺口（缺测断线处）、或晚于该窗最后一个真实点
// （当前窗还没走到那个分钟）时为 null，悬浮窗显「无数据」，绝不
// 跨段插值、绝不外推编数。用未截断的 CurveWindow 分段取数：顶满
// 后线在图上截断收尾，但已用仍是真值 5000，照常读出。

export interface CrosshairEntry {
  /** 窗起点（epoch 毫秒），悬浮窗按它标清是哪一窗。 */
  startMs: number;
  /** 该横坐标处的已用；无数据为 null。 */
  used: number | null;
  /** 是否当前（最新）窗。 */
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

// ---------------------------------------------------------------------------
// 饼图呈现推导：数据就是 getMonitorView 响应的 pie（所选窗口的
// by_actor 逐窗求和＋恒在的 unattributed 切片）。
// 呈现沿既有约定：按次数倒序取前 7、其余并成「其他」；「未归因」
// 恒为独立切片、永不并入「其他」，哪怕为 0 也保留数据项（值为 0
// 时扇区自然不可见）。成员键是 baiN 代号、显示中文名。

export interface PieSlice {
  /** 原始键（成员代号／"unattributed"／"__other__"）。 */
  key: string;
  /** 显示名。 */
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
