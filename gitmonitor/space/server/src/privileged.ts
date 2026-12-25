// Host-only readers for this monitor's external data files.
//
// Action code runs in the portable sandbox and may not touch the
// filesystem, so the reads live here as privileged handlers. This space
// never writes any of these files; all are produced by external
// collectors.
//
// 1. payload.json — the gitmonitor pipeline's single published
//    artifact (rewritten by the local gitmonitor every 5 minutes).
//    It is the ONLY data source for the 单子/PR tab, the git 余量
//    tab and the widget:
//      {"generated_at": epoch seconds,
//       "pools": {"account" | "members" | "clerk": {
//         "last_reading_at": epoch seconds,
//         "windows": [{"reset_at", "start", "counter"? ("a"|"b",
//                      absent on legacy windows), "total", "unattributed",
//                      "by_actor": {actor: count},
//                      "segments": [[[epoch seconds, cumulative
//                      used], ...], ...]}]}},
//       "snapshot": {"generated_at": epoch seconds,
//                    "stale_seconds": number,
//                    "items": [{"id", "ref", "kind", "repo",
//                               "repo_short", "number", "title",
//                               "state", "owner", "created_at",
//                               "updated_at",
//                               "url", "blocked_by": [id, ...],
//                               "blocked", "stale",
//                               "mentions_bai0",
//                               "board_state",
//                               "work_status", "work_owners"}],
//                    "counts": {"open_issues", "open_pulls",
//                               "board_rows", "blocked",
//                               "stale_issues", "bai0_mentions"},
//                    "counts_by_repo": {repo: {"open_issues",
//                               "open_pulls", "repo_short"}}}}
//    A window's segments are disjoint point runs: each run is one
//    unbroken stretch of readings, and the first point of a
//    window's first run is always [window start, 0]. The reader
//    parses the file and passes it through with field names in
//    camelCase — values and segments are never recomputed,
//    stitched or smoothed here; all derivation lives in the
//    actions, at the same calibre as the publisher's own view.
//    The canonical copy lives in the gitmonitor host's data
//    directory (read by absolute path, the same way the usage
//    mirrors below are read from the panel space's root); copies
//    in this space's root or the working directory are fallbacks.
//    Nothing in this space ever calls the GitHub API, so the
//    monitor costs the shared REST pool nothing.
// 2. team-quota-data.jsonl / team-usage-history.jsonl (plus the
//    optional team-usage-history-seed.jsonl) — the usage panel's
//    member-quota snapshot and per-member usage history, mirrored
//    byte-for-byte into this space's root by the collector every
//    5 minutes (see MERGE-PLAN.md). The 用量 tab reads them live
//    through the two contracts below, exactly the way the panel's
//    own getdata does; this space never writes them.
// 3. intervention-series.json — the derived hourly series behind
//    the 人工介入 tab: 48 hour-aligned buckets. bai0_named is a
//    per-hour count (times bai0 was named on a pool row) with a
//    48-hour total; stale_pool is a stock measure — at each hour
//    point, how many open issues were last updated over 2 hours
//    earlier — so its "total" is the latest sample (the current
//    count, not a 48-hour sum), and hour points from before the
//    measure went live are null (no data), never 0. Written into
//    this space's root by the local collector every 5 minutes.
//    Read live, never written, and — like the payload — nothing
//    here calls any external API.

import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { definePrivilegedContracts, definePrivilegedHandlers, z } from "@hatch/space-sdk";

