// Host-only readers for this monitor's external data files.
//
// Action code runs in the portable sandbox and may not touch the
// filesystem, so the reads live here as privileged handlers. This space
// never writes any of these files; all are produced by external
// collectors and mirrored into this space's root (args.dir) — that
// directory is the ONLY place looked at; there are no fallback
// candidate paths (a stale copy elsewhere must never mask the
// mirrored one).
//
// 1. payload.json — the gitmonitor pipeline's single published
//    artifact. It is the ONLY data source for the 单子/PR tab, the
//    git 余量 tab and the widget:
//      {"schema": number, "generated_at": epoch seconds,
//       "pools": {"account": {
//         "last_reading_at": epoch seconds,
//         "windows": [{"reset_at", "start", "counter"? ("a"|"b",
//                      absent only on a broken/conflicting window),
//                      "total", "unattributed",
//                      "by_actor": {actor: count},
//                      "segments": [[[epoch seconds, cumulative
//                      used], ...], ...]}]}},
//       "snapshot": {"generated_at": epoch seconds,
//                    "items": [{"id", "ref", "kind", "repo",
//                               "repo_short", "number", "title",
//                               "state", "owner", "created_at",
//                               "updated_at", "url",
//                               "blocked_by": [id, ...], "blocked",
//                               "mentions_bai0", "board_state",
//                               "work_status", "work_owners"}],
//                    "counts": {"open_issues", "open_pulls",
//                               "board_rows", "blocked",
//                               "bai0_mentions"},
//                    "counts_by_repo": {repo: {"open_issues",
//                               "open_pulls", "repo_short"}},
//                    "bai0_mention_ids": [id, ...]},
//       "warnings": [{"code", "detail", "pool", "reset_at",
//                     "severity"}]}
//    The reader passes values through with camelCase field names —
//    never recomputed, stitched or smoothed; derivation lives in
//    the actions. schema and warnings pass through verbatim so a
//    publisher-side problem is visible on the page, not swallowed.
//    Nothing in this space ever calls the GitHub API.
// 2. team-quota-data.jsonl / team-usage-history.jsonl — the usage
//    tab's member-quota snapshot and per-member usage history,
//    mirrored into this space's root. Read live, never written.
// 3. intervention-series.json — the derived hourly series behind
//    the 人工介入 tab: 48 hour-aligned buckets. bai0_named is a
//    per-hour count with a 48-hour total; stale_pool is a stock
//    measure (open issues last updated over 2 hours earlier at
//    each hour point), so its "total" is the latest sample and
//    pre-launch hour points are null, never 0. Read live, never
//    written.
//
// Diagnostics channel: every reader returns `diagnostics`, a list
// of {code, detail, count}. A malformed row/window/bucket is
// isolated (skipped) so one bad record never blanks a tab, but the
// isolation is counted and reported — silent skipping hid real
// publisher bugs. Automatic repairs (e.g. a numeric used_pct
// coerced to its string form) are likewise reported, never silent.

import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { definePrivilegedContracts, definePrivilegedHandlers, z } from "@hatch/space-sdk";

