"""自动收口执行步：单据关闭 → 对应板行自动 done 的唯一执行者。

背景：旧 reconcile 有一条腿——单据关闭时把该单全部板行办结。v2 的
derive 按定版口径只产 issue_closed_row_open finding、不落行、不执行，
这条腿一度没有执行者（接缝对差明列的功能缺口）。本模块补上执行者，
归口在调度侧：由 sched 作业周期调用，derive 的口径一字不动。

事实来源（全队单点）：publish 每轮采集产出的 facts.json（与
world.json 同轮同 generated_at，落在发布快照目录——cli.snapshot_dir
解析，与 cli next 同一处）。本模块只读消费这份快照，自己永不
采集：快照缺失/坏形状/超新鲜线（cli.SNAPSHOT_MAX_AGE_SEC，与
cli next 同线）→ 本轮跳过、状态写进同目录 autoclose-status.json，
退出码 0（跳过是设计行为；发布链自身的故障由 publish 的状态面
出声）。快照里 state="missing" 的 ref 读时剔除——缺席即无事实，
判定层按 fact_missing skip，与 publish「closed/missing 分开记」
的口径对应。

判定（证据完整才动，执行时对现行板面与快照事实逐行复核，不盲信
finding 本身）——目标行须同时满足：
  1. 行 ref 的事实 kind=issue 且 state=closed；
  2. 行无未解 blocked_by（口径与 ledger.unresolved_blockers 同：
     指向不存在／已 done 的不算未解）；
  3. 无在租租约（lease_until 为空或已到期）。
任一不过 → skip 并记原因，行原样留给人（finding 仍在，下轮再判）。

链式解开：同轮内不动点迭代——收口一行可能解开另一行的阻塞，按
行号升序反复扫描直到无新收口，顺序确定、结果与单行逐个判一致。

落账：ledger.Board.autoclose（唯一写出口 _commit），收口依据写进
行 next，机读一行：
  autoclose: ref=<ref> issue_state=closed fact=github \
finding=issue_closed_row_open blockers=none lease=none

幂等：已 done 的行在计划阶段即 skip（already_done），重复跑无写。
失败语义：单行一笔提交（tmp+replace 原子写），单行失败记 failed 并
继续其余行，板面不留半截行；有任一 failed 退出码 1，sched 账本
如实记 rc。行与行之间无跨行事务（与 cli 逐操作提交的既有语义同）。

用法：autoclose.py run [--board DIR] [--dry-run] [--now EPOCH]
  --board 给定：对该目录跑（Board 无 push，快照/离线用）；
  未给：cli._default_board()（PINGS2_BOARD_DIR／PINGS2_BOARD_PUSH=api）。
  --dry-run：只出计划清单（would-close/skip），不写任何行，且强制
  无 push 构建板面。dry-run 同样只读消费快照，不另采集。
"""

import json
import os
import sys
import time

import cli
import derive
import ledger
import publish

EXPECTATION = "issue_closed_row_open"
FACTS_NAME = "facts.json"
STATUS_NAME = "autoclose-status.json"


# ---------------------------------------------------------------- 判定

def _unresolved(row, by_id):
    """未解阻塞者（与 ledger.Board.unresolved_blockers 同口径）。"""
    out = []
    for bid in row.get("blocked_by") or []:
        target = by_id.get(bid)
        if target is not None and target.get("state") != "done":
            out.append(bid)
    return out


def _judge(row, by_id, facts, now):
    """单行判定 -> (可收口?, 原因, 细节)。row 为 None 表示行不存在。"""
    if row is None:
        return False, "row_missing", ""
    if row.get("state") == "done":
        return False, "already_done", ""
    ref = row.get("ref") or ""
    fact = facts.get(ref) if ref else None
    if fact is None:
        return False, "fact_missing", f"ref={ref!r}"
    if fact.get("kind") != "issue":
        return False, "ref_not_issue", f"ref={ref} kind={fact.get('kind')}"
    if fact.get("state") != "closed":
        return False, "issue_not_closed", \
            f"ref={ref} state={fact.get('state')}"
    un = _unresolved(row, by_id)
    if un:
        return False, "blocked", f"unresolved={un}"
    lease = row.get("lease_until")
    if lease is not None and lease > now:
        return False, "lease_live", f"lease_until={lease}"
    return True, "ok", ""