export const QuotaContracts = definePrivilegedContracts({
  // Reads and parses payload.json, the gitmonitor pipeline's
  // single published artifact (see item 1 in the file header).
  // The parse is a pass-through: snake_case field names become
  // camelCase, and every number, count map and segment point is
  // carried across exactly as published — no recomputation of any
  // kind. Malformed windows/items are skipped; a pool or the
  // snapshot that is absent reads as null. `found` is false while
  // no candidate file exists or the file does not parse as a JSON
  // object — the actions then report their empty forms and the
  // page shows its waiting state.
  readMonitorPayload: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      found: z.boolean(),
      generatedAt: z.number().nullable(),
      pools: z.object({
        // account 是发布方新出的账号级合并池：键可以整个缺席
        // （旧发布物只有 members/clerk 两池），在场时也可能为
        // null。三池一律可选＋可空，缺哪个读到哪个，合并与
        // 优先级的口径在动作层（getMonitorView）。
        account: z
          .object({
            lastReadingAt: z.number().nullable(),
            windows: z.array(
              z.object({
                resetAt: z.number(),
                start: z.number(),
                total: z.number(),
                unattributed: z.number(),
                byActor: z.record(z.string(), z.number()),
                segments: z.array(z.array(z.tuple([z.number(), z.number()]))),
                // 计数器身份（a=/rate_limit、b=issues 探针），
                // 发布方记录于读数时；旧窗缺席为 null，分套走
                // 相位聚类（counter.ts）。相位会漂移，身份才是
                // 分套依据，起始分钟不是。
                counter: z.enum(["a", "b"]).nullable(),
              }),
            ),
          })
          .nullable()
          .optional(),
        members: z
          .object({
            lastReadingAt: z.number().nullable(),
            windows: z.array(
              z.object({
                resetAt: z.number(),
                start: z.number(),
                total: z.number(),
                unattributed: z.number(),
                byActor: z.record(z.string(), z.number()),
                segments: z.array(z.array(z.tuple([z.number(), z.number()]))),
                // 计数器身份（a=/rate_limit、b=issues 探针），
                // 发布方记录于读数时；旧窗缺席为 null，分套走
                // 相位聚类（counter.ts）。相位会漂移，身份才是
                // 分套依据，起始分钟不是。
                counter: z.enum(["a", "b"]).nullable(),
              }),
            ),
          })
          .nullable()
          .optional(),
        clerk: z
          .object({
            lastReadingAt: z.number().nullable(),
            windows: z.array(
              z.object({
                resetAt: z.number(),
                start: z.number(),
                total: z.number(),
                unattributed: z.number(),
                byActor: z.record(z.string(), z.number()),
                segments: z.array(z.array(z.tuple([z.number(), z.number()]))),
                // 计数器身份（a=/rate_limit、b=issues 探针），
                // 发布方记录于读数时；旧窗缺席为 null，分套走
                // 相位聚类（counter.ts）。相位会漂移，身份才是
                // 分套依据，起始分钟不是。
                counter: z.enum(["a", "b"]).nullable(),
              }),
            ),
          })
          .nullable()
          .optional(),
      }),
      snapshot: z
        .object({
          generatedAt: z.number().nullable(),
          staleSeconds: z.number().nullable(),
          items: z.array(
            z.object({
              id: z.string(),
              ref: z.string(),
              kind: z.string(),
              repo: z.string(),
              repoShort: z.string(),
              // 板行条目可以没有编号（ref 指向组织仓 PR 的行
              // repo/number 为空）；单子/PR 恒有编号。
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
              // 发布方按板行派生的工作状态（issue/pull 才有，板行
              // 条目为空串）：doing（有人在干，workOwners 是其代号）
              // ／blocked／ready（待接）／awaiting_close（待关）／
              // no_row（名下无板行）。原样透传，页面据此恢复编号
              // 下的状态标签；旧发布物缺这两键时为空串／空数组。
              workStatus: z.string(),
              workOwners: z.array(z.string()),
            }),
          ),
          counts: z.object({
            openIssues: z.number(),
            openPulls: z.number(),
            boardRows: z.number(),
            blocked: z.number(),
            staleIssues: z.number(),
            bai0Mentions: z.number(),
          }),
          countsByRepo: z.record(
            z.string(),
            z.object({
              openIssues: z.number(),
              openPulls: z.number(),
              repoShort: z.string(),
            }),
          ),
        })
        .nullable(),
    }),
  },
  // Reads and parses team-quota-data.jsonl, the member quota
  // snapshot the collector mirrors into this space's root (one row
  // per member, rewritten wholesale every 5 minutes — a snapshot,
  // not a time series). stamp_ts is the member's last stamp moment
  // (null when they never stamped); used_pct / quota_rem / reset_at
  // are the stamp's own raw strings ("47", "3756", "unknown", or an
  // epoch-seconds digit string for reset_at; null when the stamp
  // did not report them); sync_ts is the snapshot's sync moment,
  // the same on every row. A missing or empty file is not an
  // error: it returns an empty record list and the client shows
  // its no-data state. Rows come back sorted by who.
  readTeamQuotaData: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      records: z.array(
        z.object({
          who: z.string(),
          stamp_ts: z.number().nullable(),
          used_pct: z.string().nullable(),
          quota_rem: z.string().nullable(),
          reset_at: z.string().nullable(),
          sync_ts: z.number(),
        }),
      ),
    }),
  },
  // Reads and parses the member usage history: team-usage-history
  // .jsonl (real history, one record per line: {who, ts, pct,
  // reset}) and team-usage-history-seed.jsonl (seed history, same
  // shape plus a "seed": true marker), merged into one array. Real
  // rows carry no seed field and return with seed=false; seed rows
  // return with seed=true. The seed file does not exist yet — a
  // missing file simply contributes no records. Rows come back
  // sorted by who, then ts.
  readUsageHistory: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      records: z.array(
        z.object({
          who: z.string(),
          ts: z.number(),
          pct: z.number(),
          reset: z.number(),
          seed: z.boolean(),
        }),
      ),
    }),
  },
  // Reads and parses intervention-series.json:
  // {"generated_at": epoch seconds, "bucket_seconds": 3600,
  // "buckets": [{"start": epoch seconds, "bai0_named": int,
  // "stale_pool": int | null}, ...48 ascending, hour-aligned...],
  // "totals": {"bai0_named": int, "stale_pool": int | null}}.
  // stale_pool is a stock measure (open issues stale > 2h at that
  // hour point): pre-launch hour points are null and stay null all
  // the way to the client (the chart breaks the line there — null
  // is never coerced to 0); totals.stale_pool is the latest sample
  // value, null while no sample exists yet.
  // `found` is false while the file is missing or unparseable — a
  // normal state, not an error; the tab then shows its waiting
  // state. Malformed buckets are skipped; a missing bai0_named
  // total falls back to the sum of the parsed buckets, and a
  // missing stale_pool total to the latest non-null bucket value,
  // so the tab's totals always agree with the curves it draws.
  readInterventionSeries: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      found: z.boolean(),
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
  },
});

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : null;
}