export const QuotaContracts = definePrivilegedContracts({
  // Reads and parses payload.json (see item 1 in the file header).
  // Pass-through with camelCase names; malformed windows/items are
  // isolated and counted in diagnostics. `found` is false while
  // the file is absent/empty or does not parse as a JSON object —
  // the actions then report their empty forms and the page shows
  // its waiting state.
  readMonitorPayload: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      found: z.boolean(),
      schema: z.number().nullable(),
      generatedAt: z.number().nullable(),
      warnings: z.array(z.object({ code: z.string(), detail: z.string(), pool: z.string().nullable(), resetAt: z.number().nullable(), severity: z.string() })),
      diagnostics: z.array(z.object({ code: z.string(), detail: z.string(), count: z.number() })),
      pools: z.object({
        // account 是发布方的账号级合并池，可选＋可空。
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
                // 发布方记录于读数时。无标记窗不猜套（相位聚类
                // 已删）：actions 隔离并报诊断，见 counter.ts。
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
              mentionsBai0: z.boolean(),
              // 发布方按板行派生的工作状态（issue/pull 才有，板行
              // 条目为空串）：doing（有人在干，workOwners 是其代号）
              // ／blocked／ready（待接）／awaiting_close（待关）／
              // no_row（名下无板行）。原样透传。
              workStatus: z.string(),
              workOwners: z.array(z.string()),
            }),
          ),
          counts: z.object({
            openIssues: z.number(),
            openPulls: z.number(),
            boardRows: z.number(),
            blocked: z.number(),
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
  // snapshot mirrored into this space's root (one row per member,
  // rewritten wholesale — a snapshot, not a time series).
  // stamp_ts is the member's last stamp moment (null when they
  // never stamped); used_pct / quota_rem / reset_at are raw
  // strings ("47", "3756", "unknown", or an epoch-seconds digit
  // string for reset_at; null when unreported) — a numeric
  // used_pct is coerced to its string form and reported in
  // diagnostics instead of dropping the member's whole row.
  // sync_ts is the snapshot's sync moment, the same on every row.
  // A missing or empty file returns an empty record list. Rows
  // come back sorted by who; malformed rows are isolated+counted.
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
      diagnostics: z.array(z.object({ code: z.string(), detail: z.string(), count: z.number() })),
    }),
  },
  // Reads and parses team-usage-history.jsonl (one record per
  // line: {who, ts, pct, reset}). Rows come back sorted by who,
  // then ts; malformed rows are isolated+counted.
  readUsageHistory: {
    request: z.object({ dir: z.string() }),
    response: z.object({
      records: z.array(
        z.object({
          who: z.string(),
          ts: z.number(),
          pct: z.number(),
          reset: z.number(),
        }),
      ),
      diagnostics: z.array(z.object({ code: z.string(), detail: z.string(), count: z.number() })),
    }),
  },
  // Reads and parses intervention-series.json:
  // {"generated_at": epoch seconds, "bucket_seconds": 3600,
  // "buckets": [{"start": epoch seconds, "bai0_named": int,
  // "stale_pool": int | null}, ...48 ascending, hour-aligned...],
  // "totals": {"bai0_named": int, "stale_pool": int | null}}.
  // stale_pool null means "no sample at this hour point" and
  // stays null to the client (the chart breaks the line there —
  // never coerced to 0); totals.stale_pool is the latest sample.
  // `found` is false while the file is missing or unparseable.
  // Malformed buckets are isolated+counted; a missing total falls
  // back to the buckets' own aggregate and is reported.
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
      diagnostics: z.array(z.object({ code: z.string(), detail: z.string(), count: z.number() })),
    }),
  },
});

export interface Diagnostic {
  code: string;
  detail: string;
  count: number;
}

/** Counts isolated/repaired records by code for one read. */
class Diagnostics {
  private byCode = new Map<string, Diagnostic>();

  add(code: string, detail: string): void {
    const existing = this.byCode.get(code);
    if (existing) existing.count += 1;
    else this.byCode.set(code, { code, detail, count: 1 });
  }

  list(): Diagnostic[] {
    return [...this.byCode.values()];
  }
}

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

function parseCountRecord(value: unknown, diag: Diagnostics): Record<string, number> {
  const row = asRecord(value);
  if (!row) {
    if (value != null) diag.add("bad_count_record", "计数表不是对象，已按空表隔离");
    return {};
  }
  const out: Record<string, number> = {};
  for (const [key, v] of Object.entries(row)) {
    if (typeof v === "number" && Number.isFinite(v)) out[key] = v;
    else diag.add("bad_count_entries", "计数表里有非数字条目，已隔离该条目");
  }
  return out;
}

/**
 * One window's published segments, verbatim: an array of runs,
 * each run an array of [epoch seconds, cumulative used] points.
 * Points that are not a pair of finite numbers are isolated and
 * counted; runs and points are otherwise carried across
 * untouched — no stitching, no smoothing.
 */
