#!/usr/bin/env python3
"""rules.reviewhold — 同头挂起续审信号判据单点（板行 4767）。

纯判读层：输入 PR 事实面（suspended_reviews 由 gh.sync/gh.entity
同批评论补取，帖式解析单点 schema.parse_suspended_review），
输出信号 entry 或 None；derive 呈现与 claim 现查共用，不产
动作。独立小模块承接判据，derive 灰名单体量只许缩（同
boardactivity 先例）。
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from schema import parse_time  # noqa: E402


def suspended_review_signal(pr):
    """同头挂起续审信号：审查者已审毕当前头并留挂起续审帖
    （非 verdict，等作者推新头续审）时评审派生去重，不再
    重复落审查行（实证 by940528-sudo/muse-pings#267 同头
    九度派生、结论一致挂起）。成立返回最新一条合格 entry，
    否则 None 照常派生：帖绑旧头（新头未审）、署名身份未知、
    作者/推头者自挂、事实未取到（None/缺键）一律不成立；
    mergeable 已知可合（clean/blocked/unstable，冲突已消解、
    结论变化）不成立、恢复派生；挂起后作者留返工完成回执
    （正文类返工、头未变）不成立、恢复 re-review 派生。
    mergeable unknown（GitHub 异步未算完）仍成立：同头已
    审毕挂起，重复派生正是本判据要消的形态；冲突义务面
    另行呈现给作者、不受本信号影响。信号只抑制 review/
    re-review 派生与 claim，不产生 verdict/approve，放行
    仍须新头 /verdict 绑头。"""
    pr = pr or {}
    head = pr.get("head_sha") or ""
    if not head:
        return None
    state = str(pr.get("mergeable_state") or "").lower()
    mergeable = pr.get("mergeable")
    if state in ("clean", "blocked", "unstable") \
            or mergeable is True or str(mergeable or "").lower() \
            in ("clean", "blocked", "unstable"):
        return None
    author = pr.get("author") or ""
    pusher = pr.get("head_pusher") or ""
    best = None
    for e in pr.get("suspended_reviews") or []:
        by = e.get("by") or ""
        sha = e.get("head_sha") or ""
        if not by or by in (author, pusher) or not sha \
                or not (head.startswith(sha)
                        or sha.startswith(head)):
            continue
        if best is None or (parse_time(e.get("at")) or 0) >= \
                (parse_time(best.get("at")) or 0):
            best = e
    if best is None:
        return None
    suspended_at = parse_time(best.get("at"))
    if suspended_at is not None and author:
        for e in pr.get("rework_done") or []:
            at = parse_time(e.get("at"))
            if e.get("by") == author and at is not None \
                    and at > suspended_at:
                return None
    return best
