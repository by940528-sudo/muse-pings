"""回收动作测试适配（ops#655）：原 team.reap 就地改行语义的
夹具面——规划走 reconciler.hygiene.reconcile_reap 唯一动作，
再把 update 动作就地落到行 dict（updated/keep_updated 同
reconciler.apply 口径），返回 (变更说明, 被改行 id 集)。
生产代码无此适配层，成员机无回收入口。"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)

from reconciler.hygiene import reconcile_reap  # noqa: E402


def reap(rows, stamps, t, branch_fact=None, contract_deciders=None,
         contract_error_repos=(), archived_ids=()):
    branch_pushed = {}
    if branch_fact is not None:
        for r in rows:
            branch = r.get("branch") or ""
            if branch:
                pushed, known = branch_fact(r)
                if known:
                    branch_pushed[branch] = pushed
    actions = reconcile_reap(
        rows, t, stamps=stamps, branch_pushed=branch_pushed,
        archived_ids=archived_ids,
        contract_deciders=({} if contract_deciders is None
                            else contract_deciders),
        contract_error_repos=contract_error_repos)
    by_id = {r["id"]: r for r in rows}
    changes, changed = [], set()
    for a in actions:
        changes.append(a["text"])
        upd = a.get("update")
        if not upd:
            continue
        r = by_id[upd["id"]]
        r.update(upd["set"])
        if not upd.get("keep_updated"):
            r["updated"] = t
        changed.add(r["id"])
    return changes, changed
