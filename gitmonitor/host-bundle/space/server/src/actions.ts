// Actions for the Git monitor.
//
// One data source feeds the quota tab, the 单子/PR tab and the
// widget: payload.json, the single artifact the local gitmonitor
// pipeline publishes every 5 minutes (see the header of
// privileged.ts for its shape). The privileged contract
// readMonitorPayload parses it and passes it through untouched;
// the two payload actions below derive their views from it at the
// exact calibre of the publisher's own panel view:
//
// - `getMonitorView` (quota tab + widget): one switch combination
//   (cycles / dimension) derived once — the curve windows, the
//   pie and the totals all come from this one response. The pool
//   read is account-first: when the payload carries pools.account
//   (the publisher's account-level merged pool) ONLY that pool is
//   read — the legacy members/clerk pools are never read in that
//   case, so a poisoned legacy value cannot leak into the view.
//   Only when pools.account is absent does the action fall back
//   to the legacy pools, merging members + clerk into one pool
//   (windows aligned by start/resetAt, counts summed, segments
//   step-merged). The request's `pool` field is kept for call
//   compatibility and no longer selects a source. Windows are the
//   effective pool's last `cycles` published windows (a slice,
//   never a recompute); the curve carries each window's
//   {resetAt, start, total, segments} verbatim; the pie sums the
//   dimension's per-window attribution over the selected windows
//   and always adds an "unattributed" slice (Σ unattributed, even
//   when 0), returned sorted by key. A selected window with a
//   negative unattributed means the measurement itself is broken:
//   the action throws — a program error for the server log, never
//   an error state or a negative number shipped to the page,
//   which keeps showing its last good data.
// - `getSnapshot` (单子/PR tab): the payload's snapshot section
//   as-is — the flat item list (blocked_by stays an array of item
//   ids; each issue/pull also carries the publisher's board-derived
//   work_status / work_owners, which the tab turns back into the
//   per-row status label under the number), the published counts
//   and the per-repo counts.
//
// Two tabs are out of the payload's scope and keep their own
// mirrored files, read live on every call through their own
// contracts (unchanged):
// - The member usage tab: the collector mirrors the panel's
//   team-quota-data.jsonl (member snapshot) and
//   team-usage-history.jsonl (per-member history, plus an
//   optional seed file) into this space's root every 5 minutes;
//   `getUsageData` returns the same shape as the panel's getdata
//   (quotaRecords + historyRecords) and all presentation math
//   happens on the client, per MERGE-PLAN.md.
// - The intervention tab: a derived hourly series
//   (intervention-series.json) the local collector writes into
//   this space's root every 5 minutes — 48 hour-aligned buckets.
//   bai0_named is a per-hour count with a 48-hour total;
//   stale_pool is a stock measure (open issues last updated over
//   2 hours earlier, sampled at each hour point): pre-launch hour
//   points are null and totals.stale_pool is the latest sample
//   value (the current count), null while no sample exists.
//   `getInterventionSeries` reads only that local file.
//
// Nothing in this space ever calls the GitHub API or any other
// external API: every action reads local files through the
// privileged contract, so the page's own 5-minute refetch is all
// the refreshing there is.

import { defineAction, z, type ActionsModule } from "@hatch/space-sdk";
import { QuotaContracts } from "@space/privileged";

const bucketShape = z.object({
  key: z.string(),
  count: z.number(),
});

const monitorWindowShape = z.object({
  resetAt: z.number(),
  start: z.number(),
  total: z.number(),
  segments: z.array(z.array(z.tuple([z.number(), z.number()]))),
});

const snapshotCountsShape = z.object({
  openIssues: z.number(),
  openPulls: z.number(),
  boardRows: z.number(),
  blocked: z.number(),
  staleIssues: z.number(),
  bai0Mentions: z.number(),
});

const snapshotItemShape = z.object({
  id: z.string(),
  ref: z.string(),
  kind: z.string(),
  repo: z.string(),
  repoShort: z.string(),
  // 单子/PR 恒有编号；板行条目（kind=board，阻塞图的节点）可以
  // 没有编号（ref 指向组织仓 PR 的行），此时为 null。
  number: z.number().nullable(),
  title: z.string(),
  state: z.string(),
  owner: z.string().nullable(),
  createdAt: z.number().nullable(),
  updatedAt: z.number(),
  url: z.string(),
  blockedBy: z.array(z.string()),
  blocked: z.boolean(),
  stale: z.boolean(),
  mentionsBai0: z.boolean(),
  // 发布方按板行派生的工作状态与在干的人（issue/pull 才有）：
  // workStatus ∈ doing/blocked/ready/awaiting_close/no_row（板行
  // 条目与旧发布物为空串），workOwners 是 doing/blocked 行主的
  // 成员代号。页面据此在编号下恢复状态标签（谁在干／待接／
  // 待关／被阻塞），原样透传、不在服务端加工。
  workStatus: z.string(),
  workOwners: z.array(z.string()),
});

