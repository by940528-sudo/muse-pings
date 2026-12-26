import {
createContext,
useCallback,
useContext,
useEffect,
useMemo,
useRef,
useState,
type ReactNode,
} from "react";
import { useIsFetching, useQuery } from "@tanstack/react-query";
import {
CartesianGrid,
Cell,
Line,
LineChart,
Pie,
PieChart,
ReferenceDot,
ReferenceLine,
ResponsiveContainer,
Sector,
XAxis,
YAxis,
} from "recharts";
import { SafeAreaTopScrim } from "@hatch/space-sdk/client";
import { api, type ApiResponse } from "./api";
import {
COLORS,
WEEK_SECONDS,
compareCodename,
parseResetAt,
recentSegments,
type Segment,
} from "./usage";
import {
boardRowLabel,
buildSnapshotGraph,
buildWindows,
crosshairEntries,
curveWindowsFromView,
directBlockers,
effectiveBlockDepth,
formatRelative,
memberDisplayName,
pieDisplaySlices,
POOL_LIMIT,
workStatusLabel,
type BlockDepth, type CurveWindow,
type MonitorView,
type SnapshotGraph,
type SnapshotItem
} from "./quota";

const REFETCH_MS = 5 * 60_000;

/** 查询失败自动重试（指数退避封顶 30 秒）：有缓存时页面继续
 * 显缓存＋陈旧徽标、后台自愈，不靠人点重试；无缓存才显失败态
 * 与手动重试按钮。全部查询共用这一份口径。 */
const QUERY_RETRY = {
  retry: 3,
  retryDelay: (attempt: number) => Math.min(30_000, 1000 * 2 ** attempt),
} as const;

/** 错误但有缓存时的陈旧徽标：数据是上一次成功的、正在自动重试。 */
function StaleBadge() {
  return (
    <span
      className="mb-2 inline-block rounded-full border px-2 py-0.5 font-mono text-xs"
      style={{ color: YELLOW, borderColor: YELLOW }}
      role="status"
    >
      数据陈旧 · 自动重试中
    </span>
  );
}

type Diagnostic = { code: string; detail: string; count: number };
type PayloadWarning = {
  code: string;
  detail: string;
  pool: string | null;
  resetAt: number | null;
  severity: string;
};

/** 诊断通道的页面出口：服务端隔离/自动修复计数与 payload
 * warnings 原样显一行小字——坏数据被隔离不等于没发生。 */
function DiagnosticsLine({
  diagnostics,
  warnings,
}: {
  diagnostics?: readonly Diagnostic[];
  warnings?: readonly PayloadWarning[];
}) {
  const parts = [
    ...(warnings ?? []).map((w) => `${w.code}: ${w.detail}`),
    ...(diagnostics ?? []).map((d) => `${d.code}×${d.count} ${d.detail}`),
  ];
  if (parts.length === 0) return null;
  return (
    <p className="mb-2 font-mono text-xs break-words" style={{ color: YELLOW }} role="status">
      {parts.join("；")}
    </p>
  );
}

// 用量面板配色（与 theme.css 令牌同源，图表侧需要字面值时用这组常量）。
const BLUE = "#7aa2f7";
const GREEN = "#34d399";
const YELLOW = "#f5b83d";
const PINK = "#f472b6";
const RED = "#f87171";
const DIM = "#8b98a9";

const PIE_COLORS = [BLUE, GREEN, YELLOW, PINK, "#a78bfa", "#22d3ee", RED, "#a3e635"];
const OTHER_COLOR = "#64748b";
/** 「未归因」切片的灰：与「其他」的深石板灰拉开明度，一眼能分。 */
const UNATTRIBUTED_COLOR = "#9ca3af";

/** 全页共享的周期档位：数字 = 最近 N 个重置周期（窗），同时
 * 控制叠加图画几条窗口线与消耗构成饼图的统计跨度。 */
const CYCLES = [8, 1] as const;

type Cycles = (typeof CYCLES)[number];

/** 两个偏移重置计数器分开看（切换样式同周期档位）：a 是
 * /rate_limit 报的 core 计数器，b 是 issues 响应头的第二计数器。 */
const COUNTERS = [
  { key: "a", label: "计数器A" },
  { key: "b", label: "计数器B" },
] as const;

type Counter = (typeof COUNTERS)[number]["key"];

type Tab = "usage" | "quota" | "world" | "intervention";

const TABS: Array<{ key: Tab; label: string; icon: ReactNode }> = [
  {
    key: "world",
    label: "单子和 PR",
    icon: (
      <>
        <circle cx="5" cy="6" r="3" />
        <path d="M5 9v12" />
        <circle cx="19" cy="18" r="3" />
        <path d="m15 9-3-3 3-3" />
        <path d="M12 6h5a2 2 0 0 1 2 2v7" />
      </>
    ),
  },
  {
    key: "usage",
    label: "用量",
    icon: (
      <>
        <path d="m12 14 4-4" />
        <path d="M3.34 19a10 10 0 1 1 17.32 0" />
      </>
    ),
  },
  {
    key: "quota",
    label: "git 余量",
    icon: (
      <>
        <path d="M3 3v16a2 2 0 0 0 2 2h16" />
        <path d="m7 14 4-4 4 3 5-6" />
      </>
    ),
  },
  {
    key: "intervention",
    label: "人工介入",
    icon: <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />,
  },
];

/**
 * 全页共享的刷新信号：顶部栏的刷新按钮只递增计数，当前页签的
 * 数据组件各自订阅这个计数、变化时调自己的 refetch 重新取数——
 * 不整页重载，页签与滚动位置都原样保留。新页面只要在外壳里
 * 渲染、用 useRefreshRefetch 接上自己的 refetch 就自动带刷新。
 */
interface RefreshSignal {
  refreshNonce: number;
  isRefreshing: boolean;
  triggerRefresh: () => void;
}

const RefreshContext = createContext<RefreshSignal | null>(null);

function useRefreshSignal(): RefreshSignal {
  const ctx = useContext(RefreshContext);
  if (!ctx) throw new Error("useRefreshSignal 必须在 RefreshProvider 内使用");
  return ctx;
}

function RefreshProvider({ children }: { children: ReactNode }) {
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const fetching = useIsFetching();
  const triggerRefresh = useCallback(() => {
    setIsRefreshing(true);
    setRefreshNonce((n) => n + 1);
  }, []);
  // 刷新中且在途请求全部落定后收起转圈（留一拍让最后一次请求
  // 的状态先刷完）；另设 10 秒兜底，信号异常时按钮不永久卡住。
  useEffect(() => {
    if (!isRefreshing || fetching > 0) return;
    const timer = setTimeout(() => setIsRefreshing(false), 400);
    return () => clearTimeout(timer);
  }, [isRefreshing, fetching]);
  useEffect(() => {
    if (!isRefreshing) return;
    const timer = setTimeout(() => setIsRefreshing(false), 10_000);
    return () => clearTimeout(timer);
  }, [isRefreshing, refreshNonce]);
  const value = useMemo(
    () => ({ refreshNonce, isRefreshing, triggerRefresh }),
    [refreshNonce, isRefreshing, triggerRefresh],
  );
  return <RefreshContext.Provider value={value}>{children}</RefreshContext.Provider>;
}

/**
 * 把一个查询的 refetch 接到共享刷新信号上：计数变化（且不是
 * 本组件挂载时看到的初始值）时重新取数一次。挂载在刷新之后
 * 的组件不会被补触发——它挂载本身就会取最新数据。
 */
function useRefreshRefetch(refetch: () => Promise<unknown>) {
  const { refreshNonce } = useRefreshSignal();
  const refetchRef = useRef(refetch);
  useEffect(() => {
    refetchRef.current = refetch;
  }, [refetch]);
  const seenNonceRef = useRef(refreshNonce);
  useEffect(() => {
    if (seenNonceRef.current === refreshNonce) return;
    seenNonceRef.current = refreshNonce;
    void refetchRef.current();
  }, [refreshNonce]);
}

/**
 * 顶部栏右上角的刷新按钮（lucide refresh-cw 图标＋「刷新」字样）。
 * 只出现在桌面端：外层顶部栏带 .app-topbar 类，theme.css 里用
 * (hover: hover) and (pointer: fine) 媒体查询控制整栏显隐——
 * 手机/触屏端整栏不渲染占位（手机有下拉刷新）。
 */
function RefreshButton() {
  const { triggerRefresh, isRefreshing } = useRefreshSignal();
  return (
    <button
      type="button"
      onClick={triggerRefresh}
      disabled={isRefreshing}
      aria-label="刷新当前页数据"
      title="刷新当前页数据"
      className="flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-sm text-[var(--dim)] transition-colors hover:text-[var(--text)] disabled:opacity-60"
    >
      <svg
        aria-hidden
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={isRefreshing ? "animate-spin" : undefined}
      >
        <path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" />
        <path d="M21 3v5h-5" />
        <path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" />
        <path d="M8 16H3v5" />
      </svg>
      <span>刷新</span>
    </button>
  );
}

/**
 * 应用共享外壳：顶部栏（右上角刷新按钮，桌面端才显示）＋内容区
 * ＋底部页签栏，并向整棵树提供共享刷新信号。以后新增页签只需
 * 在这个外壳里渲染、把自己的 refetch 接到刷新信号上，就自动
 * 带上同一个刷新按钮，不必逐页再写。
 */
function AppShell({
  tab,
  onTabChange,
  children,
}: {
  tab: Tab;
  onTabChange: (tab: Tab) => void;
  children: ReactNode;
}) {
  return (
    <RefreshProvider>
      <div className="min-h-screen bg-[var(--bg)]">
        <SafeAreaTopScrim backgroundColor="var(--bg)" />
        <header className="app-topbar sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--bg)]">
          <div className="mx-auto flex w-full max-w-4xl items-center justify-end px-4 py-2">
            <RefreshButton />
          </div>
        </header>
        <main className="mx-auto w-full max-w-4xl px-4 pb-28 text-[var(--text)]">
          {children}
        </main>
        <TabBar tab={tab} onChange={onTabChange} />
      </div>
    </RefreshProvider>
  );
}

