// 余量图新推导校验（payload 单一数据源）：
// 一、周期切片：档位＝最近 N 个重置周期（窗），取尾 N 窗；1 档
//     恒为 8 档的最后一窗（与服务端 getMonitorView 切片同口径，
//     客户端 curveWindowsFromView 防御性重申）。
// 二、段间断线：窗口 segments 每段单独成路径，段间不产连接点；
//     段首锚点 (窗 start, 0) 是带 ts 的真值点。
// 三、顶满截断：段在第一次到达 100% 处截断并标记截断点。
// 四、饼图求和：pieDisplaySlices 的切片之和恒等于响应 pie 的
//     总和（含未归因）；未归因恒为独立切片、永不并入「其他」，
//     为 0 时也保留数据项。
// 五、状态标签：workStatusLabel 把发布方的 work_status 映射成
//     编号下的黄字（doing＝人名、ready＝行主/待接、blocked＝被阻塞、
//     awaiting_close/no_row＝待关、未知＝不编造）。
// 六、横坐标读数：crosshairEntries 全窗都列、按窗起始升序，段内
//     插值，段间缺口与晚于末点为 null（无数据），顶满后读真值。
// 七、阻塞深度（板行图）：单子的阻塞经名下板行传递——深度＝
//     开着的阻塞链最长长度（0/1/≥2 记 2），已关阻塞者不算，
//     环不死循环；子卡片的直接阻塞层与深度同出一函数。
// 八、自依赖不变量：单子与它名下板行是一个逻辑单元，自己不能
//     依赖自己——同 ref 组内的边（行等同单行、blocked_by 含自
//     己 id）一律不算阻塞；跨单链不因对方的同单内边加深。
// 运行（空间根目录）：bun client/tests/quota-segments.test.ts
// 任一断言失败即以非零码退出。

import {
  boardRowLabel,
  buildSnapshotGraph,
  buildWindows,
  crosshairEntries,
  curveWindowsFromView,
  directBlockers,
  effectiveBlockDepth,
  pieDisplaySlices,
  workStatusLabel,
  type MonitorWindow,
  type SnapshotItem,
} from "../src/quota";

const HOUR = 3600; // 秒（payload 口径）
const MIN = 60;
// 任意整点基准（epoch 秒），窗都相对它构造。
const BASE = 1797800000;

function win(
  start: number,
  total: number,
  segments: number[][][],
  extra: Partial<MonitorWindow> = {},
): MonitorWindow {
  return { resetAt: start + HOUR, start, total, segments, ...extra };
}

let failures = 0;
function check(name: string, cond: boolean, detail = "") {
  if (cond) {
    console.log(`ok - ${name}`);
  } else {
    failures += 1;
    console.error(`FAIL - ${name}${detail ? ` (${detail})` : ""}`);
  }
}

// 10 个连续小时窗 W0..W9，每窗一段、段首点恒为 [start, 0]。
const windows: MonitorWindow[] = Array.from({ length: 10 }, (_, i) => {
  const start = BASE + i * HOUR;
  return win(start, 100 * (i + 1), [
    [
      [start, 0],
      [start + 10 * MIN, 40 * (i + 1)],
      [start + 40 * MIN, 100 * (i + 1)],
    ],
  ]);
});

// (a) 周期切片：8 档取尾 8 窗、1 档只取最后一窗，且 1 档的窗
// 恒等于 8 档的最后一窗。
const c8 = curveWindowsFromView(windows, 8);
const c1 = curveWindowsFromView(windows, 1);
check("(a) 8 档恰好 8 窗", c8.length === 8, `got ${c8.length}`);
check(
  "(a) 8 档窗起点＝最后 8 个窗的起点",
  c8.every((w, i) => w.startMs === windows[i + 2]!.start * 1000),
);
check("(a) 1 档恰好 1 窗", c1.length === 1, `got ${c1.length}`);
check(
  "(a) 1 档的窗＝8 档的最后一窗",
  c1[0]!.startMs === c8[c8.length - 1]!.startMs &&
    c1[0]!.resetAt === c8[c8.length - 1]!.resetAt &&
    c1[0]!.total === c8[c8.length - 1]!.total,
);
// 响应窗数不足档位时只画已有的（切片不造窗）。
check(
  "(a) 窗数不足时不造窗",
  curveWindowsFromView(windows.slice(0, 3), 8).length === 3,
);

