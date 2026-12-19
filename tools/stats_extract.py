#!/usr/bin/env python3
"""stats_extract — 转移事件导出（查询面第 5 步，统计地基验收件）。

为什么存在：统计（吞吐/等待时长/链长分布）需要板的历史转移序列。
设计稿六节裁定不落快照——pings 仓 git 历史就是时间序列，本脚本
按需从历史现算：全量走一遍 board/ 与 board-archive/ 的提交，逐个
文件变更产出一条 JSONL 事件，谁消费谁跑。

事件字段：row_id、epoch、from/to（{state, owner, gen}，首现 from
为 null、删除 to 为 null）、category。类别判据（按序，先中先赢）：
  archived   行进入 board-archive（或活板文件删除且归档副本出现）
  created    行首现
  dispatched meta 的 dispatched 标记新置位
  done       state 变为 done
  claimed    state ready->doing（认领）
  reaped     state doing->ready 且 gen 递增（租约回收/回收回 ready）
  reassigned owner 变化（改派，含回收改派——与 reaped 的区别在
             state 是否 doing->ready，数据层只给到这一步）
  updated    其余字段变化（门控/租约/meta 等）
时刻精度：同一提交内多次变更不可分，epoch 为提交时刻（秒级近似，
设计稿未决点 5 已裁接受）。

用法：python3 tools/stats_extract.py [--clone <仓路径>] [--since <epoch>]
     [--out <文件>]（缺省输出到 stdout）
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))  # 仓根模块（flags/boardhist/teamlib）
import flags  # noqa: E402 开关统一登记入口（ops#645）
import boardhist  # noqa: E402
import teamlib  # noqa: E402


def _slim(row):
    if row is None:
        return None
    return {"state": row.get("state"), "owner": row.get("owner"),
            "gen": row.get("gen")}


def _has_dispatch(row):
    return bool(teamlib.parse_meta((row or {}).get("meta") or "")
                .get("dispatched"))


def classify(before, after, after_path):
    """(前态行, 后态行, 后态路径) -> 类别。"""
    if after is not None and after_path.startswith("board-archive/"):
        return "archived"
    if before is None:
        return "created"
    if after is None:
        return "archived"  # 活板删除且无归档副本可读：按离板计
    if _has_dispatch(after) and not _has_dispatch(before):
        return "dispatched"
    if after.get("state") == "done" and before.get("state") != "done":
        return "done"
    if before.get("state") == "ready" and after.get("state") == "doing":
        return "claimed"
    if before.get("state") == "doing" and after.get("state") == "ready" \
            and (after.get("gen") or 0) > (before.get("gen") or 0):
        return "reaped"
    if after.get("owner") != before.get("owner"):
        return "reassigned"
    return "updated"


def extract(clone, since=0):
    """生成事件 dict 序列（时刻升序）。内存里跟踪每行当前态作
    前态，每变更只读一次后态文件。"""
    state = {}  # id -> (row, path)
    for epoch, sha, changes in boardhist.board_commits(clone):
        # 同提交归档副本出现＋活板删除只计一次 archived：
        # 预扫本提交有归档后态的行，活板删除变更跳过。
        arch_rids = set()
        for _st, _p in changes:
            _stem = _p.rsplit("/", 1)[-1][:-len(".tsv")]
            if _stem.isdigit() and _p.startswith("board-archive/") \
                    and boardhist.file_row_at(clone, sha, _p):
                arch_rids.add(int(_stem))
        for _status, path in changes:
            stem = path.rsplit("/", 1)[-1][:-len(".tsv")]
            if not stem.isdigit():
                continue
            rid = int(stem)
            after = boardhist.file_row_at(clone, sha, path)
            before, before_path = state.get(rid, (None, None))
            if after is None and before is None:
                continue
            if after is None and path.startswith("board/") \
                    and rid in arch_rids:
                continue
            # 归档迁移双计防线（by940528-sudo/muse-ops#658）：
            # archive 分支迁移/同步提交重现同内容归档行、main
            # 删除归档副本，都不是行转移，不产事件、保留前态。
            if before_path and before_path.startswith("board-archive/"):
                if after is None and path.startswith("board-archive/"):
                    continue
                if after == before and path.startswith("board-archive/"):
                    continue
            ev = {"row_id": rid, "epoch": epoch,
                  "from": _slim(before), "to": _slim(after),
                  "category": classify(before, after, path)}
            if epoch >= since:
                yield ev
            if after is None:
                state.pop(rid, None)
            else:
                state[rid] = (after, path)


def main():
    ap = argparse.ArgumentParser(description="板转移事件导出（JSONL）")
    ap.add_argument("--clone", default=flags.get("TEAM_CLONE")
                    or os.path.expanduser(
                        "~/workspace/team-pilot/pings-work"))
    ap.add_argument("--since", type=int, default=0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    f = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
    n = 0
    for ev in extract(args.clone, since=args.since):
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        n += 1
    if args.out:
        f.close()
        print(f"stats_extract: {n} events -> {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