const HOUR_MS = 60 * 60 * 1000;
const JST_OFFSET_MS = 9 * 60 * 60 * 1000;

/** The "HH:MM" JST label of an epoch-seconds moment. */
function jstClockLabel(tsSec: number): string {
  const shifted = tsSec * 1000 + JST_OFFSET_MS;
  const hh = Math.floor(shifted / HOUR_MS) % 24;
  const mm = Math.floor(shifted / 60_000) % 60;
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

type PoolWindowData = {
  resetAt: number;
  start: number;
  total: number;
  unattributed: number;
  byActor: Record<string, number>;
  byCategory: Record<string, number>;
  segments: Array<Array<[number, number]>>;
};

type PoolData = {
  lastReadingAt: number | null;
  windows: PoolWindowData[];
};

function mergeCountRecords(
  a: Record<string, number>,
  b: Record<string, number>,
): Record<string, number> {
  const out: Record<string, number> = { ...a };
  for (const [key, count] of Object.entries(b)) {
    out[key] = (out[key] ?? 0) + count;
  }
  return out;
}

/**
 * Step-merge of two pools' segment runs for the same window: at
 * every timestamp either pool reports, the merged cumulative is
 * the sum of each pool's last reported cumulative at or before
 * that moment (0 before its first point). The merged run's final
 * point therefore equals the two windows' totals summed.
 */
function mergeSegments(
  a: Array<Array<[number, number]>>,
  b: Array<Array<[number, number]>>,
): Array<Array<[number, number]>> {
  const flat = (runs: Array<Array<[number, number]>>): Array<[number, number]> =>
    runs.flatMap((run) => run).sort((x, y) => x[0] - y[0]);
  const pa = flat(a);
  const pb = flat(b);
  const cumAt = (pts: Array<[number, number]>, t: number): number => {
    let v = 0;
    for (const [pt, used] of pts) {
      if (pt > t) break;
      v = used;
    }
    return v;
  };
  const times = [...new Set([...pa, ...pb].map(([t]) => t))].sort((x, y) => x - y);
  if (times.length === 0) return [];
  return [times.map((t): [number, number] => [t, cumAt(pa, t) + cumAt(pb, t)])];
}

/**
 * Legacy fallback: merge the members and clerk pools into one.
 * The two pools publish the same window grid (verified against
 * the live payload: identical start/resetAt sets), so windows
 * align by (start, resetAt); a window present in only one pool
 * carries over with that pool's numbers alone. Counts sum,
 * attribution maps sum per key, segments step-merge (a window
 * only one pool has keeps its segments verbatim). lastReadingAt
 * is the later of the two. Called ONLY when pools.account is
 * absent — account and legacy are never read together.
 */
function mergeLegacyPools(
  members: PoolData | null,
  clerk: PoolData | null,
): PoolData | null {
  if (!members) return clerk;
  if (!clerk) return members;
  const byKey = new Map<
    string,
    {
      start: number;
      resetAt: number;
      total: number;
      unattributed: number;
      byActor: Record<string, number>;
      byCategory: Record<string, number>;
      segA: Array<Array<[number, number]>>;
      segB: Array<Array<[number, number]>>;
    }
  >();
  const add = (w: PoolWindowData, side: "segA" | "segB") => {
    const key = `${w.start}:${w.resetAt}`;
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, {
        start: w.start,
        resetAt: w.resetAt,
        total: w.total,
        unattributed: w.unattributed,
        byActor: { ...w.byActor },
        byCategory: { ...w.byCategory },
        segA: side === "segA" ? w.segments : [],
        segB: side === "segB" ? w.segments : [],
      });
      return;
    }
    existing.total += w.total;
    existing.unattributed += w.unattributed;
    existing.byActor = mergeCountRecords(existing.byActor, w.byActor);
    existing.byCategory = mergeCountRecords(existing.byCategory, w.byCategory);
    existing[side] = w.segments;
  };
  for (const w of members.windows) add(w, "segA");
  for (const w of clerk.windows) add(w, "segB");
  const windows = [...byKey.values()]
    .sort((x, y) => x.start - y.start)
    .map((w) => ({
      resetAt: w.resetAt,
      start: w.start,
      total: w.total,
      unattributed: w.unattributed,
      byActor: w.byActor,
      byCategory: w.byCategory,
      segments:
        w.segA.length === 0
          ? w.segB
          : w.segB.length === 0
            ? w.segA
            : mergeSegments(w.segA, w.segB),
    }));
  const lastReadingAt =
    members.lastReadingAt == null
      ? clerk.lastReadingAt
      : clerk.lastReadingAt == null
        ? members.lastReadingAt
        : Math.max(members.lastReadingAt, clerk.lastReadingAt);
  return { lastReadingAt, windows };
}

