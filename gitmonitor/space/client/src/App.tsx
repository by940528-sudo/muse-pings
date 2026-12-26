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
const QUERY_RETRY = {
  retry: 3,
  retryDelay: (attempt: number) => Math.min(30_000, 1000 * 2 ** attempt),
} as const;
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
const BLUE = "#7aa2f7";
const GREEN = "#34d399";
const YELLOW = "#f5b83d";
const PINK = "#f472b6";
const RED = "#f87171";
const DIM = "#8b98a9";
const PIE_COLORS = [BLUE, GREEN, YELLOW, PINK, "#a78bfa", "#22d3ee", RED, "#a3e635"];
const OTHER_COLOR = "#64748b";
const UNATTRIBUTED_COLOR = "#9ca3af";
const CYCLES = [8, 1] as const;
type Cycles = (typeof CYCLES)[number];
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
  const [tab, setTab] = useState<Tab>(initialTab);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(TAB_STORAGE_KEY, tab);
    } catch {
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
function QuotaTab() {
  const [cycles, setCycles] = useState<Cycles>(8);
  const [counter, setCounter] = useState<Counter>("b");
  const view = useQuery({
    queryKey: ["monitor-view", cycles, counter],
    queryFn: () => api.getMonitorView({ cycles, counter }),
    refetchInterval: REFETCH_MS,
    ...QUERY_RETRY,
  });
  useRefreshRefetch(view.refetch);
  const data = view.data;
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
function OverlayChart({ windows: curveWindows }: { windows: CurveWindow[] }) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const scrubbingRef = useRef(false);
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
  const [selectedX, setSelectedX] = useState<number | null>(null);
  const entries = useMemo(
    () => (selectedX != null ? crosshairEntries(curveWindows, selectedX) : []),
    [curveWindows, selectedX],
  );
  const currentEntry = entries[entries.length - 1];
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
  const maxRank = windows.length - 2;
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
                const rank = windows.length - 2 - i;
                const opacity = isCurrent
                  ? 1
                  : maxRank <= 0
                    ? 0.55
                    : 0.55 - 0.47 * (rank / maxRank);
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
  data: MonitorView | undefined;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  useEffect(() => {
    setSelected(null);
  }, [cycles]);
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
type InterventionResponse = ApiResponse<typeof api, "getInterventionSeries">;
type InterventionBucket = InterventionResponse["buckets"][number];
function dateHourTickLabel(epochSec: number): string {
  const d = new Date(epochSec * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:00`;
}
function minuteLabel(epochMs: number): string {
  const d = new Date(epochMs);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
function HourlySeriesChart({
  points,
  ariaLabel,
  selectedX,
  onSelect,
}: {
  points: Array<{ x: number; v: number | null }>;
  ariaLabel: string;
  selectedX: number | null;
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
function depthColor(depth: BlockDepth): string {
  return depth === 0 ? GREEN : depth === 1 ? YELLOW : RED;
}
function itemTimesLabel(item: SnapshotItem, now: number): string {
  const updated = `更新 ${formatRelative(item.updatedAt * 1000, now)}`;
  return item.createdAt != null
    ? `创建 ${formatRelative(item.createdAt * 1000, now)} · ${updated}`
    : updated;
}
const MAX_BLOCK_DEPTH = 8;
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
  const depth: BlockDepth = effectiveBlockDepth(item, graph, childPath);
  const numberLabel =
    item.number != null ? `#${item.number}` : item.ref;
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
type UsageResponse = ApiResponse<typeof api, "getUsageData">;
type QuotaRecord = UsageResponse["quotaRecords"][number];
type HistoryRecord = UsageResponse["historyRecords"][number];
const BAR_HEIGHT = 14;
const WAIST_DEPTH = BAR_HEIGHT * 0.35;
const WAIST_HALF_PCT = 1.75;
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
function UsageBar({
  label,
  pct,
  timePct,
  sqrtPct,
  labelColor,
  segments,
}: {
  label: string;
  labelColor?: string;
  pct: number | null;
  timePct: number | null;
  sqrtPct: number | null;
  segments?: Segment[];
}) {
  const marker = timePct === null ? null : Math.max(0, Math.min(100, timePct));
  const sqrtMarker = sqrtPct === null ? null : Math.max(0, Math.min(100, sqrtPct));
  const fill = pct === null ? 0 : Math.max(0, Math.min(100, pct));
  const segs = pct === null ? [] : (segments ?? []);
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
const STALE_SECONDS = 60 * 60;
const STALE_OVER_GATE_SECONDS = 2 * 60 * 60;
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
          {}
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
          {}
          <div className="space-y-0.5">
          {rows.map((row) => {
            const name = memberDisplayName(row.who);
            const reset = parseResetAt(row.reset_at);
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