function strOrNull(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function numOrZero(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function numOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function finiteNum(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function parseCountRecord(value: unknown): Record<string, number> {
  const row = asRecord(value);
  if (!row) return {};
  const out: Record<string, number> = {};
  for (const [key, v] of Object.entries(row)) {
    if (typeof v === "number" && Number.isFinite(v)) out[key] = v;
  }
  return out;
}

/**
 * One window's published segments, verbatim: an array of runs,
 * each run an array of [epoch seconds, cumulative used] points.
 * Points that are not a pair of finite numbers are dropped (they
 * cannot be plotted honestly); runs and points are otherwise
 * carried across untouched — no stitching, no smoothing.
 */
function parseSegments(value: unknown): Array<Array<[number, number]>> {
  if (!Array.isArray(value)) return [];
  const out: Array<Array<[number, number]>> = [];
  for (const rawRun of value) {
    if (!Array.isArray(rawRun)) continue;
    const run: Array<[number, number]> = [];
    for (const rawPoint of rawRun) {
      if (!Array.isArray(rawPoint)) continue;
      const t = finiteNum(rawPoint[0]);
      const used = finiteNum(rawPoint[1]);
      if (t == null || used == null) continue;
      run.push([t, used]);
    }
    out.push(run);
  }
  return out;
}

interface MonitorWindow {
  resetAt: number;
  start: number;
  total: number;
  unattributed: number;
  byActor: Record<string, number>;
  segments: Array<Array<[number, number]>>;
  counter: "a" | "b" | null;
}

interface MonitorPool {
  lastReadingAt: number | null;
  windows: MonitorWindow[];
}

function parseMonitorPool(value: unknown): MonitorPool | null {
  const row = asRecord(value);
  if (!row) return null;
  const windows: MonitorWindow[] = [];
  for (const raw of Array.isArray(row.windows) ? row.windows : []) {
    const w = asRecord(raw);
    if (!w) continue;
    const resetAt = finiteNum(w.reset_at);
    const start = finiteNum(w.start);
    const total = finiteNum(w.total);
    const unattributed = finiteNum(w.unattributed);
    if (resetAt == null || start == null || total == null || unattributed == null) continue;
    windows.push({
      resetAt,
      start,
      total,
      unattributed,
      byActor: parseCountRecord(w.by_actor),
      segments: parseSegments(w.segments),
      counter: w.counter === "a" || w.counter === "b" ? w.counter : null,
    });
  }
  return { lastReadingAt: numOrNull(row.last_reading_at), windows };
}

interface SnapshotItem {
  id: string;
  ref: string;
  kind: string;
  repo: string;
  repoShort: string;
  number: number | null;
  title: string;
  state: string;
  owner: string | null;
  createdAt: number | null;
  updatedAt: number;
  url: string;
  blockedBy: string[];
  blocked: boolean;
  stale: boolean;
  mentionsBai0: boolean;
  workStatus: string;
  workOwners: string[];
}

interface SnapshotCounts {
  openIssues: number;
  openPulls: number;
  boardRows: number;
  blocked: number;
  staleIssues: number;
  bai0Mentions: number;
}

interface MonitorSnapshot {
  generatedAt: number | null;
  staleSeconds: number | null;
  items: SnapshotItem[];
  counts: SnapshotCounts;
  countsByRepo: Record<string, { openIssues: number; openPulls: number; repoShort: string }>;
}

function parseSnapshotCounts(value: unknown): SnapshotCounts {
  const row = asRecord(value);
  return {
    openIssues: numOrZero(row?.open_issues),
    openPulls: numOrZero(row?.open_pulls),
    boardRows: numOrZero(row?.board_rows),
    blocked: numOrZero(row?.blocked),
    staleIssues: numOrZero(row?.stale_issues),
    bai0Mentions: numOrZero(row?.bai0_mentions),
  };
}

function parseMonitorSnapshot(value: unknown): MonitorSnapshot | null {
  const row = asRecord(value);
  if (!row) return null;
  const items: SnapshotItem[] = [];
  for (const raw of Array.isArray(row.items) ? row.items : []) {
    const item = asRecord(raw);
    if (!item) continue;
    const id = strOrNull(item.id);
    const kind = strOrNull(item.kind) ?? "issue";
    const number = finiteNum(item.number);
    if (id == null || typeof item.title !== "string") continue;
    // 板行条目是阻塞图的节点（单子的阻塞深度与阻塞子卡片都经
    // 它们推导），没有编号也必须留下；单子/PR 没有编号则无法
    // 成行，跳过。
    if (kind !== "board" && number == null) continue;
    items.push({
      id,
      ref: strOrNull(item.ref) ?? id,
      kind,
      repo: strOrNull(item.repo) ?? "",
      repoShort: strOrNull(item.repo_short) ?? "",
      number,
      title: item.title,
      state: strOrNull(item.state) ?? "open",
      owner: strOrNull(item.owner),
      // 创建时刻是 payload 自带的真值（每条都有）；个别条目缺失时
      // 保持 null、页面只显示更新时间，不拿更新时间冒充创建时间。
      createdAt: numOrNull(item.created_at),
      updatedAt: numOrZero(item.updated_at),
      url: strOrNull(item.url) ?? "",
      blockedBy: Array.isArray(item.blocked_by)
        ? item.blocked_by.filter((b): b is string => typeof b === "string")
        : [],
      blocked: item.blocked === true,
      stale: item.stale === true,
      mentionsBai0: item.mentions_bai0 === true,
      workStatus: strOrNull(item.work_status) ?? "",
      workOwners: Array.isArray(item.work_owners)
        ? item.work_owners.filter((o): o is string => typeof o === "string")
        : [],
    });
  }
  const countsByRepo: MonitorSnapshot["countsByRepo"] = {};
  const byRepo = asRecord(row.counts_by_repo);
  if (byRepo) {
    for (const [repo, raw] of Object.entries(byRepo)) {
      const entry = asRecord(raw);
      if (!entry) continue;
      countsByRepo[repo] = {
        openIssues: numOrZero(entry.open_issues),
        openPulls: numOrZero(entry.open_pulls),
        repoShort: strOrNull(entry.repo_short) ?? "",
      };
    }
  }
  return {
    generatedAt: numOrNull(row.generated_at),
    staleSeconds: numOrNull(row.stale_seconds),
    items,
    counts: parseSnapshotCounts(row.counts),
    countsByRepo,
  };
}

interface MonitorPayload {
  generatedAt: number | null;
  pools: {
    account: MonitorPool | null;
    members: MonitorPool | null;
    clerk: MonitorPool | null;
  };
  snapshot: MonitorSnapshot | null;
}

/**
 * Parses payload.json. Returns null when the text is missing or
 * does not parse as a JSON object — the handler then reports
 * found=false. Everything else is a faithful pass-through with
 * camelCase field names (see the contract comment).
 */
function parseMonitorPayload(text: string | null): MonitorPayload | null {
  if (text == null || text.trim() === "") return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return null;
  }
  const root = asRecord(parsed);
  if (!root) return null;
  const pools = asRecord(root.pools);
  return {
    generatedAt: numOrNull(root.generated_at),
    pools: {
      account: pools ? parseMonitorPool(pools.account) : null,
      members: pools ? parseMonitorPool(pools.members) : null,
      clerk: pools ? parseMonitorPool(pools.clerk) : null,
    },
    snapshot: parseMonitorSnapshot(root.snapshot),
  };
}

interface InterventionBucket {
  start: number;
  bai0Named: number;
  stalePool: number | null;
}

function parseInterventionSeries(text: string | null): {
  generatedAt: number | null;
  bucketSeconds: number | null;
  buckets: InterventionBucket[];
  totals: { bai0Named: number; stalePool: number | null };
} {
  const empty = {
    generatedAt: null,
    bucketSeconds: null,
    buckets: [] as InterventionBucket[],
    totals: { bai0Named: 0, stalePool: null },
  };
  if (text == null || text.trim() === "") return empty;
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return empty;
  }
  const root = asRecord(parsed);
  if (!root) return empty;
  const buckets: InterventionBucket[] = [];
  for (const raw of Array.isArray(root.buckets) ? root.buckets : []) {
    const row = asRecord(raw);
    if (!row || typeof row.start !== "number" || !Number.isFinite(row.start)) continue;
    buckets.push({
      start: row.start,
      bai0Named: numOrZero(row.bai0_named),
      // Stock measure: null means "no sample at this hour point"
      // and must survive as null — never coerce to 0.
      stalePool: numOrNull(row.stale_pool),
    });
  }
  buckets.sort((a, b) => a.start - b.start);
  const totalsRow = asRecord(root.totals);
  const totals = {
    bai0Named:
      totalsRow && typeof totalsRow.bai0_named === "number" && Number.isFinite(totalsRow.bai0_named)
        ? totalsRow.bai0_named
        : buckets.reduce((sum, b) => sum + b.bai0Named, 0),
    // Latest sample value (current count), not a sum; the fallback
    // is the newest non-null bucket, null when there is none.
    stalePool:
      totalsRow && typeof totalsRow.stale_pool === "number" && Number.isFinite(totalsRow.stale_pool)
        ? totalsRow.stale_pool
        : ([...buckets].reverse().find((b) => b.stalePool != null)?.stalePool ?? null),
  };
  return {
    generatedAt: numOrNull(root.generated_at),
    bucketSeconds: numOrNull(root.bucket_seconds),
    buckets,
    totals,
  };
}

interface TeamQuotaRecord {
  who: string;
  stamp_ts: number | null;
  used_pct: string | null;
  quota_rem: string | null;
  reset_at: string | null;
  sync_ts: number;
}

function parseTeamQuotaData(text: string | null): TeamQuotaRecord[] {
  if (text == null || text.trim() === "") {
    return [];
  }
  const records: TeamQuotaRecord[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const parsed: unknown = JSON.parse(trimmed);
      if (typeof parsed !== "object" || parsed === null) continue;
      const row = parsed as {
        who?: unknown;
        stamp_ts?: unknown;
        used_pct?: unknown;
        quota_rem?: unknown;
        reset_at?: unknown;
        sync_ts?: unknown;
      };
      if (
        typeof row.who === "string" &&
        (typeof row.stamp_ts === "number" || row.stamp_ts === null) &&
        (typeof row.used_pct === "string" || row.used_pct === null) &&
        (typeof row.quota_rem === "string" || row.quota_rem === null) &&
        (typeof row.reset_at === "string" || row.reset_at === null || row.reset_at === undefined) &&
        typeof row.sync_ts === "number"
      ) {
        records.push({
          who: row.who,
          stamp_ts: row.stamp_ts as number | null,
          used_pct: row.used_pct as string | null,
          quota_rem: row.quota_rem as string | null,
          // Rows written before the reset_at field existed carry no
          // key at all; pass them through as null (unknown).
          reset_at: typeof row.reset_at === "string" ? row.reset_at : null,
          sync_ts: row.sync_ts,
        });
      }
    } catch {
      // Skip a malformed line; the rest of the file stays readable.
    }
  }
  // The member set is whatever the file carries; order the rows by
  // who so the client gets a stable order (it re-sorts into its own
  // natural codename order for display).
  records.sort((a, b) => (a.who < b.who ? -1 : a.who > b.who ? 1 : 0));
  return records;
}

