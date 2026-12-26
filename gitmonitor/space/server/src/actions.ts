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
//   (cycles × counter, both required) derived once — the curve
//   windows, the pie and the totals all come from this one
//   response. The pool read is pools.account, the publisher's
//   account-level merged pool — the only pool read. Windows are
//   that counter's last `cycles` marked windows (a slice, never a
//   recompute); the curve carries each window's {resetAt, start,
//   total, segments} verbatim; the pie sums the per-member
//   attribution over the selected windows and always adds an
//   "unattributed" slice (Σ unattributed, even when 0), returned
//   sorted by key. Broken windows — no counter mark, or negative
//   unattributed (attribution over total) — are isolated from the
//   view and counted in `diagnostics`; one bad window never
//   blanks the whole tab, and the isolation is never silent.
//   Payload schema + warnings pass through on both payload
//   actions so publisher-side problems show on the page.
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
//   team-usage-history.jsonl (per-member history) into this
//   space's root every 5 minutes;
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
import { selectCounterWindows, type Counter } from "./counter";

const bucketShape = z.object({
  key: z.string(),
  count: z.number(),
});

const diagnosticShape = z.object({
  code: z.string(),
  detail: z.string(),
  count: z.number(),
});

const warningShape = z.object({
  code: z.string(),
  detail: z.string(),
  pool: z.string().nullable(),
  resetAt: z.number().nullable(),
  severity: z.string(),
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
  mentionsBai0: z.boolean(),
  // 发布方按板行派生的工作状态与在干的人（issue/pull 才有）：
  // workStatus ∈ doing/blocked/ready/awaiting_close/no_row（板行
  // 条目为空串），workOwners 是 doing/blocked 行主的
  // 成员代号。页面据此在编号下恢复状态标签（谁在干／待接／
  // 待关／被阻塞），原样透传、不在服务端加工。
  workStatus: z.string(),
  workOwners: z.array(z.string()),
});

type PoolWindowData = {
  resetAt: number;
  start: number;
  total: number;
  unattributed: number;
  byActor: Record<string, number>;
  segments: Array<Array<[number, number]>>;
  counter?: Counter | null;
};

type PoolData = {
  lastReadingAt: number | null;
  windows: PoolWindowData[];
};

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
  bai0Mentions: 0,
};

export const Actions = {
  getMonitorView: defineAction({
    description:
      "Returns one derived view of the gitmonitor payload (cycles: 8 | 1, counter: a | b, both required), member dimension only. Pool source is pools.account. Windows are the counter's last cycles marked windows; unmarked and negative-unattributed windows are isolated and counted in diagnostics. Pie sums by_actor over selected windows plus unattributed slice. Payload schema/warnings pass through.",
    privileged: [QuotaContracts.readMonitorPayload],
    request: z.object({
      cycles: z.union([z.literal(8), z.literal(1)]),
      // 两个偏移重置计数器拆开看：a=/rate_limit core，b=issues
      // 响应头。分套只认发布方记录的计数器身份（window.counter），
      // 无标记窗隔离报诊断、不猜套（counter.ts）。必填、无缺省：
      // 调用方必须明说看哪一套。
      counter: z.enum(["a", "b"]),
    }),
    response: z.object({
      available: z.boolean(),
      schema: z.number().nullable(),
      generatedAt: z.number().nullable(),
      warnings: z.array(warningShape),
      diagnostics: z.array(diagnosticShape),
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
        schema: payload.schema,
        generatedAt: null as number | null,
        warnings: payload.warnings,
        diagnostics: payload.diagnostics,
        lastReadingAt: null as number | null,
        windows: [] as Array<z.infer<typeof monitorWindowShape>>,
        pie: [] as Array<z.infer<typeof bucketShape>>,
        counts: { ...emptyCounts },
      };
      if (!payload.found) return empty;
      const pool: PoolData | null = payload.pools.account ?? null;
      if (!pool) return { ...empty, generatedAt: payload.generatedAt };
      // 先按计数器标记分套，再取该套最后 cycles 个好窗：两套
      // 交错混排时 8 档实际只覆盖约 4 小时，分开后每套 8 窗即
      // 最近约 8 小时。无标记窗隔离（不猜套）；负未归因窗
      // （归因超过窗口总量＝测量损坏）同样隔离该窗——都不整
      // 动作抛错、不把负数发给页面，隔离计数进 diagnostics
      // 在页面上可见，好窗照常出图。
      const { windows: marked, unmarked } = selectCounterWindows(
        pool.windows,
        args.counter,
      );
      const negative = marked.filter((w) => w.unattributed < 0);
      const diagnostics = [...payload.diagnostics];
      if (unmarked.length > 0) {
        diagnostics.push({
          code: "unmarked_counter_windows",
          detail: "窗缺计数器标记，已隔离（不按相位猜套）",
          count: unmarked.length,
        });
      }
      if (negative.length > 0) {
        diagnostics.push({
          code: "negative_unattributed_windows",
          detail: "窗未归因为负（归因超过总量），已隔离该窗",
          count: negative.length,
        });
      }
      const windows = marked
        .filter((w) => w.unattributed >= 0)
        .slice(-args.cycles);
      const pieTotals = new Map<string, number>();
      let total = 0;
      let unattributed = 0;
      for (const w of windows) {
        total += w.total;
        unattributed += w.unattributed;
        const source = w.byActor;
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
        schema: payload.schema,
        generatedAt: payload.generatedAt,
        warnings: payload.warnings,
        diagnostics,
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
      schema: z.number().nullable(),
      generatedAt: z.number().nullable(),
      warnings: z.array(warningShape),
      diagnostics: z.array(diagnosticShape),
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
          schema: payload.schema,
          generatedAt: null,
          warnings: payload.warnings,
          diagnostics: payload.diagnostics,
          items: [],
          counts: { ...zeroSnapshotCounts },
          countsByRepo: {},
        };
      }
      return {
        available: true,
        schema: payload.schema,
        generatedAt: payload.snapshot.generatedAt,
        warnings: payload.warnings,
        diagnostics: payload.diagnostics,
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
      diagnostics: z.array(diagnosticShape),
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
        diagnostics: series.diagnostics,
      };
    },
  }),

  getUsageData: defineAction({
    description:
      "Returns the team member usage snapshot rows (quotaRecords, from the mirrored team-quota-data.jsonl) and the per-member usage history (historyRecords, from the mirrored team-usage-history.jsonl), read live on every call — the same shape as the usage panel's getdata. Malformed rows are isolated and counted in diagnostics; a numeric used_pct is coerced to string and reported. Empty lists while the mirror files are missing or empty.",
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
        }),
      ),
      diagnostics: z.array(diagnosticShape),
    }),
    async handler(ctx) {
      const quota = await ctx.executePrivileged(QuotaContracts.readTeamQuotaData, {
        dir: ctx.spaceDir,
      });
      const history = await ctx.executePrivileged(QuotaContracts.readUsageHistory, {
        dir: ctx.spaceDir,
      });
      return {
        quotaRecords: quota.records,
        historyRecords: history.records,
        diagnostics: [...quota.diagnostics, ...history.diagnostics],
      };
    },
  }),
} satisfies ActionsModule;