// (b) 段间断线：两段窗 → 两条路径，路径点集互不相交、无连接点，
// 点值与点序与 payload 原样一致（不钳平：第二段中途回落保留）。
const gapStart = BASE + 20 * HOUR;
const gapWin = win(gapStart, 900, [
  [
    [gapStart, 0],
    [gapStart + 10 * MIN, 500],
    [gapStart + 20 * MIN, 700],
  ],
  [
    [gapStart + 35 * MIN, 650],
    [gapStart + 50 * MIN, 900],
  ],
]);
const gapDrawn = buildWindows(curveWindowsFromView([gapWin], 1))[0]!;
check("(b) 两段产两条路径", gapDrawn.paths.length === 2, `got ${gapDrawn.paths.length}`);
const pathTs = gapDrawn.paths.map((p) => new Set(p.map((pt) => pt.ts)));
check(
  "(b) 两条路径点集不相交（段间不产连接点）",
  gapDrawn.paths.length === 2 &&
    [...(pathTs[0] ?? [])].every((ts) => !(pathTs[1]?.has(ts) ?? false)),
);
check(
  "(b) 点值原样（第二段 650 的回落不被钳平）",
  gapDrawn.paths[1]?.[0]?.y === (650 / 5000) * 100 &&
    gapDrawn.paths[1]?.[0]?.ts === (gapStart + 35 * MIN) * 1000,
);
check(
  "(b) 第一段末点 x＝20、第二段首点 x＝35（缺口留在段间）",
  gapDrawn.paths[0]?.[gapDrawn.paths[0].length - 1]?.x === 20 &&
    gapDrawn.paths[1]?.[0]?.x === 35,
);

// (c) 段首锚点：每窗第一段第一点＝(窗 start, 0)，映射后落在
// 原点、带 ts、已用 0（真值点）。
const anchorDrawn = buildWindows(c8);
check(
  "(c) 每窗首点＝原点锚点 (0, 0)、ts＝窗起点、已用 0",
  anchorDrawn.every((w) => {
    const p = w.paths[0]?.[0];
    return p !== undefined && p.x === 0 && p.y === 0 && p.ts === w.startMs && p.used === 0;
  }),
);

// (d) 顶满截断：段中途到达 100% 时在该点截断、其后同段点不画，
// 截断点被标记；未顶满的段点列完整。
const topStart = BASE + 30 * HOUR;
const topWin = win(topStart, 5000, [
  [
    [topStart, 0],
    [topStart + 10 * MIN, 3000],
    [topStart + 20 * MIN, 5000],
    [topStart + 30 * MIN, 5000],
  ],
]);
const topDrawn = buildWindows(curveWindowsFromView([topWin], 1))[0]!;
check(
  "(d) 顶满段截断在第一次到达 100% 的点（x＝20）",
  topDrawn.paths[0]?.length === 3 && topDrawn.paths[0]?.[2]?.x === 20,
  `got len ${topDrawn.paths[0]?.length}`,
);
check(
  "(d) 截断点被标记（top 指向该段与 x）",
  topDrawn.top?.pathIdx === 0 && topDrawn.top?.x === 20,
);
check(
  "(d) 未顶满窗 top 为 null、点列完整",
  gapDrawn.top === null && gapDrawn.paths.every((p, i) => p.length === gapWin.segments[i]!.length),
);