interface UsageHistoryRecord {
  who: string;
  ts: number;
  pct: number;
  reset: number;
  seed: boolean;
}

function parseUsageHistory(text: string | null, seed: boolean): UsageHistoryRecord[] {
  if (text == null || text.trim() === "") {
    return [];
  }
  const records: UsageHistoryRecord[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const parsed: unknown = JSON.parse(trimmed);
      if (typeof parsed !== "object" || parsed === null) continue;
      const row = parsed as { who?: unknown; ts?: unknown; pct?: unknown; reset?: unknown };
      if (
        typeof row.who === "string" &&
        typeof row.ts === "number" &&
        typeof row.pct === "number" &&
        typeof row.reset === "number"
      ) {
        records.push({ who: row.who, ts: row.ts, pct: row.pct, reset: row.reset, seed });
      }
    } catch {
      // Skip a malformed line; the rest of the file stays readable.
    }
  }
  return records;
}

function usageFileCandidates(dir: string, filename: string): string[] {
  const here = dirname(fileURLToPath(import.meta.url));
  return [
    join(dir, filename),
    join(process.cwd(), filename),
    // server/src (dev) or server/dist (built): two levels up is the
    // artifact root, where the collector's mirrors land.
    join(here, "..", "..", filename),
    join(panelRoot(), filename),
  ];
}

