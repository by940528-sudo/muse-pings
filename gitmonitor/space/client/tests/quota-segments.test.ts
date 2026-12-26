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
const HOUR = 3600;
const MIN = 60;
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
check(
  "(a) 窗数不足时不造窗",
  curveWindowsFromView(windows.slice(0, 3), 8).length === 3,
);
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
const anchorDrawn = buildWindows(c8);
check(
  "(c) 每窗首点＝原点锚点 (0, 0)、ts＝窗起点、已用 0",
  anchorDrawn.every((w) => {
    const p = w.paths[0]?.[0];
    return p !== undefined && p.x === 0 && p.y === 0 && p.ts === w.startMs && p.used === 0;
  }),
);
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
const gClosed = buildSnapshotGraph([
  issueA,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", [], { state: "closed" }),
]);
check("(g) 已关阻塞者不算", effectiveBlockDepth(issueA, gClosed) === 0);
const gDirect = buildSnapshotGraph([
  snapItem({ id: "i:a", ref: "ops#1", number: 1, blockedBy: ["i:b"] }),
  issueB,
]);
check(
  "(g) 单子自身 blocked_by 计入深度",
  effectiveBlockDepth(gDirect.index.get("i:a")!, gDirect) === 1,
);
const gCycle = buildSnapshotGraph([
  issueA,
  boardRow("a1", "ops#1", ["board:b1"]),
  boardRow("b1", "ops#2", ["board:a1"]),
]);
check(
  "(g) 互阻成环不死循环",
  effectiveBlockDepth(issueA, gCycle) >= 1,
);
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
const gSelfId = buildSnapshotGraph([
  snapItem({ id: "i:a", ref: "ops#1", number: 1, blockedBy: ["i:a"] }),
  boardRow("a1", "ops#1", ["board:a1"]),
]);
check(
  "(h) blocked_by 含自身 id 不算阻塞",
  effectiveBlockDepth(gSelfId.index.get("i:a")!, gSelfId) === 0 &&
    effectiveBlockDepth(gSelfId.index.get("board:a1")!, gSelfId) === 0,
);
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
const gSelfCycle = buildSnapshotGraph([
  issueSelf,
  boardRow("s1", "ops#848", ["board:s2"]),
  boardRow("s2", "ops#848", ["board:s1"]),
]);
check(
  "(h) 同单行互阻成环：深度 0、不死循环",
  effectiveBlockDepth(issueSelf, gSelfCycle) === 0,
);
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
check(
  "(i) 落在真值点读真值（10 分钟＝40×(窗序+3)，0 分钟＝0）",
  crosshairEntries(c8, 10).every((e, i) => e.used === 40 * (i + 3)) &&
    crosshairEntries(c8, 0).every((e) => e.used === 0),
);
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
check(
  "(i) 顶满后已用读真值 5000（不因图上截断变无数据）",
  crosshairEntries(curveWindowsFromView([topWin], 1), 30)[0]!.used === 5000,
);
if (failures > 0) {
  console.error(`${failures} 项断言失败`);
  process.exit(1);
}
console.log("全部断言通过");