def evidence_next(ref):
    """收口依据（机读一行，写进行 next）。"""
    return (f"autoclose: ref={ref} issue_state=closed fact=github "
            f"finding={EXPECTATION} blockers=none lease=none")


def plan_closes(rows, findings, facts, now):
    """计划阶段（纯函数，不写板）：-> (closes, skips)。

    closes: [{row, ref, evidence_next}]，按执行顺序；
    skips:  [{row, reason, detail}]，按行号升序。
    在 rows 的副本上模拟收口做不动点迭代，入参不被改动。
    """
    work = {r["id"]: dict(r) for r in rows}
    targets = sorted({
        (f.get("target") or {}).get("id")
        for f in findings
        if f.get("expectation") == EXPECTATION
        and (f.get("target") or {}).get("type") == "row"
    } - {None})
    closes = []
    remaining = list(targets)
    progressed = True
    while progressed:
        progressed = False
        still = []
        for rid in remaining:
            row = work.get(rid)
            ok, _reason, _detail = _judge(row, work, facts, now)
            if ok:
                row["state"] = "done"
                closes.append({
                    "row": rid, "ref": row.get("ref") or "",
                    "evidence_next": evidence_next(row.get("ref") or ""),
                })
                progressed = True
            else:
                still.append(rid)
        remaining = still
    skips = []
    for rid in remaining:
        _ok, reason, detail = _judge(work.get(rid), work, facts, now)
        skips.append({"row": rid, "reason": reason, "detail": detail})
    return closes, skips


# ---------------------------------------------------------------- 执行

def run(board, facts, now, dry_run=False):
    """一轮收口：derive -> 计划 -> （非 dry-run 才）落账。

    facts 是已载入的快照事实（load_facts 的产出）。返回
    {closes, skips, applied, failed}；dry_run 时 applied/failed
    恒空、板面零写。
    """
    rows = list(board.rows.values())
    out = derive.derive(rows, facts, {}, now)
    closes, skips = plan_closes(rows, out["findings"], facts, now)
    applied, failed = [], []
    if not dry_run:
        for c in closes:
            try:
                board.autoclose(c["row"], c["evidence_next"], now=now)
                applied.append(c["row"])
            except (ledger.LedgerError, cli.CliError) as e:
                # 账本护栏与推送通道失败都是这一行的提交失败：
                # 记 failed 继续其余行（推送失败的行本地已写、
                # 分支未落，下一轮同步后按现行板面重判重试）。
                failed.append({"row": c["row"], "error": str(e)})
    return {"closes": closes, "skips": skips,
            "applied": applied, "failed": failed}


# ---------------------------------------------------------------- 快照

class SnapshotSkip(Exception):
    """事实快照不可用：本轮跳过（设计行为，不是失败）。"""

    def __init__(self, reason, detail=""):
        super().__init__(f"{reason} {detail}".strip())
        self.reason = reason
        self.detail = detail