function parseSegments(value: unknown, diag: Diagnostics): Array<Array<[number, number]>> {
  if (!Array.isArray(value)) {
    if (value != null) diag.add("bad_segments", "窗 segments 不是数组，已按无曲线隔离");
    return [];
  }
  const out: Array<Array<[number, number]>> = [];
  for (const rawRun of value) {
    if (!Array.isArray(rawRun)) {
      diag.add("bad_segment_points", "segments 里有坏点/坏段，已隔离");
      continue;
    }
    const run: Array<[number, number]> = [];
    for (const rawPoint of rawRun) {
      if (!Array.isArray(rawPoint)) {
        diag.add("bad_segment_points", "segments 里有坏点/坏段，已隔离");
        continue;
      }
      const t = finiteNum(rawPoint[0]);
      const used = finiteNum(rawPoint[1]);
      if (t == null || used == null) {
        diag.add("bad_segment_points", "segments 里有坏点/坏段，已隔离");
        continue;
      }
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

function parseMonitorPool(value: unknown, diag: Diagnostics): MonitorPool | null {
  const row = asRecord(value);
  if (!row) return null;
  const windows: MonitorWindow[] = [];
  for (const raw of Array.isArray(row.windows) ? row.windows : []) {
    const w = asRecord(raw);
    const resetAt = w ? finiteNum(w.reset_at) : null;
    const start = w ? finiteNum(w.start) : null;
    const total = w ? finiteNum(w.total) : null;
    const unattributed = w ? finiteNum(w.unattributed) : null;
    if (!w || resetAt == null || start == null || total == null || unattributed == null) {
      diag.add("bad_windows", "payload 里有字段不全的窗，已隔离该窗");
      continue;
    }
    windows.push({
      resetAt,
      start,
      total,
      unattributed,
      byActor: parseCountRecord(w.by_actor, diag),
      segments: parseSegments(w.segments, diag),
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
  mentionsBai0: boolean;
  workStatus: string;
  workOwners: string[];
}

interface SnapshotCounts {
  openIssues: number;
  openPulls: number;
  boardRows: number;
  blocked: number;
  bai0Mentions: number;
}

interface MonitorSnapshot {
  generatedAt: number | null;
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
    bai0Mentions: numOrZero(row?.bai0_mentions),
  };
}

function parseMonitorSnapshot(value: unknown, diag: Diagnostics): MonitorSnapshot | null {
  const row = asRecord(value);
  if (!row) return null;
  const items: SnapshotItem[] = [];
  for (const raw of Array.isArray(row.items) ? row.items : []) {
    const item = asRecord(raw);
    const id = item ? strOrNull(item.id) : null;
    const kind = (item ? strOrNull(item.kind) : null) ?? "issue";
    const number = item ? finiteNum(item.number) : null;
    // 板行条目是阻塞图的节点（单子的阻塞深度与阻塞子卡片都经
    // 它们推导），没有编号也必须留下；单子/PR 没有编号则无法
    // 成行，隔离并计数。
    if (!item || id == null || typeof item.title !== "string" ||
        (kind !== "board" && number == null)) {
      diag.add("bad_items", "snapshot 里有字段不全的条目，已隔离该条目");
      continue;
    }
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
      // 创建时刻是 payload 自带的真值；个别条目缺失时保持
      // null、页面只显示更新时间，不拿更新时间冒充创建时间。
      createdAt: numOrNull(item.created_at),
      updatedAt: numOrZero(item.updated_at),
      url: strOrNull(item.url) ?? "",
      blockedBy: Array.isArray(item.blocked_by)
        ? item.blocked_by.filter((b): b is string => typeof b === "string")
        : [],
      blocked: item.blocked === true,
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
      if (!entry) {
        diag.add("bad_counts_by_repo", "counts_by_repo 里有坏条目，已隔离");
        continue;
      }
      countsByRepo[repo] = {
        openIssues: numOrZero(entry.open_issues),
        openPulls: numOrZero(entry.open_pulls),
        repoShort: strOrNull(entry.repo_short) ?? "",
      };
    }
  }
  return {
    generatedAt: numOrNull(row.generated_at),
    items,
    counts: parseSnapshotCounts(row.counts),
    countsByRepo,
  };
}

interface PayloadWarning {
  code: string;
  detail: string;
  pool: string | null;
  resetAt: number | null;
  severity: string;
}

function parseWarnings(value: unknown, diag: Diagnostics): PayloadWarning[] {
  if (value == null) return [];
  if (!Array.isArray(value)) {
    diag.add("bad_warnings", "payload warnings 不是数组，已整体隔离");
    return [];
  }
  const out: PayloadWarning[] = [];
  for (const raw of value) {
    const w = asRecord(raw);
    if (
      !w ||
      typeof w.code !== "string" ||
      typeof w.detail !== "string" ||
      typeof w.severity !== "string" ||
      !(typeof w.pool === "string" || w.pool === null) ||
      !(finiteNum(w.reset_at) != null || w.reset_at === null)
    ) {
      diag.add("bad_warnings", "payload warnings 里有坏行，已隔离该行");
      continue;
    }
    out.push({
      code: w.code,
      detail: w.detail,
      pool: w.pool as string | null,
      resetAt: finiteNum(w.reset_at),
      severity: w.severity,
    });
  }
  return out;
}

interface MonitorPayload {
  schema: number | null;
  generatedAt: number | null;
  warnings: PayloadWarning[];
  diagnostics: Diagnostic[];
  pools: {
    account: MonitorPool | null;
  };
  snapshot: MonitorSnapshot | null;
}

/**
 * Parses payload.json. Returns null when the text is missing or
 * does not parse as a JSON object — the handler then reports
 * found=false. Everything else is a faithful pass-through with
 * camelCase field names (see the contract comment); schema and
 * warnings ride along, isolated records are counted.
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
  const diag = new Diagnostics();
  const schema = finiteNum(root.schema);
  if (schema == null) {
    diag.add("missing_schema", "payload 缺 schema 字段或不是数字，发布方形状存疑");
  }
  const pools = asRecord(root.pools);
  const warnings = parseWarnings(root.warnings, diag);
  const account = pools ? parseMonitorPool(pools.account, diag) : null;
  const snapshot = parseMonitorSnapshot(root.snapshot, diag);
  return {
    schema,
    generatedAt: numOrNull(root.generated_at),
    warnings,
    diagnostics: diag.list(),
    pools: { account },
    snapshot,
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
  diagnostics: Diagnostic[];
} {
  const diag = new Diagnostics();
  const empty = {
    generatedAt: null,
    bucketSeconds: null,
    buckets: [] as InterventionBucket[],
    totals: { bai0Named: 0, stalePool: null },
    diagnostics: [] as Diagnostic[],
  };
  if (text == null || text.trim() === "") return empty;
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    diag.add("unparseable_series", "intervention-series.json 解析失败，已按无数据处理");
    return { ...empty, diagnostics: diag.list() };
  }
  const root = asRecord(parsed);
  if (!root) {
    diag.add("unparseable_series", "intervention-series.json 不是 JSON 对象，已按无数据处理");
    return { ...empty, diagnostics: diag.list() };
  }
  const buckets: InterventionBucket[] = [];
  for (const raw of Array.isArray(root.buckets) ? root.buckets : []) {
    const row = asRecord(raw);
    if (!row || typeof row.start !== "number" || !Number.isFinite(row.start)) {
      diag.add("bad_buckets", "intervention 桶字段不全，已隔离该桶");
      continue;
    }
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
  const bai0Total =
    totalsRow && typeof totalsRow.bai0_named === "number" && Number.isFinite(totalsRow.bai0_named)
      ? totalsRow.bai0_named
      : null;
  const staleTotal =
    totalsRow && typeof totalsRow.stale_pool === "number" && Number.isFinite(totalsRow.stale_pool)
      ? totalsRow.stale_pool
      : null;
  if (bai0Total == null || (staleTotal == null && buckets.some((b) => b.stalePool != null))) {
    diag.add("totals_fallback", "intervention totals 缺失，已按桶数据自动补算");
  }
  const totals = {
    bai0Named: bai0Total ?? buckets.reduce((sum, b) => sum + b.bai0Named, 0),
    // Latest sample value (current count), not a sum; the fallback
    // is the newest non-null bucket, null when there is none.
    stalePool:
      staleTotal ??
      ([...buckets].reverse().find((b) => b.stalePool != null)?.stalePool ?? null),
  };
  return {
    generatedAt: numOrNull(root.generated_at),
    bucketSeconds: numOrNull(root.bucket_seconds),
    buckets,
    totals,
    diagnostics: diag.list(),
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

function parseTeamQuotaData(text: string | null): {
  records: TeamQuotaRecord[];
  diagnostics: Diagnostic[];
} {
  const diag = new Diagnostics();
  if (text == null || text.trim() === "") {
    return { records: [], diagnostics: [] };
  }
  const records: TeamQuotaRecord[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    let row: Record<string, unknown> | null = null;
    try {
      row = asRecord(JSON.parse(trimmed));
    } catch {
      row = null;
    }
    // used_pct 写成数字是已知生产者形状漂移：自动转字符串保住
    // 该成员整行，并报诊断，不整行丢弃、不静默。
    const usedPct =
      row && typeof row.used_pct === "number" && Number.isFinite(row.used_pct)
        ? String(row.used_pct)
        : row?.used_pct;
    if (row && typeof row.used_pct === "number" && Number.isFinite(row.used_pct)) {
      diag.add("used_pct_numeric_coerced", "used_pct 是数字，已自动转字符串");
    }
    if (
      row &&
      typeof row.who === "string" &&
      (typeof row.stamp_ts === "number" || row.stamp_ts === null) &&
      (typeof usedPct === "string" || usedPct === null) &&
      (typeof row.quota_rem === "string" || row.quota_rem === null) &&
      (typeof row.reset_at === "string" || row.reset_at === null) &&
      typeof row.sync_ts === "number"
    ) {
      records.push({
        who: row.who,
        stamp_ts: row.stamp_ts as number | null,
        used_pct: usedPct as string | null,
        quota_rem: row.quota_rem as string | null,
        reset_at: row.reset_at as string | null,
        sync_ts: row.sync_ts,
      });
    } else {
      diag.add("bad_quota_rows", "team-quota-data 里有坏行，已隔离该行");
    }
  }
  // The member set is whatever the file carries; order the rows by
  // who so the client gets a stable order (it re-sorts into its own
  // natural codename order for display).
  records.sort((a, b) => (a.who < b.who ? -1 : a.who > b.who ? 1 : 0));
  return { records, diagnostics: diag.list() };
}

interface UsageHistoryRecord {
  who: string;
  ts: number;
  pct: number;
  reset: number;
}

function parseUsageHistory(text: string | null): {
  records: UsageHistoryRecord[];
  diagnostics: Diagnostic[];
} {
  const diag = new Diagnostics();
  if (text == null || text.trim() === "") {
    return { records: [], diagnostics: [] };
  }
  const records: UsageHistoryRecord[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    let row: Record<string, unknown> | null = null;
    try {
      row = asRecord(JSON.parse(trimmed));
    } catch {
      row = null;
    }
    if (
      row &&
      typeof row.who === "string" &&
      typeof row.ts === "number" &&
      typeof row.pct === "number" &&
      typeof row.reset === "number"
    ) {
      records.push({ who: row.who, ts: row.ts, pct: row.pct, reset: row.reset });
    } else {
      diag.add("bad_history_rows", "team-usage-history 里有坏行，已隔离该行");
    }
  }
  records.sort((a, b) => (a.who < b.who ? -1 : a.who > b.who ? 1 : a.ts - b.ts));
  return { records, diagnostics: diag.list() };
}

/** The one place a data file is read: this space's root. An
 * absent or empty file reads as null (no data), never as a
 * reason to fall back to some other copy. */
async function readSpaceFile(dir: string, filename: string): Promise<string | null> {
  try {
    const text = await readFile(join(dir, filename), "utf8");
    return text.trim() === "" ? null : text;
  } catch {
    return null;
  }
}

export const QuotaHandlers = definePrivilegedHandlers(QuotaContracts, {
  readMonitorPayload: async (args) => {
    const text = await readSpaceFile(args.dir, "payload.json");
    const parsed = parseMonitorPayload(text);
    if (!parsed) {
      return {
        found: false,
        schema: null,
        generatedAt: null,
        warnings: [],
        diagnostics: [
          {
            code: "payload_unreadable",
            detail: "payload.json 缺失、为空或解析失败",
            count: 1,
          },
        ],
        pools: { account: null },
        snapshot: null,
      };
    }
    return { found: true, ...parsed };
  },
  readInterventionSeries: async (args) => {
    const text = await readSpaceFile(args.dir, "intervention-series.json");
    const { generatedAt, bucketSeconds, buckets, totals, diagnostics } =
      parseInterventionSeries(text);
    return {
      found: text != null && buckets.length > 0,
      generatedAt,
      bucketSeconds,
      buckets,
      totals,
      diagnostics,
    };
  },
  readTeamQuotaData: async (args) => {
    const text = await readSpaceFile(args.dir, "team-quota-data.jsonl");
    return parseTeamQuotaData(text);
  },
  readUsageHistory: async (args) => {
    const text = await readSpaceFile(args.dir, "team-usage-history.jsonl");
    return parseUsageHistory(text);
  },
});
