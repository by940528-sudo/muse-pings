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