/**
 * 底部页签栏：app 式固定栏，三个页签只用线性图标不用文字（文字
 * 只留作无障碍名）。样式按全页既有模式——底色用卡片面、顶部
 * 1px 边线；选中图标亮黄、未选中次灰。栏体带 pb-safe 适配手机
 * 安全区，页面内容底部留白避开栏高。
 */
function TabBar({ tab, onChange }: { tab: Tab; onChange: (tab: Tab) => void }) {
  return (
    <nav
      aria-label="页签"
      className="pb-safe fixed inset-x-0 bottom-0 z-20 border-t border-[var(--border)] bg-[var(--surface)]"
    >
      <div className="mx-auto flex w-full max-w-4xl">
        {TABS.map((t) => {
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              aria-label={t.label}
              aria-current={active ? "page" : undefined}
              onClick={() => onChange(t.key)}
              className="flex flex-1 items-center justify-center py-3"
              style={{ color: active ? YELLOW : "var(--dim)" }}
            >
              <svg
                aria-hidden
                width="24"
                height="24"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                {t.icon}
              </svg>
            </button>
          );
        })}
      </div>
    </nav>
  );
}

const TAB_STORAGE_KEY = "git-jian-kong:tab";

function initialTab(): Tab {
  try {
    const saved = window.sessionStorage.getItem(TAB_STORAGE_KEY);
    return saved === "quota" || saved === "world" || saved === "usage" || saved === "intervention"
      ? saved
      : "world";
  } catch {
    return "world";
  }
}