async function readFirstExisting(candidates: string[]): Promise<string | null> {
  for (const path of candidates) {
    try {
      const text = await readFile(path, "utf8");
      // 空文件视同未命中：镜像写入可能先截断再写、或某轮写出
      // 空文件，空内容不能盖住后面候选里有数据的副本——继续
      // 落到下一个候选，全都为空/缺失时才按无数据返回 null。
      if (text.trim() === "") continue;
      return text;
    } catch {
      // Try the next candidate.
    }
  }
  return null;
}

function panelRoot(): string {
  return join(homedir(), "workspace", "ts-spaces", "yong-liang-mian-ban");
}

export const QuotaHandlers = definePrivilegedHandlers(QuotaContracts, {
  readMonitorPayload: async (args) => {
    // Candidate order: the gitmonitor host's data directory (the
    // publisher's canonical copy), then this space's root, then
    // the working directory.
    const candidates = [
      join(homedir(), "workspace", "gitmonitor-host", "data", "payload.json"),
      join(args.dir, "payload.json"),
      join(process.cwd(), "payload.json"),
    ];
    const text = await readFirstExisting(candidates);
    const parsed = parseMonitorPayload(text);
    if (!parsed) {
      return {
        found: false,
        generatedAt: null,
        pools: { account: null, members: null, clerk: null },
        snapshot: null,
      };
    }
    return { found: true, ...parsed };
  },
  readInterventionSeries: async (args) => {
    // The contract puts the series file in this space's data
    // directory; that is the only place it is looked for.
    const candidates = [
      join(args.dir, "intervention-series.json"),
      join(process.cwd(), "intervention-series.json"),
    ];
    const text = await readFirstExisting(candidates);
    const { generatedAt, bucketSeconds, buckets, totals } = parseInterventionSeries(text);
    return { found: text != null && buckets.length > 0, generatedAt, bucketSeconds, buckets, totals };
  },
  readTeamQuotaData: async (args) => {
    const text = await readFirstExisting(usageFileCandidates(args.dir, "team-quota-data.jsonl"));
    return { records: parseTeamQuotaData(text) };
  },
  readUsageHistory: async (args) => {
    const realText = await readFirstExisting(
      usageFileCandidates(args.dir, "team-usage-history.jsonl"),
    );
    const seedText = await readFirstExisting(
      usageFileCandidates(args.dir, "team-usage-history-seed.jsonl"),
    );
    const records = [
      ...parseUsageHistory(realText, false),
      ...parseUsageHistory(seedText, true),
    ];
    records.sort((a, b) => (a.who < b.who ? -1 : a.who > b.who ? 1 : a.ts - b.ts));
    return { records };
  },
});