def load_facts(board, now):
    """读 publish 的 facts.json -> (facts, generated_at)。

    facts 已剔除 state="missing" 的条目：缺席即无事实，判定层
    按 fact_missing 处理。缺失/坏形状/过期/未来时刻一律
    SnapshotSkip——不许拿陈旧或半份快照当证据收口。新鲜线与
    cli next 同一条（cli.SNAPSHOT_MAX_AGE_SEC）。
    """
    path = os.path.join(cli.snapshot_dir(board), FACTS_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError:
        raise SnapshotSkip("facts_missing", path)
    except ValueError as e:
        raise SnapshotSkip("facts_bad", str(e))
    gen = doc.get("generated_at") if isinstance(doc, dict) else None
    raw = doc.get("facts") if isinstance(doc, dict) else None
    if not isinstance(gen, int) or not isinstance(raw, dict):
        raise SnapshotSkip("facts_bad", "generated_at/facts 形状不对")
    age = now - gen
    if age < 0 or age > cli.SNAPSHOT_MAX_AGE_SEC:
        raise SnapshotSkip("facts_stale", f"age={age}s")
    facts = {}
    for ref, entry in raw.items():
        if not isinstance(entry, dict) \
                or entry.get("state") not in ("open", "closed",
                                              "missing"):
            raise SnapshotSkip("facts_bad", f"{ref} 条目形状不对")
        if entry.get("state") == "missing":
            continue
        facts[ref] = {"kind": entry.get("kind"),
                      "state": entry.get("state")}
    return facts, gen


def _write_status(board, doc):
    """本轮状态写进快照目录的 autoclose-status.json（原子写走
    publish.write_json 单点实现）。写不进只在 stderr 出声——
    状态面缺失不许反过来把已完成的收口轮说成失败。"""
    path = os.path.join(cli.snapshot_dir(board), STATUS_NAME)
    try:
        publish.write_json(path, doc)
    except OSError as e:
        print(f"autoclose: 状态写不进 {path}: {e}", file=sys.stderr)


# ---------------------------------------------------------------- 入口

def _board_for(opts, dry_run):
    if opts.get("board"):
        return ledger.Board(opts["board"])
    if dry_run:
        board_dir = os.environ.get(
            "PINGS2_BOARD_DIR",
            os.path.expanduser("~/workspace/pings2/board"))
        return ledger.Board(board_dir)
    return cli._default_board()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "run":
        print("用法：autoclose.py run [--board DIR] [--dry-run] "
              "[--now EPOCH]", file=sys.stderr)
        return 2
    dry_run = "--dry-run" in argv
    opts = {}
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--dry-run":
            i += 1
        elif a.startswith("--") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        else:
            print(f"参数无法解析: {a}", file=sys.stderr)
            return 2
    now = int(opts["now"]) if opts.get("now") else int(time.time())
    try:
        board = _board_for(opts, dry_run)
        facts, facts_gen = load_facts(board, now)
    except SnapshotSkip as s:
        print(f"autoclose: skipped reason={s.reason}"
              + (f" {s.detail}" if s.detail else ""))
        _write_status(board, {"generated_at": now, "ok": False,
                              "skipped": s.reason,
                              "detail": s.detail})
        return 0
    except (ledger.LedgerError, cli.CliError) as e:
        print(f"自动收口失败：{e}", file=sys.stderr)
        return 1
    try:
        result = run(board, facts, now, dry_run=dry_run)
    except ledger.LedgerError as e:
        print(f"自动收口失败：{e}", file=sys.stderr)
        return 1
    for c in result["closes"]:
        verb = "would-close" if dry_run else "closed"
        print(f"{verb} #{c['row']} ref={c['ref']}")
    for s in result["skips"]:
        detail = f" {s['detail']}" if s["detail"] else ""
        print(f"skip #{s['row']} reason={s['reason']}{detail}")
    for f in result["failed"]:
        print(f"failed #{f['row']}: {f['error']}")
    print(f"autoclose: {len(result['closes'])} planned, "
          f"{len(result['applied'])} applied, "
          f"{len(result['skips'])} skipped, "
          f"{len(result['failed'])} failed"
          + (" (dry-run)" if dry_run else ""))
    _write_status(board, {
        "generated_at": now, "ok": not result["failed"],
        "facts_generated_at": facts_gen,
        "planned": [c["row"] for c in result["closes"]],
        "applied": result["applied"],
        "skipped": len(result["skips"]),
        "failed": result["failed"],
        "dry_run": dry_run})
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