// (e) 饼图求和含未归因：切片之和＝pie 总和；未归因独立成片、
// 为 0 时仍在；超过 7 项时尾部并入「其他」但未归因不并入。
const pie1 = [
  { key: "bai1", count: 30 },
  { key: "bai2", count: 10 },
  { key: "unattributed", count: 60 },
];
const slices1 = pieDisplaySlices(pie1);
check(
  "(e) 切片之和＝pie 总和（含未归因）",
  slices1.reduce((s, x) => s + x.value, 0) === 100,
);
check(
  "(e) 未归因是独立切片、成员键显示中文名",
  slices1.some((s) => s.kind === "unattributed" && s.value === 60) &&
    slices1.some((s) => s.name === "白一" && s.value === 30),
);
const slicesZero = pieDisplaySlices(
  [
    { key: "bai3", count: 5 },
    { key: "unattributed", count: 0 },
  ],
);
check(
  "(e) 未归因为 0 时仍保留数据项",
  slicesZero.some((s) => s.kind === "unattributed" && s.value === 0),
);
check(
  "(e) 成员键显示中文名",
  slicesZero.some((s) => s.name === "白三" && s.value === 5),
);
const manyPie = [
  ...Array.from({ length: 9 }, (_, i) => ({ key: `bai${i + 1}`, count: 100 - i * 10 })),
  { key: "unattributed", count: 7 },
];
const slicesMany = pieDisplaySlices(manyPie);
const otherSlice = slicesMany.find((s) => s.kind === "other");
check(
  "(e) 超过 7 项：前 7 成片、其余并入「其他」、未归因不并入",
  slicesMany.filter((s) => s.kind === "item").length === 7 &&
    otherSlice !== undefined &&
    otherSlice.value === 30 + 20 &&
    slicesMany.some((s) => s.kind === "unattributed" && s.value === 7) &&
    slicesMany.reduce((s, x) => s + x.value, 0) ===
      manyPie.reduce((s, x) => s + x.count, 0),
);

// (f) 状态标签：work_status → 编号下黄字。
function snapItem(partial: Partial<SnapshotItem>): SnapshotItem {
  return {
    id: "by940528-sudo/muse-ops#1",
    ref: "ops#1",
    kind: "issue",
    repo: "by940528-sudo/muse-ops",
    repoShort: "ops",
    number: 1,
    title: "标题",
    state: "open",
    owner: null,
    createdAt: null,
    updatedAt: 0,
    url: "",
    blockedBy: [],
    blocked: false,
    stale: false,
    mentionsBai0: false,
    workStatus: "",
    workOwners: [],
    ...partial,
  };
}
check(
  "(f) doing 显示在干的人（单个/多个）",
  workStatusLabel(snapItem({ workStatus: "doing", workOwners: ["bai5"] })) === "白五" &&
    workStatusLabel(
      snapItem({ workStatus: "doing", workOwners: ["bai10", "bai11"] }),
    ) === "白十、白十一",
);
check(
  "(f) ready 无行主＝待接、有行主＝人名、blocked＝被阻塞",
  workStatusLabel(snapItem({ workStatus: "ready" })) === "待接" &&
    workStatusLabel(
      snapItem({ workStatus: "ready", workOwners: ["bai0"] }),
    ) === "白零" &&
    workStatusLabel(
      snapItem({ workStatus: "ready", workOwners: ["bai1"] }),
    ) === "白一" &&
    workStatusLabel(snapItem({ workStatus: "blocked" })) === "被阻塞",
);
check(
  "(f) awaiting_close 与 no_row 都是待关",
  workStatusLabel(snapItem({ workStatus: "awaiting_close" })) === "待关" &&
    workStatusLabel(snapItem({ workStatus: "no_row" })) === "待关",
);
check(
  "(f) 空串/未知状态不编造标签、doing 无人不显示",
  workStatusLabel(snapItem({ workStatus: "" })) === null &&
    workStatusLabel(snapItem({ workStatus: "weird" })) === null &&
    workStatusLabel(snapItem({ workStatus: "doing", workOwners: [] })) === null,
);
check(
  "(f) 板行标签：行主是人显示人名、pool/无主显示待接",
  boardRowLabel(snapItem({ kind: "board", owner: "bai7" })) === "白七" &&
    boardRowLabel(snapItem({ kind: "board", owner: "pool" })) === "待接" &&
    boardRowLabel(snapItem({ kind: "board", owner: null })) === "待接",
);