const emptyCounts = {
  windows: 0,
  total: 0,
  unattributed: 0,
  attributed: 0,
};

const zeroSnapshotCounts = {
  openIssues: 0,
  openPulls: 0,
  boardRows: 0,
  blocked: 0,
  staleIssues: 0,
  bai0Mentions: 0,
};

export const Actions = {
  getMonitorView: defineAction({
    description:
      "Returns one derived view of the gitmonitor payload for one switch combination (cycles: 8 | 1; dimension: \"actor\" | \"category\"; the request's pool field is accepted for compatibility and no longer selects a source), derived exactly like the publisher's panel view. Pool source is account-first and never mixed: when the payload carries pools.account, only that pool is read and the legacy members/clerk pools are ignored entirely; only when pools.account is absent does the view fall back to merging the legacy members + clerk pools (windows aligned by start/resetAt, totals/unattributed summed, attribution summed per key, segments step-merged, lastReadingAt the later of the two). Windows are the effective pool's last `cycles` published windows (a slice, never recomputed); curve windows carry {resetAt, start, total, segments} verbatim; pie sums the dimension's per-window attribution (by_actor or by_category) over the selected windows plus an always-present \"unattributed\" slice equal to Σ unattributed, sorted by key; counts = {windows, total: Σ total, unattributed: Σ unattributed, attributed: total − unattributed}; generatedAt is the payload's generated_at (epoch seconds) and lastReadingAt the effective pool's last_reading_at (epoch seconds). Payload not found (or no pool at all) → available: false with null timestamps, empty windows/pie and zero counts. Any selected window with unattributed < 0 is a broken measurement: the action throws instead of returning it (program error for the server log; the page keeps its last good data).",
    privileged: [QuotaContracts.readMonitorPayload],
    request: z.object({
      pool: z.enum(["members", "clerk"]),
      cycles: z.union([z.literal(8), z.literal(1)]),
      dimension: z.enum(["actor", "category"]),
    }),
    response: z.object({
      available: z.boolean(),
      generatedAt: z.number().nullable(),
      lastReadingAt: z.number().nullable(),
      windows: z.array(monitorWindowShape),
      pie: z.array(bucketShape),
      counts: z.object({
        windows: z.number(),
        total: z.number(),
        unattributed: z.number(),
        attributed: z.number(),
      }),
    }),
    async handler(ctx, args) {
      const payload = await ctx.executePrivileged(QuotaContracts.readMonitorPayload, {
        dir: ctx.spaceDir,
      });
      const empty = {
        available: false,
        generatedAt: null as number | null,
        lastReadingAt: null as number | null,
        windows: [] as Array<z.infer<typeof monitorWindowShape>>,
        pie: [] as Array<z.infer<typeof bucketShape>>,
        counts: { ...emptyCounts },
      };
      if (!payload.found) return empty;
      // account 优先且不并读：payload 带 pools.account 时只读
      // account，legacy 两池连碰都不碰（哪怕里面有毒值也不入
      // 账）；account 缺席时才回退把 members 与 clerk 合并读。
      const account = payload.pools.account ?? null;
      const pool: PoolData | null =
        account ??
        mergeLegacyPools(payload.pools.members ?? null, payload.pools.clerk ?? null);
      if (!pool) return { ...empty, generatedAt: payload.generatedAt };
      // 窗口＝该池已发布窗口的最后 cycles 个：只切片、不重算。
      const windows = pool.windows.slice(-args.cycles);
      // 负未归因＝测量损坏（归因超过窗口真值总量）：直接抛错、
      // 点名第一个违规窗，错误只进服务端日志；不把错误态或负
      // 数发给页面，页面保留上一次成功的数据。
      const badWindow = windows.find((w) => w.unattributed < 0);
      if (badWindow) {
        throw new Error(
          `getMonitorView 不变量被破坏：窗口 ${badWindow.start}–${badWindow.resetAt}` +
            `（JST ${jstClockLabel(badWindow.start)}–${jstClockLabel(badWindow.resetAt)}）` +
            `未归因为负（${badWindow.unattributed}），窗口总量 ${badWindow.total}`,
        );
      }
      const pieTotals = new Map<string, number>();
      let total = 0;
      let unattributed = 0;
      for (const w of windows) {
        total += w.total;
        unattributed += w.unattributed;
        const source = args.dimension === "actor" ? w.byActor : w.byCategory;
        for (const [key, count] of Object.entries(source)) {
          pieTotals.set(key, (pieTotals.get(key) ?? 0) + count);
        }
      }
      // 未归因切片恒存在（哪怕为 0），与发布方 view 同口径。
      pieTotals.set("unattributed", unattributed);
      const pie = [...pieTotals.entries()]
        .map(([key, count]) => ({ key, count }))
        .sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
      return {
        available: true,
        generatedAt: payload.generatedAt,
        lastReadingAt: pool.lastReadingAt,
        windows: windows.map((w) => ({
          resetAt: w.resetAt,
          start: w.start,
          total: w.total,
          segments: w.segments,
        })),
        pie,
        counts: {
          windows: windows.length,
          total,
          unattributed,
          attributed: total - unattributed,
        },
      };
    },
  }),

  getSnapshot: defineAction({
    description:
      "Returns the gitmonitor payload's snapshot section as-is: the flat item list (each item's blockedBy stays an array of item ids; createdAt/updatedAt are epoch seconds, createdAt null only when the payload item carries no created_at; issue/pull items carry the publisher's board-derived workStatus/workOwners verbatim, empty for board items), the published counts and the per-repo counts, plus generatedAt (the snapshot's own generated_at, epoch seconds). Payload not found (or carrying no snapshot) → available: false, null generatedAt, empty items/countsByRepo and zero counts; the page shows its waiting state. Never calls any external API.",
    privileged: [QuotaContracts.readMonitorPayload],
    request: z.object({}),
    response: z.object({
      available: z.boolean(),
      generatedAt: z.number().nullable(),
      items: z.array(snapshotItemShape),
      counts: snapshotCountsShape,
      countsByRepo: z.record(
        z.string(),
        z.object({
          openIssues: z.number(),
          openPulls: z.number(),
          repoShort: z.string(),
        }),
      ),
    }),
    async handler(ctx) {
      const payload = await ctx.executePrivileged(QuotaContracts.readMonitorPayload, {
        dir: ctx.spaceDir,
      });
      if (!payload.found || !payload.snapshot) {
        return {
          available: false,
          generatedAt: null,
          items: [],
          counts: { ...zeroSnapshotCounts },
          countsByRepo: {},
        };
      }
      return {
        available: true,
        generatedAt: payload.snapshot.generatedAt,
        items: payload.snapshot.items,
        counts: payload.snapshot.counts,
        countsByRepo: payload.snapshot.countsByRepo,
      };
    },
  }),

  getInterventionSeries: defineAction({
    description:
      "Returns the intervention series (48 hourly buckets) from the local intervention-series.json the collector writes into this space's root, read live on every call: bai0_named per-hour counts with a 48-hour total, and stale_pool as a stock measure (open issues stale over 2 hours at each hour point) whose buckets are null before the measure went live and whose total is the latest sample value, null while no sample exists. Reports available: false while the file is missing or unparseable. Never calls any external API.",
    privileged: [QuotaContracts.readInterventionSeries],
    request: z.object({}),
    response: z.object({
      available: z.boolean(),
      generatedAt: z.number().nullable(),
      bucketSeconds: z.number().nullable(),
      buckets: z.array(
        z.object({
          start: z.number(),
          bai0Named: z.number(),
          stalePool: z.number().nullable(),
        }),
      ),
      totals: z.object({
        bai0Named: z.number(),
        stalePool: z.number().nullable(),
      }),
    }),
    async handler(ctx) {
      const series = await ctx.executePrivileged(QuotaContracts.readInterventionSeries, {
        dir: ctx.spaceDir,
      });
      return {
        available: series.found,
        generatedAt: series.generatedAt,
        bucketSeconds: series.bucketSeconds,
        buckets: series.buckets,
        totals: series.totals,
      };
    },
  }),

  getUsageData: defineAction({
    description:
      "Returns the team member usage snapshot rows (quotaRecords, from the mirrored team-quota-data.jsonl) and the merged per-member usage history (historyRecords, real rows seed=false plus seed rows seed=true, from the mirrored team-usage-history files), read live on every call — the same shape as the usage panel's getdata. Empty lists while the mirror files are missing or empty.",
    privileged: [QuotaContracts.readTeamQuotaData, QuotaContracts.readUsageHistory],
    request: z.object({}),
    response: z.object({
      quotaRecords: z.array(
        z.object({
          who: z.string(),
          stamp_ts: z.number().nullable(),
          used_pct: z.string().nullable(),
          quota_rem: z.string().nullable(),
          reset_at: z.string().nullable(),
          sync_ts: z.number(),
        }),
      ),
      historyRecords: z.array(
        z.object({
          who: z.string(),
          ts: z.number(),
          pct: z.number(),
          reset: z.number(),
          seed: z.boolean(),
        }),
      ),
    }),
    async handler(ctx) {
      const quota = await ctx.executePrivileged(QuotaContracts.readTeamQuotaData, {
        dir: ctx.spaceDir,
      });
      const history = await ctx.executePrivileged(QuotaContracts.readUsageHistory, {
        dir: ctx.spaceDir,
      });
      return { quotaRecords: quota.records, historyRecords: history.records };
    },
  }),
} satisfies ActionsModule;