export function App() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  // 进入空间即把四个页签的数据全部拉一遍（与各页签组件共用同一
  // 份查询缓存），切到任何页签都是现成的新数据，不必等它自己
  // 加载；之后仍按 5 分钟节奏自动重拉，与页签是否打开无关。
  useQuery({
    queryKey: ["usage-data"],
    queryFn: () => api.getUsageData({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useQuery({
    queryKey: ["monitor-view", 8, "b"],
    queryFn: () => api.getMonitorView({ cycles: 8, counter: "b" }),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useQuery({
    queryKey: ["world"],
    queryFn: () => api.getSnapshot({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useQuery({
    queryKey: ["intervention"],
    queryFn: () => api.getInterventionSeries({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  // 当前页签存进会话存储：整页重载（下拉刷新）后恢复到刷新前
  // 所在的页签，而不是跳回第一个；首次打开默认第一页签「单子和 PR」。
  const [tab, setTab] = useState<Tab>(initialTab);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(TAB_STORAGE_KEY, tab);
    } catch {
      // 存储不可用时只是重载不恢复页签，不影响使用。
    }
  }, [tab]);

  return (
    <AppShell tab={tab} onTabChange={setTab}>
      {tab === "usage" ? <UsageTab /> : null}
      {tab === "quota" ? <QuotaTab /> : null}
      {tab === "world" ? <WorldSection now={now} /> : null}
      {tab === "intervention" ? <InterventionTab now={now} /> : null}
    </AppShell>
  );
}

// ---------------------------------------------------------------------------
// git 余量页签：周期控制行＋每小时用量叠加图＋（有数据时）
// 消耗构成饼图（成员维度）。每个周期档位只发一次 getMonitorView 查询：
// 曲线、饼图、总数全部从这一个响应推导（与发布方 panel view 一次
// 推导同构）——服务端已按档位取尾 N 窗、逐窗求和出 pie 与 counts，
// 客户端只把窗口 segments 换成绘图点列、把 pie 换成呈现切片。

function QuotaTab() {
  const [cycles, setCycles] = useState<Cycles>(8);
  // 默认停在计数器B（ops#1112 用户亲示）；计数器无本地记忆，手动切换不持久化。
  const [counter, setCounter] = useState<Counter>("b");

  const view = useQuery({
    queryKey: ["monitor-view", cycles, counter],
    queryFn: () => api.getMonitorView({ cycles, counter }),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useRefreshRefetch(view.refetch);
  const data = view.data;
  // 坏窗（无标记/负未归因）由服务端隔离并经 diagnostics 上报，
  // 好窗照常出图；查询本身失败且有缓存时显陈旧徽标、自动重试，
  // 无缓存才显失败态（见下方渲染分支）。
  // 曲线窗＝响应窗口的 segments 原样换算（curveWindowsFromView）：
  // 一窗一线、段间断线，点值一个不动。available 为 false 或窗口
  // 为空时无窗可画，走既有无数据文案。
  const curveWindows = useMemo(
    () => (data?.available ? curveWindowsFromView(data.windows, cycles) : []),
    [data, cycles],
  );

  return (
    <>
        <section className="pt-5">
          <div className="flex flex-nowrap items-center gap-1.5">
            <div
              role="group"
              aria-label="周期数"
              className="flex shrink-0 overflow-hidden rounded-lg border border-[var(--border)]"
            >
              {CYCLES.map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={cycles === n}
                  onClick={() => setCycles(n)}
                  className={`px-2 py-1.5 font-mono text-sm whitespace-nowrap ${
                    cycles === n
                      ? "bg-[var(--raised)] font-semibold text-[var(--text)]"
                      : "bg-[var(--surface)] text-[var(--dim)]"
                  }`}
                >
                  {n}
                </button>
              ))}
            </div>
            <div
              role="group"
              aria-label="计数器"
              className="flex shrink-0 overflow-hidden rounded-lg border border-[var(--border)]"
            >
              {COUNTERS.map((c) => (
                <button
                  key={c.key}
                  type="button"
                  aria-pressed={counter === c.key}
                  onClick={() => setCounter(c.key)}
                  className={`px-2 py-1.5 text-sm whitespace-nowrap ${
                    counter === c.key
                      ? "bg-[var(--raised)] font-semibold text-[var(--text)]"
                      : "bg-[var(--surface)] text-[var(--dim)]"
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </div>

          {view.error && view.data ? <StaleBadge /> : null}
          <DiagnosticsLine diagnostics={data?.diagnostics} warnings={data?.warnings} />
          {view.isPending ? (
            <p className="py-14 text-center font-mono text-sm text-[var(--dim)]">读取中…</p>
          ) : view.error && !view.data ? (
            <div className="py-14 text-center">
              <p className="text-sm text-[var(--dim)]">读取失败</p>
              <button
                type="button"
                onClick={() => view.refetch()}
                className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm"
              >
                重试
              </button>
            </div>
          ) : curveWindows.length === 0 ? (
            <p className="py-14 text-center text-sm text-[var(--dim)]">暂无数据</p>
          ) : (
            <OverlayChart windows={curveWindows} />
          )}
        </section>

        <BreakdownSection cycles={cycles} data={data} />
    </>
  );
}

// ---------------------------------------------------------------------------
// 每小时用量叠加图：一窗一线，点列直接吃窗口自带的 segments——
// x =（点时刻 − 窗 start）/60 分钟（0–60），y = used / 5000 × 100%。
// 每段单独成一条路径：段与段之间断线（缺测断线），绝不跨段连
// 线、绝不补 0、绝不钳平或改点值。所有线一律同样黄色、线性
// 插值（与横坐标读数/标记点同口径，平滑曲线会让标记点偏离
// 线面）、同样 2px 线宽；当前（最新）窗口全不透明，历史
// 窗口越旧透明度越低。浅色虚线对角线是匀速消耗参照：线在虚线
// 之上 = 烧得比平均快。每条线的收尾：第一次到达 100% 的段在该
// 点截断、只在截断点画一个同色圆点；没顶满的段一律画到其最后
// 一个真实点为止，不外推（画法不变量见 quota.ts buildWindows
// 上方注释）。

function OverlayChart({ windows: curveWindows }: { windows: CurveWindow[] }) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const scrubbingRef = useRef(false);
  // 传入的窗就是当前档位范围内的全部窗、全部画出——线图画出的
  // 窗集合与饼图聚合的窗集合是同一组（同一个 getMonitorView
  // 响应），不存在第二套选窗。
  const windows = useMemo(() => buildWindows(curveWindows), [curveWindows]);
  const chartData = useMemo(() => {
    const rows = new Map<number, Record<string, number>>();
    windows.forEach((w, i) => {
      w.paths.forEach((path, j) => {
        for (const p of path) {
          const row = rows.get(p.x) ?? { x: p.x };
          row[`w${i}p${j}`] = p.y;
          rows.set(p.x, row);
        }
      });
    });
    return [...rows.values()].sort((a, b) => (a["x"] ?? 0) - (b["x"] ?? 0));
  }, [windows]);
  // 横坐标读数：按住/点/鼠标悬停只定横坐标位置（窗内第几分钟，
  // 吸附到整分钟），不再吸最近的单个点。悬浮窗列出该横坐标处
  // 每一条线（每一窗）的值，全部窗都列、按窗起始时间升序，标清
  // 各窗起始时间与已用（取值口径见 quota.ts crosshairEntries：
  // 段内插值、缺口与未到时刻显无数据）。松手保留，再按换位置；
  // 顶部一行读数同源：当前窗在该横坐标的已用。
  const [selectedX, setSelectedX] = useState<number | null>(null);
  const entries = useMemo(
    () => (selectedX != null ? crosshairEntries(curveWindows, selectedX) : []),
    [curveWindows, selectedX],
  );
  const currentEntry = entries[entries.length - 1];

  // 点图外/别处关闭悬浮窗（图内指针由下方 onPointerDown 定位置）。
  useEffect(() => {
    if (selectedX == null) return;
    const onDocPointerDown = (e: PointerEvent) => {
      const wrap = wrapRef.current;
      if (wrap && e.target instanceof Node && !wrap.contains(e.target)) {
        setSelectedX(null);
      }
    };
    document.addEventListener("pointerdown", onDocPointerDown, true);
    return () =>
      document.removeEventListener("pointerdown", onDocPointerDown, true);
  }, [selectedX]);

  if (windows.length === 0) {
    return (
      <p className="py-14 text-center text-sm text-[var(--dim)]">暂无数据</p>
    );
  }
  const maxRank = windows.length - 2; // 最旧一条旧窗口的 rank

  // 绘图区像素范围取网格元素实际位置（横线在 y=0 与 y=100 两处、
  // 贯穿整个绘图区），指针横坐标换算成窗内分钟并吸附整分钟。
  const selectFromPointer = (clientX: number) => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const grid = wrap.querySelector(".recharts-cartesian-grid");
    const rect = (grid ?? wrap).getBoundingClientRect();
    if (rect.width <= 0) return;
    const minutes = ((clientX - rect.left) / rect.width) * 60;
    setSelectedX(Math.min(60, Math.max(0, Math.round(minutes))));
  };

  return (
    <div className="mt-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-2 py-3">
      <div
        className="flex h-6 items-center px-2 font-mono text-sm"
        aria-live="polite"
      >
        {selectedX != null && currentEntry ? (
          <span className="tabular-nums text-[var(--text)]">
            {minuteLabel(currentEntry.startMs + selectedX * 60_000)}
            {"  "}
            {currentEntry.used != null
              ? Math.round(currentEntry.used).toLocaleString("zh-CN")
              : "—"}
          </span>
        ) : null}
      </div>
      <div className="relative">
        <div
          ref={wrapRef}
          className="h-60 w-full touch-none select-none sm:h-72"
          role="img"
          aria-label="每小时用量叠加图：每条线是一个小时窗口内已用额度的百分比走势，所有线都是黄色折线，当前窗口最亮，越旧的窗口越淡；顶满 100% 的线在第一次到达处以圆点收尾，其余线一律画到最后一个数据点为止；虚线对角线是匀速消耗参照；按住曲线，悬浮窗列出该横坐标处每一条线的值，按窗口起始时间排序，标清各窗起始时间与已用，顶部一行显示当前窗在该位置的已用"
          onPointerDown={(e) => {
            if (!e.isPrimary) return;
            scrubbingRef.current = true;
            e.currentTarget.setPointerCapture?.(e.pointerId);
            selectFromPointer(e.clientX);
          }}
          onPointerMove={(e) => {
            if (!e.isPrimary) return;
            if (scrubbingRef.current || e.pointerType === "mouse") {
              selectFromPointer(e.clientX);
            }
          }}
          onPointerUp={() => {
            scrubbingRef.current = false;
          }}
          onPointerCancel={() => {
            scrubbingRef.current = false;
          }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--border)" strokeOpacity={0.35} vertical={false} />
              <XAxis
                dataKey="x"
                type="number"
                domain={[0, 60]}
                ticks={[0, 60]}
                tickFormatter={(v: number) => (v >= 60 ? "1" : "0")}
                tick={{ fontSize: 11, fill: "var(--dim)", fontFamily: "ui-monospace, monospace" }}
                axisLine={{ stroke: "var(--border)" }}
                tickLine={false}
              />
              <YAxis
                type="number"
                domain={[0, 100]}
                ticks={[0, 100]}
                tickFormatter={(v: number) => (v >= 100 ? "100%" : "")}
                tick={{ fontSize: 11, fill: "var(--dim)", fontFamily: "ui-monospace, monospace" }}
                axisLine={false}
                tickLine={false}
                width={42}
              />
              <ReferenceLine
                segment={[
                  { x: 0, y: 0 },
                  { x: 60, y: 100 },
                ]}
                stroke={DIM}
                strokeOpacity={0.4}
                strokeWidth={1}
                strokeDasharray="4 4"
              />
              {selectedX != null ? (
                <ReferenceLine
                  x={selectedX}
                  stroke={DIM}
                  strokeOpacity={0.65}
                  strokeWidth={1}
                />
              ) : null}
              {windows.flatMap((w, i) => {
                const isCurrent = i === windows.length - 1;
                // rank 0 = 次新（不透明度 0.55），rank 越大越旧，渐变到 0.08。
                const rank = windows.length - 2 - i;
                const opacity = isCurrent
                  ? 1
                  : maxRank <= 0
                    ? 0.55
                    : 0.55 - 0.47 * (rank / maxRank);
                // 每段一条 Line：段内点列连续（connectNulls 只在同段
                // 内起作用），段与段是不同的 Line、永不相连。
                return w.paths.map((_path, j) => {
                  const topX = w.top?.pathIdx === j ? w.top.x : null;
                  return (
                    <Line
                      key={`${w.startMs}-${j}`}
                      dataKey={`w${i}p${j}`}
                      type="linear"
                      stroke={YELLOW}
                      strokeOpacity={opacity}
                      strokeWidth={2}
                      dot={(dotProps: {
                        cx?: number;
                        cy?: number;
                        payload?: { x?: number };
                      }) => {
                        if (dotProps.cx == null || dotProps.cy == null) {
                          return <g key={`dot-${dotProps.payload?.x ?? "none"}`} />;
                        }
                        // 只在顶满截断点上画圆点（与线同色同透明度），
                        // 其余数据点一律不画；横坐标标记点见下方
                        // ReferenceDot（每条线一个）。
                        if (topX == null || dotProps.payload?.x !== topX) {
                          return <g key={`dot-${topX ?? "none"}`} />;
                        }
                        return (
                          <circle
                            key={`top-${topX}`}
                            cx={dotProps.cx}
                            cy={dotProps.cy}
                            r={4}
                            fill={YELLOW}
                            fillOpacity={opacity}
                            stroke="none"
                          />
                        );
                      }}
                      connectNulls
                      isAnimationActive={false}
                    />
                  );
                });
              })}
              {selectedX != null
                ? entries
                    .filter((e) => e.used != null)
                    .map((e) => (
                      <ReferenceDot
                        key={`cross-${e.startMs}`}
                        x={selectedX}
                        y={((e.used ?? 0) / POOL_LIMIT) * 100}
                        r={4}
                        fill={YELLOW}
                        fillOpacity={e.isCurrent ? 1 : 0.55}
                        stroke="var(--surface)"
                        strokeWidth={1.5}
                      />
                    ))
                : null}
            </LineChart>
          </ResponsiveContainer>
        </div>
        {selectedX != null && entries.length > 0 ? (
          <div
            className="pointer-events-none absolute top-1 z-30 w-44 max-w-[calc(100%-8px)] rounded-lg border border-[var(--border)] bg-[color-mix(in_srgb,var(--raised)_42%,transparent)] px-3 py-1.5 font-mono text-xs text-[var(--text)] shadow-lg backdrop-blur-[1px]"
            style={{
              // 靠左半边贴横坐标右侧、右半边贴左侧，再钳进容器内，
              // 手机上中段位置悬浮窗不溢出切掉数值列。
              left: `clamp(4px, calc(52px + (100% - 64px) * ${selectedX / 60} - ${
                selectedX <= 30 ? 0 : 176
              }px), calc(100% - 180px))`,
            }}
            aria-live="polite"
          >
            {entries.map((e) => (
              <div
                key={e.startMs}
                className={`flex items-baseline justify-between gap-4 py-[3px] tabular-nums ${
                  e.isCurrent ? "font-semibold" : "opacity-80"
                }`}
              >
                <span className="whitespace-nowrap">
                  {minuteLabel(e.startMs + selectedX * 60_000)}
                </span>
                <span className="whitespace-nowrap text-right text-[var(--text)]">
                  {e.used != null
                    ? Math.round(e.used).toLocaleString("zh-CN")
                    : "—"}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 消耗构成饼图（成员维度）：周期跨度由页面顶部的共享控制行控制。
// 中心总数、构成与灰色「未归因」全部来自同一个 getMonitorView
// 响应：中心＝counts.total（所选窗 Σ total）、构成＝pie（逐窗求和
// 后的 by_actor）、未归因＝pie 里恒在的 unattributed
// 切片，与上方叠加图共用同一组窗——服务端一次推导、两处呈现。
// 饼下常显图例列表（名称＋次数＋占比），点扇区在饼上方
// 浮出一枚详情条（名称＋次数＋占比），永远在最上层、避开中心数字；
// 选中高亮是扇区本身外扩一圈、贴合扇形，不带任何方框描边。
// 扇区从正上方（12 点方向）起始、按数据顺序顺时针排布：Recharts
// 角度 90 是正上方，终点角取 90 − 360 使扫掠方向为顺时针。

/** 选中扇区的高亮形状：同一个扇形外扩 5px、同色填充，只贴合扇区本身。 */
function renderActiveSector(props: {
  cx?: number;
  cy?: number;
  innerRadius?: number;
  outerRadius?: number;
  startAngle?: number;
  endAngle?: number;
  fill?: string;
}) {
  return (
    <Sector
      cx={props.cx}
      cy={props.cy}
      innerRadius={props.innerRadius}
      outerRadius={(props.outerRadius ?? 0) + 5}
      startAngle={props.startAngle}
      endAngle={props.endAngle}
      fill={props.fill}
      stroke="var(--surface)"
      strokeWidth={2}
    />
  );
}

function BreakdownSection({
  cycles,
  data,
}: {
  cycles: number;
  /** 与线图同一个 getMonitorView 响应（查询由 QuotaTab 持有）：饼图聚合的窗就是线图画出的那组窗；undefined = 还在加载。 */
  data: MonitorView | undefined;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  // 周期一变，旧的选中扇区作废。
  useEffect(() => {
    setSelected(null);
  }, [cycles]);
  // 呈现切片由 quota.ts 的 pieDisplaySlices 推导：按次数倒序取
  // 前 7、其余并成「其他」；「未归因」恒为独立灰色切片、永不
  // 并入「其他」，哪怕为 0 也保留数据项（扇区自然不可见）。
  // 中心总数＝counts.total，与构成同出一源：pie 各项之和恒等
  // 于中心总数（归因＋未归因＝总量，服务端构造保证）；负未归因
  // 窗已在服务端隔离并报诊断，到这里的窗未归因恒 ≥ 0；查询
  // 失败时保留上一次成功的数据继续画（陈旧徽标在 QuotaTab）。
  const displayTotal = Math.round(data?.counts.total ?? 0);
  const slices = useMemo(() => {
    if (!data) return [];
    return pieDisplaySlices(data.pie).map((s, i) => ({
      name: s.name,
      value: s.value,
      color:
        s.kind === "unattributed"
          ? UNATTRIBUTED_COLOR
          : s.kind === "other"
            ? OTHER_COLOR
            : (PIE_COLORS[i % PIE_COLORS.length] ?? OTHER_COLOR),
    }));
  }, [data]);

  // 数据未产出（available 为 false）、读取中或失败时整区不渲染、
  // 不占版面；中心总数大于 0 时显示（哪怕已归因为 0，整张饼就
  // 是一整块「未归因」）。
  if (!data || !data.available || displayTotal <= 0) return null;

  const selectedSlice = selected != null ? slices[selected] : undefined;

  return (
    <section className="mt-10">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-4">
        <div className="flex justify-center">
          <div
            className="relative h-52 w-52 shrink-0"
            role="img"
            aria-label={`最近 ${cycles} 个周期调用构成饼图，中心总数为池子实际消耗，含未归因部分`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={slices}
                  dataKey="value"
                  nameKey="name"
                  startAngle={90}
                  endAngle={-270}
                  innerRadius={58}
                  outerRadius={88}
                  paddingAngle={0}
                  stroke="none"
                  isAnimationActive={false}
                  activeIndex={selected ?? undefined}
                  activeShape={renderActiveSector}
                  onClick={(_, index) =>
                    setSelected((cur) => (cur === index ? null : index))
                  }
                >
                  {slices.map((slice) => (
                    <Cell
                      key={slice.name}
                      fill={slice.color}
                      style={{ cursor: "pointer", outline: "none" }}
                    />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <span className="font-mono text-2xl font-semibold">
                {displayTotal.toLocaleString("zh-CN")}
              </span>
            </div>
            {selectedSlice ? (
              <div className="absolute left-1/2 top-0 z-30 -translate-x-1/2 rounded-lg border border-[var(--border)] bg-[var(--raised)] px-3 py-1.5 font-mono text-xs whitespace-nowrap text-[var(--text)] shadow-lg">
                {selectedSlice.name} · {selectedSlice.value.toLocaleString("zh-CN")} ·{" "}
                {((selectedSlice.value / displayTotal) * 100).toFixed(1)}%
              </div>
            ) : null}
          </div>
        </div>
        <ul className="mt-3 space-y-1.5">
          {slices
            .filter((slice) => slice.value > 0)
            .map((slice) => (
              <li
                key={slice.name}
                className="flex items-center gap-2 text-sm text-[var(--text)]"
              >
                <span
                  className="h-2.5 w-2.5 shrink-0 rounded-full"
                  style={{ background: slice.color }}
                />
                <span className="flex-1">{slice.name}</span>
                <span className="font-mono text-xs text-[var(--muted)]">
                  {slice.value.toLocaleString("zh-CN")} ·{" "}
                  {((slice.value / displayTotal) * 100).toFixed(1)}%
                </span>
              </li>
            ))}
        </ul>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// 人工介入页签：两条最近 48 小时、按小时分桶的曲线，上下排——
// 「久未更新单子（超 2 小时未更新 · 不含被阻塞）」（stale_pool）与「bai0 被点名」
// （bai0_named）。数据只读本机采集器写进本空间根目录的派生文件
// intervention-series.json（经 getInterventionSeries 现读），全链路
// 不调任何外部接口。
// stale_pool 口径（终态）：每桶＝宿主每小时脚本 stale_series.py 从
// 已发布的面板列表（payload.json）现算并存入 stale-series.jsonl 的
// 数，aux 构建按小时取最新样本填桶：样本时刻为 open、距 updated_at
// 超过 2 小时、未被阻塞（发布项 blocked 为假且 work_status 不是
// blocked）的单子数量（存量）；不再做板行级预期等待排除（旧口径
// 「名下任一活行带未到期预期等待即整单排除」已于 2026-12-23 废止，
// 它使计数长期为 0）。标题的「当前 N 件」
// ＝最新样本值（totals.stale_pool），与曲线最右点同源同口径、恒等。
// 无样本的桶为 null：图上断线、不补 0；横轴带日期、范围按数据覆盖
// 推导（从第一个有数据的桶画起，见 HourlySeriesChart 通则）。
// bai0_named 是逐小时件数（0 是真实计数、永不为 null），标题写
// 48 小时总数；全 48 小时有数、横轴即全程。
// 两张图共用 HourlySeriesChart：黄色平滑细线，y 轴从 0 起；触摸
// 读数见 HourlySeriesChart 通则四，读数文本渲染在各自标题行尾部。

type InterventionResponse = ApiResponse<typeof api, "getInterventionSeries">;
type InterventionBucket = InterventionResponse["buckets"][number];

/** 时刻 → 本地时间 "M/D HH:00"（带日期，例如 12/18 14:00）。 */
function dateHourTickLabel(epochSec: number): string {
  const d = new Date(epochSec * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:00`;
}

/** 时刻（epoch 毫秒）→ 本地时间 "M/D HH:MM"：触摸读数的时间格式。 */
function minuteLabel(epochMs: number): string {
  const d = new Date(epochMs);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/**
 * 全空间时间序列图的通则（本组件写死，新图一律继承，不靠临场记得）：
 * 一、缺测断线：v 为 null 的点不画、不连线、不补 0——「没测到」
 *     与「测到是 0」是两回事，永不混同（无开关）。
 * 二、横轴范围从数据覆盖推导：domain 取第一个与最后一个非 null
 *     点的 x，不许把没测过的时段画出来（XAxis 须开
 *     allowDataOverflow 锁住 domain，否则覆盖外的 null 点会把
 *     domain 撑回全程）；只有一个非 null 点时左右各垫 3600 秒
 *     让单点可见；全部点为 null 时不渲染空图，改渲染虚线边框
 *     的「暂无数据」占位框。
 * 三、同一事实在标题数字与曲线上同源同口径：调用方保证标题取
 *     值与点列同出一源（如标题当前件数＝最新样本＝曲线最右点），
 *     组件只按点列如实画，不另算一份。
 * 四、触摸读数（本组件两张曲线图同一套手感；余量叠加图是多线
 *     叠加，读数另走横坐标悬浮窗全列，见 OverlayChart）：
 *     手指或鼠标在图上一按，吸附到横轴距离最近的真实数据点
 *     （domain 内的桶，含值为 null 的缺测桶），该点画标记点、
 *     一条竖向引导线穿过该点；按住拖动沿曲线滑动更新；松手后
 *     选中保留，直到再按别处换点或切页。读数文本由调用方渲染
 *     在标题行（固定位置、不浮在手指下）：组件只经 onSelect
 *     回报选中点的 x，调用方按 x 回点列取值——吸到 null 桶时
 *     读数显「无数据」，不许插值编数。标记点只在有值的点上画
 *     （null 点没有纵坐标），引导线照画。
 * 横轴只标首尾两个刻度，格式带日期：M/D HH:00（本地时间）。
 * y 轴从 0 起、不带小数；黄色平滑细线、无动画。
 */
function HourlySeriesChart({
  points,
  ariaLabel,
  selectedX,
  onSelect,
}: {
  points: Array<{ x: number; v: number | null }>;
  ariaLabel: string;
  /** 当前选中的数据点 x（调用方持有，松手后保留）；null = 未选。 */
  selectedX: number | null;
  /** 按压/拖动吸附到新点时回报其 x。 */
  onSelect: (x: number) => void;
}) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const scrubbingRef = useRef(false);
  const chartData = points;
  const present = chartData.filter((p) => p.v != null);
  const firstPresent = present[0];
  const lastPresent = present[present.length - 1];
  if (!firstPresent || !lastPresent) {
    return (
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-2 py-3">
        <div
          className="flex h-44 items-center justify-center rounded-lg border border-dashed border-[var(--border)] px-4 text-center"
          role="img"
          aria-label={ariaLabel}
        >
          <p className="font-mono text-sm text-[var(--dim)]">暂无数据</p>
        </div>
      </div>
    );
  }
  const single = present.length === 1;
  const domainStart = single ? firstPresent.x - 3600 : firstPresent.x;
  const domainEnd = single ? lastPresent.x + 3600 : lastPresent.x;
  // 绘图区横向范围取网格元素的实际像素位置（横线贯穿整个绘图区
  // 宽度），把指针横坐标换算回数据 x，再在 domain 内的桶里取
  // 横轴距离最近的一个——只吸真实桶，含 null 缺测桶。
  const selectFromClientX = (clientX: number) => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const grid = wrap.querySelector(".recharts-cartesian-grid");
    const rect = (grid ?? wrap).getBoundingClientRect();
    if (rect.width <= 0) return;
    const dataX =
      domainStart + ((clientX - rect.left) / rect.width) * (domainEnd - domainStart);
    let best: { x: number } | null = null;
    let bestDist = Infinity;
    for (const p of points) {
      if (p.x < domainStart || p.x > domainEnd) continue;
      const d = Math.abs(p.x - dataX);
      if (d < bestDist) {
        bestDist = d;
        best = p;
      }
    }
    if (best) onSelect(best.x);
  };
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-2 py-3">
      <div
        ref={wrapRef}
        className="h-44 w-full touch-none select-none"
        role="img"
        aria-label={ariaLabel}
        onPointerDown={(e) => {
          if (!e.isPrimary) return;
          scrubbingRef.current = true;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          selectFromClientX(e.clientX);
        }}
        onPointerMove={(e) => {
          if (scrubbingRef.current && e.isPrimary) selectFromClientX(e.clientX);
        }}
        onPointerUp={() => {
          scrubbingRef.current = false;
        }}
        onPointerCancel={() => {
          scrubbingRef.current = false;
        }}
      >
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--border)" strokeOpacity={0.35} vertical={false} />
            <XAxis
              dataKey="x"
              type="number"
              domain={[domainStart, domainEnd]}
              ticks={[domainStart, domainEnd]}
              allowDataOverflow
              interval={0}
              tick={(tickProps: {
                x?: number;
                y?: number;
                payload?: { value?: number };
              }) => {
                // 首尾刻度分别向内锚定（首 start／尾 end）：带日期的
                // 标签较长，居中锚定会让两端标签溢出图外被裁。
                const value = tickProps.payload?.value;
                const anchor =
                  value === domainStart ? "start" : value === domainEnd ? "end" : "middle";
                return (
                  <text
                    x={tickProps.x}
                    y={tickProps.y}
                    dy={12}
                    textAnchor={anchor}
                    fontSize={11}
                    fill="var(--dim)"
                    fontFamily="ui-monospace, monospace"
                  >
                    {value != null ? dateHourTickLabel(value) : ""}
                  </text>
                );
              }}
              axisLine={{ stroke: "var(--border)" }}
              tickLine={false}
            />
            <YAxis
              type="number"
              domain={[0, "auto"]}
              allowDecimals={false}
              tick={{ fontSize: 11, fill: "var(--dim)", fontFamily: "ui-monospace, monospace" }}
              axisLine={false}
              tickLine={false}
              width={32}
            />
            {selectedX != null ? (
              <ReferenceLine x={selectedX} stroke={DIM} strokeOpacity={0.65} strokeWidth={1} />
            ) : null}
            <Line
              dataKey="v"
              type="monotone"
              stroke={YELLOW}
              strokeWidth={2}
              dot={(dotProps: {
                cx?: number;
                cy?: number;
                payload?: { x?: number; v?: number | null };
              }) => {
                // 只在选中的有值点上画标记点；未选中、null 缺测点
                // 与其余数据点一律不画。
                if (
                  selectedX == null ||
                  dotProps.payload?.x !== selectedX ||
                  dotProps.payload?.v == null ||
                  dotProps.cx == null ||
                  dotProps.cy == null
                ) {
                  return <g key={`sel-${dotProps.payload?.x ?? "none"}`} />;
                }
                return (
                  <circle
                    key="sel-dot"
                    cx={dotProps.cx}
                    cy={dotProps.cy}
                    r={4.5}
                    fill={YELLOW}
                    stroke="var(--surface)"
                    strokeWidth={2}
                  />
                );
              }}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function InterventionTab({ now }: { now: number }) {
  const series = useQuery({
    queryKey: ["intervention"],
    queryFn: () => api.getInterventionSeries({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useRefreshRefetch(series.refetch);
  const data = series.data;
  const available = !!data?.available;
  const generatedMs = data?.generatedAt != null ? data.generatedAt * 1000 : null;
  const staleMin = generatedMs != null ? Math.floor((now - generatedMs) / 60_000) : null;
  const buckets: InterventionBucket[] = data?.buckets ?? [];
  // 触摸读数的选中点（桶 start）：松手后保留，再按别处换点；
  // 切页签组件卸载即清。读数与标题总数同源——都从 buckets 取。
  const [staleSelectedX, setStaleSelectedX] = useState<number | null>(null);
  const [namedSelectedX, setNamedSelectedX] = useState<number | null>(null);
  const staleSel =
    staleSelectedX != null ? buckets.find((b) => b.start === staleSelectedX) : undefined;
  const namedSel =
    namedSelectedX != null ? buckets.find((b) => b.start === namedSelectedX) : undefined;

  return (
    <section className="pt-5">
      {series.error && series.data ? <StaleBadge /> : null}
      <DiagnosticsLine diagnostics={data?.diagnostics} />
      {available && staleMin != null && staleMin > 30 ? (
        <p className="mb-2 font-mono text-xs" style={{ color: YELLOW }}>
          快照已 {staleMin} 分钟未更新
        </p>
      ) : null}

      {series.isPending ? (
        <p className="py-14 text-center font-mono text-sm text-[var(--dim)]">读取中…</p>
      ) : series.error && !series.data ? (
        <div className="py-14 text-center">
          <p className="text-sm text-[var(--dim)]">读取失败</p>
          <button
            type="button"
            onClick={() => series.refetch()}
            className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm"
          >
            重试
          </button>
        </div>
      ) : !available ? (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-4">
          <div className="rounded-lg border border-dashed border-[var(--border)] px-4 py-8 text-center">
            <p className="font-mono text-sm text-[var(--dim)]">暂无数据</p>
          </div>
        </div>
      ) : (
        <>
          <p className="mb-2 text-sm text-[var(--dim)]">
            {data?.totals.stalePool != null
              ? `久未更新 ${data.totals.stalePool}`
              : "久未更新"}
            {staleSel ? (
              <span className="text-[var(--text)]">
                {" · "}
                {minuteLabel(staleSel.start * 1000)} ·{" "}
                {staleSel.stalePool != null ? staleSel.stalePool : "—"}
              </span>
            ) : null}
          </p>
          <HourlySeriesChart
            points={buckets.map((b) => ({ x: b.start, v: b.stalePool }))}
            selectedX={staleSelectedX}
            onSelect={setStaleSelectedX}
            ariaLabel="久未更新单子曲线：每桶取桶内最后一个样本，即该小时点上最后更新超过 2 小时的未关闭单子数量，计数不含被阻塞的单子（在等前序依赖的单子不算卡住），黄色平滑曲线，无样本的桶断线留空、不补 0，横轴从第一个有数据的桶画起、刻度带日期；按住曲线可读出所按小时点的件数，读数显示在上方标题行"
          />
          <p className="mt-6 mb-2 text-sm text-[var(--dim)]">
            bai0 点名 {data?.totals.bai0Named ?? 0}
            {namedSel ? (
              <span className="text-[var(--text)]">
                {" · "}
                {minuteLabel(namedSel.start * 1000)} · {namedSel.bai0Named}
              </span>
            ) : null}
          </p>
          <HourlySeriesChart
            points={buckets.map((b) => ({ x: b.start, v: b.bai0Named }))}
            selectedX={namedSelectedX}
            onSelect={setNamedSelectedX}
            ariaLabel="bai0 被点名曲线：最近 48 小时每小时被点名次数，黄色平滑曲线，横轴刻度带日期；按住曲线可读出所按小时点的次数，读数显示在上方标题行"
          />
        </>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// 单子与 PR 现状：只读 gitmonitor 发布的 payload 快照（getSnapshot）
// 渲染，全链路不调 GitHub API、不消耗 REST 池。
//
// 形态：区头一行四个可点分类项，只显示彩色圆点＋数量数字（文字
// 标签只留作无障碍名），手风琴——任一时刻最多展开一个分类，默认
// 展开「未阻塞」。分类口径全页唯一（quota.ts 的
// effectiveBlockDepth）：阻塞深度由条目图在客户端一处算出——单子
// 的阻塞经它的板行传递（板行按 ref 挂靠、blocked_by 在板行之间
// 连链，directBlockers 给出直接阻塞层；同一单子与其名下板行是
// 一个逻辑单元、同 ref 组内的边一律不算阻塞——自己不能依赖
// 自己，口径与回归断言在 quota.ts 的 directBlockers），深度＝开着的阻塞链最长
// 长度（无＝0，直接阻塞者不被阻塞＝1，阻塞者还被阻塞 ≥2 记 2，
// 递归防环）；四分类＝未阻塞／一层阻塞／多层
// 阻塞／PR，前三类之和与 payload counts.open_issues 对齐、PR 类
// 与 counts.open_pulls 对齐。列表平铺、不折叠：阻塞分类里，被阻
// 塞单子的下方把直接阻塞层渲染成嵌套子卡片——与外层行同一样式（圆
// 点按自身阻塞深度着色、编号、编号下状态标签、标题、创建与更新相对时间），缩进约
// 16px 并带左侧细竖线，进分类即全部展开、一直展开。一层阻塞分
// 类递归走完整条链（防环、封顶 8 层）；多层阻塞分类只嵌第一层
// （直接阻塞者），不往深处展开。
// 单子行、PR 行与每张子卡片都整行可点、新页打开条目自带的 url；
// 点子卡片只跳它自己，不触发外层行跳转。未阻塞与 PR 不带子卡片。
// 所有时间相对显示（刚刚 / N 分钟前 / N 小时前，向下取整、不用天）。
// 单子行（含嵌套子卡片）编号下方恢复状态标签（黄字）：数据是
// 发布方按板行派生的 work_status / work_owners，取值口径一处在
// quota.ts 的 workStatusLabel（doing＝在干的人名、ready＝行主/待接、
// awaiting_close 与 no_row＝待关、blocked＝被阻塞）；单子自身
// 阻塞深度 ≥1 时不显示（老规矩）。payload 仍不带的字段不显示：
// 没有 review 状态与 mergeable——PR 行上不留对应的状态点。创建
// 时间 payload 自带（created_at），行时间行与更新时间并列显示。
// PR 行的仓短名直接用条目自带的 repo_short。

function depthColor(depth: BlockDepth): string {
  return depth === 0 ? GREEN : depth === 1 ? YELLOW : RED;
}

/**
 * 行时间行（单子行／PR 行／阻塞子卡片共用一处口径）：创建与更新
 * 两个相对时间并列——「创建 X 前 · 更新 X 前」。创建时间是
 * payload 条目自带的 created_at 真值；个别条目缺失时只显示更新
 * 时间，不拿更新时间冒充创建时间。
 */
function itemTimesLabel(item: SnapshotItem, now: number): string {
  const updated = `更新 ${formatRelative(item.updatedAt * 1000, now)}`;
  return item.createdAt != null
    ? `创建 ${formatRelative(item.createdAt * 1000, now)} · ${updated}`
    : updated;
}

/** 阻塞链嵌套层数封顶：最多向下跟 8 层，超限停在当层（防环另有路径集合兜底）。 */
const MAX_BLOCK_DEPTH = 8;

/**
 * 一层阻塞者子卡片组：整体缩进约 16px 并带一条左侧细竖线，让「外层
 * 是依赖方、越往里是它依赖的对象」一眼可读。relative z-10 让整组浮
 * 在外层行的整行跳转热区之上，点子卡片只跳它自己。path 记录本链已
 * 出现的条目防环，同组内重复引用只渲染一次；层数超 MAX_BLOCK_DEPTH
 * 或过滤后为空时整组不渲染。传入的 blockers 已由 directBlockers 按
 * 图推导（只含还开着的条目），这里只做防环与去重。
 */
function BlockerTree({
  blockers,
  graph,
  now,
  level,
  path,
  maxLevel = MAX_BLOCK_DEPTH,
}: {
  blockers: SnapshotItem[];
  graph: SnapshotGraph;
  now: number;
  level: number;
  path: ReadonlySet<string>;
  /** 本树最多展开到第几层：多层阻塞分类只给 1（一层阻塞分类用默认封顶）。 */
  maxLevel?: number;
}) {
  if (level > maxLevel) return null;
  const seen = new Set<string>();
  const items = blockers.filter((b) => {
    if (path.has(b.id) || seen.has(b.id)) return false;
    seen.add(b.id);
    return true;
  });
  if (items.length === 0) return null;
  return (
    <div className="relative z-10 ml-4 border-l border-[var(--border)] pl-3">
      {items.map((b) => (
        <BlockerCard key={b.id} item={b} graph={graph} now={now} level={level} path={path} maxLevel={maxLevel} />
      ))}
    </div>
  );
}

/**
 * 阻塞链上的一张嵌套子卡片：与外层单子行同一样式（圆点按其自身阻塞
 * 深度着色、编号、编号下状态标签、标题、创建与更新相对时间）；卡片
 * 下方递归渲染它自己的直接阻塞层（再缩进一层），直到链尾或本树层
 * 数上限（多层阻塞分类只到第一层）。卡片条目以板行为主（单子等的是
 * 它的行、行等的是下一行）：板行的编号位写它挂靠单子的 #编号（没
 * 有编号时写完整 ref），状态标签按行主取（人名／待接）；单子条目
 * 作阻塞者时与外层行同口径（workStatusLabel）。有 url 的整卡可点
 * 跳自己的 GitHub 页；板行没有 url，只展示不跳转。
 */
function BlockerCard({
  item,
  graph,
  now,
  level,
  path,
  maxLevel = MAX_BLOCK_DEPTH,
}: {
  item: SnapshotItem;
  graph: SnapshotGraph;
  now: number;
  level: number;
  path: ReadonlySet<string>;
  maxLevel?: number;
}) {
  const childPath = new Set(path);
  childPath.add(item.id);
  // 圆点颜色与顶层分类走同一个 effectiveBlockDepth：这张卡片在
  // 嵌套里是什么颜色，它在自己所属分类里就是什么颜色。
  const depth: BlockDepth = effectiveBlockDepth(item, graph, childPath);
  const numberLabel =
    item.number != null ? `#${item.number}` : item.ref;
  // 编号下状态标签与外层行同口径：自身深度 ≥1 不显示。
  const statusLabel =
    depth === 0
      ? item.kind === "board"
        ? boardRowLabel(item)
        : workStatusLabel(item)
      : null;
  return (
    <>
      <div className="relative mt-2 rounded-lg border border-[var(--border)] px-2.5 py-2 active:bg-[rgba(139,152,169,0.12)]">
        <div className="flex items-start gap-2">
          <div className="flex w-14 shrink-0 flex-col">
            <div className="flex items-center gap-2">
              <span
                aria-hidden
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: depthColor(depth) }}
              />
              <span className="font-mono text-sm whitespace-nowrap text-[var(--dim)]">{numberLabel}</span>
            </div>
            {statusLabel ? (
              <span className="mt-0.5 text-xs leading-5" style={{ color: YELLOW }}>
                {statusLabel}
              </span>
            ) : null}
          </div>
          <div className="min-w-0 flex-1">
            <p className="break-words text-sm leading-5">
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer"
                  className="after:absolute after:inset-0"
                >
                  {item.title}
                </a>
              ) : (
                item.title
              )}
            </p>
            <p className="mt-0.5 text-xs leading-5 text-[var(--dim)]">
              {itemTimesLabel(item, now)}
            </p>
          </div>
        </div>
      </div>
      {item.state === "open" ? (
        <BlockerTree
          blockers={directBlockers(item, graph)}
          graph={graph}
          now={now}
          level={level + 1}
          path={childPath}
          maxLevel={maxLevel}
        />
      ) : null}
    </>
  );
}

type WorldCategory = "free" | "one" | "multi" | "pr";

function WorldSection({ now }: { now: number }) {
  const world = useQuery({
    queryKey: ["world"],
    queryFn: () => api.getSnapshot({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useRefreshRefetch(world.refetch);
  // 默认展开「未阻塞」（单子的第一个分类），其余收起；手风琴单开不变。
  const [openCat, setOpenCat] = useState<WorldCategory | null>("free");

  const data = world.data;
  const available = !!data?.available;

  const { free, one, multi, prs, graph } = useMemo(() => {
    const graph = buildSnapshotGraph(data?.items ?? []);
    const free: SnapshotItem[] = [];
    const one: SnapshotItem[] = [];
    const multi: SnapshotItem[] = [];
    const prs: SnapshotItem[] = [];
    for (const item of data?.items ?? []) {
      if (item.state !== "open") continue;
      if (item.kind === "pull") {
        prs.push(item);
        continue;
      }
      if (item.kind !== "issue") continue;
      const d = effectiveBlockDepth(item, graph, new Set([item.id]));
      if (d === 0) free.push(item);
      else if (d === 1) one.push(item);
      else multi.push(item);
    }
    // 按最新更新时间倒序：最近更新的排最前。
    const byUpdated = (a: SnapshotItem, b: SnapshotItem) => b.updatedAt - a.updatedAt;
    free.sort(byUpdated);
    one.sort(byUpdated);
    multi.sort(byUpdated);
    prs.sort(byUpdated);
    return { free, one, multi, prs, graph };
  }, [data]);

  const cats: Array<{
    key: WorldCategory;
    label: string;
    count: number;
    dot: string;
    entries: SnapshotItem[] | null;
  }> = [
    { key: "free", label: "未阻塞", count: free.length, dot: GREEN, entries: free },
    { key: "one", label: "一层阻塞", count: one.length, dot: YELLOW, entries: one },
    { key: "multi", label: "多层阻塞", count: multi.length, dot: RED, entries: multi },
    { key: "pr", label: "PR", count: prs.length, dot: BLUE, entries: null },
  ];
  const activeCat = cats.find((c) => c.key === openCat);

  return (
    <section className="pt-5">
      {world.error && world.data ? <StaleBadge /> : null}
      <DiagnosticsLine diagnostics={data?.diagnostics} warnings={data?.warnings} />
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-4">
        {world.isPending ? (
          <p className="py-8 text-center font-mono text-sm text-[var(--dim)]">读取中…</p>
        ) : world.error && !world.data ? (
          <div className="py-8 text-center">
            <p className="text-sm text-[var(--dim)]">读取失败</p>
            <button
              type="button"
              onClick={() => world.refetch()}
              className="mt-3 rounded-lg border border-[var(--border)] px-4 py-2 text-sm"
            >
              重试
            </button>
          </div>
        ) : !available ? (
          <div className="rounded-lg border border-dashed border-[var(--border)] px-4 py-8 text-center">
            <p className="font-mono text-sm text-[var(--dim)]">暂无数据</p>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="单子与 PR 分类">
              {cats.map((cat) => {
                const active = openCat === cat.key;
                return (
                  <button
                    key={cat.key}
                    type="button"
                    aria-expanded={active}
                    aria-label={cat.label}
                    onClick={() => setOpenCat(active ? null : cat.key)}
                    className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm"
                    style={
                      active
                        ? {
                            backgroundColor: "var(--raised)",
                            color: "var(--text)",
                            fontWeight: 600,
                          }
                        : { color: "var(--dim)" }
                    }
                  >
                    <span
                      aria-hidden
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: cat.dot }}
                    />
                    <span className="font-mono">{cat.count}</span>
                  </button>
                );
              })}
            </div>

            {activeCat ? (
              activeCat.key === "pr" ? (
                prs.length === 0 ? (
                  <p className="py-6 text-center text-sm text-[var(--dim)]">暂无 PR</p>
                ) : (
                  <ul className="mt-2">
                    {prs.map((item) => (
                      <PrRow key={item.id} item={item} now={now} />
                    ))}
                  </ul>
                )
              ) : activeCat.entries && activeCat.entries.length === 0 ? (
                <p className="py-6 text-center text-sm text-[var(--dim)]">
                  暂无{activeCat.label}单子
                </p>
              ) : (
                <ul className="mt-2">
                  {(activeCat.entries ?? []).map((item) => (
                    <IssueRow key={item.id} item={item} graph={graph} now={now} />
                  ))}
                </ul>
              )
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}

function IssueRow({
  item,
  graph,
  now,
}: {
  item: SnapshotItem;
  graph: SnapshotGraph;
  now: number;
}) {
  const depth = effectiveBlockDepth(item, graph, new Set([item.id]));
  // 编号下状态标签：自身被阻塞（深度 ≥1）时不显示，其余按
  // workStatusLabel 取值（谁在干／待接／待关／被阻塞）。
  const statusLabel = depth === 0 ? workStatusLabel(item) : null;
  return (
    <li className="relative border-b border-[var(--border)] py-2.5 last:border-0 active:bg-[rgba(139,152,169,0.12)]">
      <div className="flex items-start gap-2">
        <div className="flex w-14 shrink-0 flex-col">
          <div className="flex items-center gap-2">
            <span
              aria-hidden
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: depthColor(depth) }}
            />
            <span className="font-mono text-sm text-[var(--dim)]">#{item.number}</span>
          </div>
          {statusLabel ? (
            <span className="mt-0.5 text-xs leading-5" style={{ color: YELLOW }}>
              {statusLabel}
            </span>
          ) : null}
        </div>
        <div className="min-w-0 flex-1">
          <p className="break-words text-sm leading-5">
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="after:absolute after:inset-0"
            >
              {item.title}
            </a>
          </p>
          <p className="mt-0.5 text-xs leading-5 text-[var(--dim)]">
            {itemTimesLabel(item, now)}
          </p>
        </div>
      </div>
      {depth > 0 ? (
        <BlockerTree
          blockers={directBlockers(item, graph)}
          graph={graph}
          now={now}
          level={1}
          path={new Set([item.id])}
          maxLevel={depth >= 2 ? 1 : MAX_BLOCK_DEPTH}
        />
      ) : null}
    </li>
  );
}

function PrRow({ item, now }: { item: SnapshotItem; now: number }) {
  return (
    <li className="relative border-b border-[var(--border)] py-2.5 last:border-0 active:bg-[rgba(139,152,169,0.12)]">
      <div className="flex items-start gap-2">
        <div className="flex w-auto shrink-0 flex-col">
          <div className="flex items-center gap-2">
            <span
              aria-hidden
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: BLUE }}
            />
            <span className="font-mono text-sm whitespace-nowrap text-[var(--dim)]">#{item.number}</span>
          </div>
          <span className="mt-0.5 pl-[18px] text-xs leading-5 whitespace-nowrap" style={{ color: YELLOW }}>
            {item.repoShort}
          </span>
        </div>
        <div className="min-w-0 flex-1">
          <p className="break-words text-sm leading-5">
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="after:absolute after:inset-0"
            >
              {item.title}
            </a>
          </p>
          <p className="mt-0.5 text-xs leading-5 text-[var(--dim)]">
            {itemTimesLabel(item, now)}
          </p>
        </div>
      </div>
    </li>
  );
}

// ---------------------------------------------------------------------------
// 用量页签：完整复刻用量面板现行呈现（口径以根目录 MERGE-PLAN.md
// 十条为准）。数据经 getUsageData 现读本空间根目录的镜像文件
// （team-quota-data.jsonl 快照＋team-usage-history.jsonl 历史，
// 采集器每 5 分钟字节级镜像），页面每 5 分钟自动重拉。
//
// 关键口径：成员集合完全由快照行驱动（不按代号过滤，发布方
// 发谁显谁），按代号自然序（bai2 在 bai10 前）；每人单行一条（左名字、中
// 轨道、右百分比），used_pct 非纯数字时轨道为空、百分比留空、
// 不出现 unknown 字样；填充琥珀、轨道 #1d242f、柱高 14px；香肠
// 分段从戳时刻往回按 24 小时窗倒数（段内不标数字），段界以
// 轨道色 SVG 豁口（上下升余弦、每侧深 35%、腰半宽 1.75%）切出；
// 时间锚点＝戳时刻——t 线（蓝灰虚线）与 √t 线（玫粉 3px 亮/灭
// 点划）的位置、香肠窗界都以 stamp_ts 算（为 null 回退当下），
// 唯一用墙钟的是 stale 变红：戳龄超阈值名字变红，阈值按人分
// 档（戳时刻已超 √t 线者 2 小时、其余 1 小时，stamp_ts 为
// null 直接判 stale）。

type UsageResponse = ApiResponse<typeof api, "getUsageData">;
type QuotaRecord = UsageResponse["quotaRecords"][number];
type HistoryRecord = UsageResponse["historyRecords"][number];

/** Bar height in px (the track is h-3.5). */
const BAR_HEIGHT = 14;
/** Depth of one side of a waist bite, in bar-height units: the top
 *  and bottom bites each reach this far in, leaving a connected
 *  amber band of BAR_HEIGHT − 2 × WAIST_DEPTH ≈ 30% of the height
 *  at the narrowest point. */
const WAIST_DEPTH = BAR_HEIGHT * 0.35;
/** Half-width of a waist bite, in percent of the track width. */
const WAIST_HALF_PCT = 1.75;

/**
 * One side of one waist bite as an SVG path, in a 1000×BAR_HEIGHT
 * viewBox (x in permille of the track width, y in px). The bite is
 * a track-coloured shape laid over the amber fill: its inner edge
 * follows a raised-cosine profile — depth 0 at both ends, full
 * WAIST_DEPTH at the centre, slope 0 at all three — so the fill
 * narrows into a smooth )( waist with no corner and never breaks.
 * Neighbouring bites are separate paths in the same colour, so
 * close day boundaries simply overpaint into one merged waist.
 */
function waistPath(cxPct: number, side: "top" | "bottom"): string {
  const cx = cxPct * 10;
  const half = WAIST_HALF_PCT * 10;
  const steps = 16;
  const pts: string[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = -1 + (2 * i) / steps;
    const depth = WAIST_DEPTH * ((1 + Math.cos(Math.PI * t)) / 2);
    const x = (cx + t * half).toFixed(1);
    const y = side === "top" ? depth : BAR_HEIGHT - depth;
    pts.push(`${i === 0 ? "M" : "L"}${x},${y.toFixed(2)}`);
  }
  const edge = side === "top" ? 0 : BAR_HEIGHT;
  return `${pts.join(" ")} L${(cx + half).toFixed(1)},${edge} L${(cx - half).toFixed(1)},${edge} Z`;
}

/**
 * One quota bar: the amber fill is the used percentage. The fill
 * is pinched into sausage segments at the segment boundaries
 * (segments, from recentSegments in usage.ts): at each boundary
 * a smooth waist bite is cut into the fill from both sides (see
 * waistPath), so the bar stays one connected piece with a rounded
 * )( neck between segments. The leftmost segment is the last
 * 24 hours' consumption, the next one 24–48 hours ago, and so
 * on — recent usage lines up at the left edge of every bar.
 *
 * Two markers ride on the same bar: the dashed blue-grey t line
 * at the elapsed fraction of the member's week, and the rose-pink
 * √t gate line at sqrt of the same fraction, in a short 3px-on /
 * 3px-off rhythm with a faint dark halo so it stays legible where
 * it crosses the amber fill. √t ≥ t always, so the pink marker
 * sits on or right of the blue one. Both markers vanish together
 * when the reset moment is unknown. No legend anywhere.
 */
function UsageBar({
  label,
  pct,
  timePct,
  sqrtPct,
  labelColor,
  segments,
}: {
  label: string;
  /** Overrides the label's color; defaults to the usual dim.
   *  TeamCard passes the danger red for a member whose stamp
   *  is stale (see the stale thresholds). */
  labelColor?: string;
  /** 0..100 for the fill width; null means the used percentage is
   *  unknown — the track stays empty and the percentage slot stays
   *  blank (no invented number) */
  pct: number | null;
  /** 0..100 for the dashed time marker's position; null draws no
   *  marker (the reset moment is unknown, so no elapsed fraction
   *  can be computed) */
  timePct: number | null;
  /** 0..100 for the pink √t gate marker: sqrt of the same elapsed
   *  fraction as timePct; null exactly when timePct is null. */
  sqrtPct: number | null;
  /** The bar's segments (see Segment in usage.ts): every segment
   *  boundary below the current fill gets a waist bite. Nothing
   *  is drawn when the fill is empty (pct unknown). */
  segments?: Segment[];
}) {
  const marker = timePct === null ? null : Math.max(0, Math.min(100, timePct));
  const sqrtMarker = sqrtPct === null ? null : Math.max(0, Math.min(100, sqrtPct));
  const fill = pct === null ? 0 : Math.max(0, Math.min(100, pct));
  const segs = pct === null ? [] : (segments ?? []);
  // Waist positions: every segment's right edge except the final
  // segment's (that edge is the fill's own tip), below the fill.
  const waists = segs
    .slice(0, -1)
    .map((s) => s.endPct)
    .filter((n) => n > 0 && n < fill);
  return (
    <div className="flex items-center gap-2">
      <span
        className="w-12 shrink-0 whitespace-nowrap text-sm"
        style={{ color: labelColor ?? COLORS.dim }}
      >
        {label}
      </span>
      <div
        className="relative h-3.5 flex-1 rounded-full"
        style={{ backgroundColor: "#1d242f" }}
        role="img"
        aria-label={
          pct === null
            ? marker === null
              ? `${label}已用百分比未知`
              : `${label}已用百分比未知，时间已过 ${Math.round(marker)}%`
            : marker === null
              ? `${label}已用 ${pct}%`
              : `${label}已用 ${pct}%，时间已过 ${Math.round(marker)}%`
        }
      >
        <div
          className="relative h-full rounded-full"
          style={{
            width: `${fill}%`,
            backgroundColor: COLORS.usage,
          }}
        />
        {waists.length > 0 ? (
          <svg
            aria-hidden
            className="absolute inset-0 h-full w-full"
            viewBox={`0 0 1000 ${BAR_HEIGHT}`}
            preserveAspectRatio="none"
          >
            {waists.map((n) => (
              <path key={`t${n}`} d={waistPath(n, "top")} fill="#1d242f" />
            ))}
            {waists.map((n) => (
              <path key={`b${n}`} d={waistPath(n, "bottom")} fill="#1d242f" />
            ))}
          </svg>
        ) : null}
        {marker !== null ? (
          <div
            aria-hidden
            className="absolute"
            style={{
              left: `${marker}%`,
              top: -3,
              bottom: -3,
              transform: "translateX(-50%)",
              borderLeft: `2px dashed ${COLORS.time}`,
            }}
          />
        ) : null}
        {sqrtMarker !== null ? (
          <div
            aria-hidden
            className="absolute"
            style={{
              left: `${sqrtMarker}%`,
              top: -3,
              bottom: -3,
              width: 2,
              transform: "translateX(-50%)",
              backgroundImage: `repeating-linear-gradient(to bottom, ${COLORS.sqrt} 0px, ${COLORS.sqrt} 3px, transparent 3px, transparent 6px)`,
              filter: "drop-shadow(0 0 1px rgba(0, 0, 0, 0.85))",
            }}
          />
        ) : null}
      </div>
      <span
        className="w-10 shrink-0 text-right font-mono text-base tabular-nums"
        style={{ color: COLORS.usage }}
      >
        {pct === null ? "" : `${pct}%`}
      </span>
    </div>
  );
}

/** Stamp-staleness threshold for a member at or under the √t
 *  gate line. */
const STALE_SECONDS = 60 * 60;
/** Stamp-staleness threshold for a member over the √t gate
 *  line (adaptive: 2h over the gate, 1h otherwise). */
const STALE_OVER_GATE_SECONDS = 2 * 60 * 60;

/**
 * Member card: one usage bar per team member, every row fed by
 * the quota snapshot — bai0 included, on exactly the same footing
 * as everyone else. The member set comes from the snapshot rows
 * alone — no hardcoded list, no codename filtered out. Rows sort in
 * natural codename order and names are generated from the
 * codename (memberDisplayName in quota.ts).
 *
 * Time anchor = the stamp moment (MERGE-PLAN rule 7): the t / √t
 * markers and the sausage windows are all computed at the
 * member's stamp_ts (falling back to now when stamp_ts is null),
 * because used_pct is the reading at that moment and must be
 * compared against the week's progress at the same moment. The
 * one wall-clock use is the staleness check, which measures how
 * old the stamp itself is: the member's name (and only the name)
 * turns danger-red when the stamp is older than the member's
 * threshold, or missing entirely (stamp_ts null — never
 * stamped). The threshold adapts per member: over the √t gate
 * (used_pct above the √t percentage of the elapsed week, both
 * read at the stamp moment) gets 2h — past the gate the polling
 * cadence stretches, so a stamp can legitimately sit longer;
 * everyone else gets 1h. When the comparison cannot be made
 * (used_pct or reset unknown) the member counts as under the
 * gate: 1h.
 *
 * The cycle reset for segmentation is the snapshot's reset_at
 * when it parses, else the largest reset in the member's series.
 *
 * At the top and bottom edges of the list, six grey ticks at
 * 1/7…6/7 of the track width mark the sevenths of the week:
 * short axis-style marks at the list's two ends only, floating
 * midway in the gap between the outermost bar and the card
 * frame — nothing crosses the data area, so the reader can line
 * each sausage waist up against the ticks at both ends.
 */
function TeamCard({
  quotaRecords,
  historyRecords,
}: {
  quotaRecords: QuotaRecord[];
  historyRecords: HistoryRecord[];
}) {
  const [now, setNow] = useState(() => Math.floor(Date.now() / 1000));

  useEffect(() => {
    const timer = setInterval(() => setNow(Math.floor(Date.now() / 1000)), 30_000);
    return () => clearInterval(timer);
  }, []);

  const rows = useMemo(
    () => [...quotaRecords].sort((a, b) => compareCodename(a.who, b.who)),
    [quotaRecords],
  );

  // Member history grouped by codename.
  const historyByWho = useMemo(() => {
    const map = new Map<string, HistoryRecord[]>();
    for (const row of historyRecords) {
      const list = map.get(row.who) ?? [];
      list.push(row);
      map.set(row.who, list);
    }
    return map;
  }, [historyRecords]);

  return (
    <section
      aria-label="团队成员的周用量"
      className="rounded-xl border p-4"
      style={{ backgroundColor: COLORS.surface, borderColor: COLORS.border }}
    >
      {rows.length === 0 ? (
        <p className="text-sm" style={{ color: COLORS.dim }}>
          暂无数据
        </p>
      ) : (
        <div className="relative">
          {/* Sevenths reference ticks (1/7…6/7 of the weekly
              limit): short marks at the top and bottom ends of
              the member list only — axis ticks, not gridlines.
              They span exactly the tracks' horizontal extent:
              inset by the name column (w-12) plus the row gap on
              the left, and the percentage column (w-10) plus the
              row gap on the right. */}
          <div
            aria-hidden
            className="pointer-events-none absolute inset-y-0"
            style={{ left: 56, right: 48 }}
          >
            {[1, 2, 3, 4, 5, 6].map((k) => (
              <div
                key={`t${k}`}
                className="absolute"
                style={{
                  left: `${(k / 7) * 100}%`,
                  top: -14.5,
                  width: 2,
                  height: 8,
                  transform: "translateX(-50%)",
                  backgroundColor: COLORS.grid,
                }}
              />
            ))}
            {[1, 2, 3, 4, 5, 6].map((k) => (
              <div
                key={`b${k}`}
                className="absolute"
                style={{
                  left: `${(k / 7) * 100}%`,
                  bottom: -14.5,
                  width: 2,
                  height: 8,
                  transform: "translateX(-50%)",
                  backgroundColor: COLORS.grid,
                }}
              />
            ))}
          </div>
          {/* 行距收紧到 2px（每人 26px）：成员多，尽量一屏看全，
              不让最后一行被底部页签栏切掉。条高 14px、t/√t 标记
              上下各伸出 3px，2px 行距下标记尖离相邻条仍有 9px。 */}
          <div className="space-y-0.5">
          {rows.map((row) => {
            const name = memberDisplayName(row.who);
            const reset = parseResetAt(row.reset_at);
            // Time anchor = the stamp moment (MERGE-PLAN rule 7):
            // the markers, the over-gate comparison and the
            // sausage windows all read at stamp_ts, falling back
            // to now when the member has never stamped. Only the
            // staleness check below uses wall-clock now.
            const refNow = row.stamp_ts ?? now;
            const elapsedFrac =
              reset === null
                ? null
                : Math.min(Math.max(0, (refNow - (reset - WEEK_SECONDS)) / WEEK_SECONDS), 1);
            const timePct = elapsedFrac === null ? null : elapsedFrac * 100;
            const sqrtPct = elapsedFrac === null ? null : Math.sqrt(elapsedFrac) * 100;
            const pct =
              row.used_pct !== null && /^\d+$/.test(row.used_pct) ? Number(row.used_pct) : null;
            const overGate = pct !== null && sqrtPct !== null && pct > sqrtPct;
            const staleThreshold = overGate ? STALE_OVER_GATE_SECONDS : STALE_SECONDS;
            const stale =
              row.stamp_ts === null || now - row.stamp_ts > staleThreshold;
            const merged = [...(historyByWho.get(row.who) ?? [])].sort(
              (a, b) => a.ts - b.ts,
            );
            const segReset =
              reset ??
              (merged.length > 0 ? Math.max(...merged.map((r) => r.reset)) : null);
            const segments =
              segReset === null ? [] : recentSegments(merged, segReset, refNow);
            return (
              <UsageBar
                key={row.who}
                label={name}
                pct={pct}
                timePct={timePct}
                sqrtPct={sqrtPct}
                labelColor={stale ? COLORS.danger : undefined}
                segments={segments}
              />
            );
          })}
          </div>
        </div>
      )}
    </section>
  );
}

function UsageTab() {
  const query = useQuery({
    queryKey: ["usage-data"],
    queryFn: () => api.getUsageData({}),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useRefreshRefetch(query.refetch);

  const quotaRecords = useMemo<QuotaRecord[]>(() => query.data?.quotaRecords ?? [], [query.data]);
  const historyRecords = useMemo<HistoryRecord[]>(
    () => query.data?.historyRecords ?? [],
    [query.data],
  );

  return (
    <div className="pt-5">
      {query.error && query.data ? <StaleBadge /> : null}
      <DiagnosticsLine diagnostics={query.data?.diagnostics} />
      {query.isPending ? (
        <p className="py-16 text-center text-sm" style={{ color: COLORS.dim }}>
          读取中…
        </p>
      ) : query.isError && !query.data ? (
        <div className="py-16 text-center">
          <p className="text-sm" style={{ color: COLORS.danger }}>
            数据读取失败
          </p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="mt-4 rounded-full border px-4 text-sm"
            style={{ borderColor: COLORS.border }}
          >
            重试
          </button>
        </div>
      ) : query.data ? (
        <TeamCard quotaRecords={quotaRecords} historyRecords={historyRecords} />
      ) : null}
    </div>
  );
}