// (g) 阻塞深度（板行图）：行按 ref 挂靠单子，blocked_by 在行间连链。
function boardRow(
  id: string,
  ref: string,
  blockedBy: string[] = [],
  partial: Partial<SnapshotItem> = {},
): SnapshotItem {
  return snapItem({
    id: `board:${id}`,
    ref,
    kind: "board",
    repo: "by940528-sudo/muse-ops",
    repoShort: "ops",
    number: 1,
    owner: "pool",
    ...partial,
    blockedBy,
  });
}
const issueA = snapItem({ id: "i:a", ref: "ops#1", number: 1 });
const issueB = snapItem({ id: "i:b", ref: "ops#2", number: 2 });
// A 的行 a1 被 B 的行 b1 阻塞，b1 不被阻塞 → A 一层阻塞。
const gOne = buildSnapshotGraph([
  issueA,
  issueB,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2"),
]);
check(
  "(g) 无阻塞＝0、直接阻塞者不被阻塞＝1",
  effectiveBlockDepth(issueB, gOne) === 0 && effectiveBlockDepth(issueA, gOne) === 1,
);
check(
  "(g) 直接阻塞层＝阻塞了名下行的那一行",
  directBlockers(issueA, gOne).map((b) => b.id).join() === "board:b1",
);
// 链再深一节：b1 被 C 的行 c1 阻塞 → A 多层（记 2）。
const issueC = snapItem({ id: "i:c", ref: "ops#3", number: 3 });
const gDeep = buildSnapshotGraph([
  issueA,
  issueB,
  issueC,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", ["board:c1"]),
  boardRow("c1", "ops#3"),
]);
check(
  "(g) 阻塞者还被阻塞＝多层（记 2），中节自身＝1",
  effectiveBlockDepth(issueA, gDeep) === 2 && effectiveBlockDepth(issueB, gDeep) === 1,
);
// 已关的阻塞者不构成阻塞。
const gClosed = buildSnapshotGraph([
  issueA,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", [], { state: "closed" }),
]);
check("(g) 已关阻塞者不算", effectiveBlockDepth(issueA, gClosed) === 0);
// 单子自身 blocked_by（GitHub 侧）同样计入：A 直接被 B 阻塞、B 不被阻塞＝1。
const gDirect = buildSnapshotGraph([
  snapItem({ id: "i:a", ref: "ops#1", number: 1, blockedBy: ["i:b"] }),
  issueB,
]);
check(
  "(g) 单子自身 blocked_by 计入深度",
  effectiveBlockDepth(gDirect.index.get("i:a")!, gDirect) === 1,
);
// 环：a1 与 b1 互阻 → 不死循环、深度有限（≥1）。
const gCycle = buildSnapshotGraph([
  issueA,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", ["board:a1"]),
]);
check(
  "(g) 互阻成环不死循环",
  effectiveBlockDepth(issueA, gCycle) >= 1,
);

// (h) 自依赖不变量（2026-12-22 回归钉死）：单子与名下板行是一个
// 逻辑单元，自己不能依赖自己。真实样本 ops#848：名下行 7648 的
// blocked_by 指向同单行 7632 → 单子不得被算成被自己阻塞。
const issueSelf = snapItem({ id: "i:s", ref: "ops#848", number: 848 });
const gSelfRows = buildSnapshotGraph([
  issueSelf,
  boardRow("7632", "ops#848"),
  boardRow("7648", "ops#848", ["board:7632"]),
]);
check(
  "(h) 同单行互等不算阻塞：深度 0、直接阻塞层为空",
  effectiveBlockDepth(issueSelf, gSelfRows) === 0 &&
    directBlockers(issueSelf, gSelfRows).length === 0,
);
check(
  "(h) 板行等同单的另一行：该行自身深度也为 0",
  effectiveBlockDepth(gSelfRows.index.get("board:7648")!, gSelfRows) === 0 &&
    directBlockers(gSelfRows.index.get("board:7648")!, gSelfRows).length === 0,
);
// blocked_by 字面含自己的 id（单子与板行各一例）→ 不是阻塞边。
const gSelfId = buildSnapshotGraph([
  snapItem({ id: "i:a", ref: "ops#1", number: 1, blockedBy: ["i:a"] }),
  boardRow("a1", "ops#1", ["board:a1"]),
]);
check(
  "(h) blocked_by 含自身 id 不算阻塞",
  effectiveBlockDepth(gSelfId.index.get("i:a")!, gSelfId) === 0 &&
    effectiveBlockDepth(gSelfId.index.get("board:a1")!, gSelfId) === 0,
);
// 自依赖与真阻塞并存：只剔自边，真阻塞照常算一层。
const gSelfMixed = buildSnapshotGraph([
  snapItem({ id: "i:a", ref: "ops#1", number: 1, blockedBy: ["i:a", "i:b"] }),
  issueB,
]);
check(
  "(h) 自边与真阻塞并存：只算真阻塞一层",
  effectiveBlockDepth(gSelfMixed.index.get("i:a")!, gSelfMixed) === 1 &&
    directBlockers(gSelfMixed.index.get("i:a")!, gSelfMixed)
      .map((b) => b.id)
      .join() === "i:b",
);
// 跨单链不被对方的同单内边加深：A 的行等 B 的行 b1，b1 只等它
// 同单的 b2 → A 是一层阻塞（不是多层），B 本身未阻塞。
const gCrossSelf = buildSnapshotGraph([
  issueA,
  issueB,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", ["board:b2"]),
  boardRow("b2", "ops#2"),
]);
check(
  "(h) 对方行只等同单行：A 仍是一层、B 未阻塞",
  effectiveBlockDepth(issueA, gCrossSelf) === 1 &&
    effectiveBlockDepth(issueB, gCrossSelf) === 0,
);
// 同单内成环：两行互等 → 不死循环、深度 0。
const gSelfCycle = buildSnapshotGraph([
  issueSelf,
  boardRow("s1", "ops#848", ["board:s2"]),
  boardRow("s2", "ops#848", ["board:s1"]),
]);
check(
  "(h) 同单行互阻成环：深度 0、不死循环",
  effectiveBlockDepth(issueSelf, gSelfCycle) === 0,
);

// (i) 横坐标读数（悬浮窗）：8 档在窗内第 25 分钟——8 条全列、
// 按窗起始升序、当前窗标 isCurrent；每窗点列 [0,0]→[10,40k]
// →[40,100k]，25 分钟在 10 与 40 之间线性插值＝70k（k＝窗序+3）。
const cross25 = crosshairEntries(c8, 25);
check("(i) 8 档横坐标读数恰好 8 条全列", cross25.length === 8, `got ${cross25.length}`);
check(
  "(i) 按窗起始时间升序、仅最后一窗是当前窗",
  cross25.every(
    (e, i) =>
      e.startMs === c8[i]!.startMs && e.isCurrent === (i === cross25.length - 1),
  ),
);
check(
  "(i) 段内插值：第 25 分钟已用＝70×(窗序+3)",
  cross25.every((e, i) => e.used === 70 * (i + 3)),
  JSON.stringify(cross25.map((e) => e.used)),
);
// 恰落在真值点上读真值（第 10 分钟＝40k）；第 0 分钟已用 0。
check(
  "(i) 落在真值点读真值（10 分钟＝40×(窗序+3)，0 分钟＝0）",
  crosshairEntries(c8, 10).every((e, i) => e.used === 40 * (i + 3)) &&
    crosshairEntries(c8, 0).every((e) => e.used === 0),
);
// 段间缺口（gapWin 20–35 分钟无段）与晚于末点（当前窗未走到）
// 都是无数据 null，不跨段插值、不外推；缺口两侧段内照常有值。
const gapCross = (x: number) =>
  crosshairEntries(curveWindowsFromView([gapWin], 1), x)[0]!.used;
check(
  "(i) 缺口内无数据、段内有值（27 分钟 null，15 分钟插值 600，41 分钟插值 750）",
  gapCross(27) === null && gapCross(15) === 600 && gapCross(41) === 750,
  `27=${gapCross(27)} 15=${gapCross(15)} 41=${gapCross(41)}`,
);
check(
  "(i) 晚于最后一个真实点无数据（gapWin 55 分钟 null，50 分钟＝900）",
  gapCross(55) === null && gapCross(50) === 900,
);
// 顶满窗：图上截断在 20 分钟，但 30 分钟已用仍读真值 5000。
check(
  "(i) 顶满后已用读真值 5000（不因图上截断变无数据）",
  crosshairEntries(curveWindowsFromView([topWin], 1), 30)[0]!.used === 5000,
);


if (failures > 0) {
  console.error(`${failures} 项断言失败`);
  process.exit(1);
}
console.log("全部断言通过");
