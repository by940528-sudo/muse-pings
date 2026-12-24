#!/usr/bin/env python3
"""rules.checksready — checks 读不到时的就绪判据分部单点。

纯判读层：teamlib.pr_ready_verdict 唯一消费。check-runs 恰
HTTP 403（令牌无 Checks 权限）且事实面带 Actions runs
（head_sha）现读结果时走明示替代核实——按 workflow 最新一跑
分类，红/未完成照拦，最新全过/无运行且 mergeable_state 为
clean/has_hooks 才明示放行（check-runs 本身未核实不掩盖）；
mergeable 非 clean 或替代亦读不到照 unknown。独立小模块承接
判据，teamlib 灰名单体量只许缩（同 reviewhold 先例）。
出处见 rules.registry。
"""


def _actions_diff(runs):
    """Actions runs 按 workflow_id（缺失退 name）取最新一跑
    分类：返回 (红, 未完成, 最新项数)，条目 name=conclusion。"""
    latest = {}
    for r in runs or []:
        if not isinstance(r, dict):
            continue
        name = r.get("name") or "未命名 workflow"
        key = r.get("workflow_id") or name
        rank = (r.get("id") or 0, str(r.get("at") or ""))
        if key not in latest or rank >= latest[key][0]:
            latest[key] = (rank, name, r)
    red, pending = [], []
    for _rank, name, r in sorted(latest.values(),
                                  key=lambda x: x[1]):
        if str(r.get("status") or "") != "completed":
            pending.append(name)
        elif str(r.get("conclusion") or "") not in (
                "success", "neutral", "skipped"):
            red.append(f"{name}={r.get('conclusion') or '无结论'}")
    return red, pending, len(latest)


def checks_fallback_part(facts, ms, org=False):
    """checks=None 时的判据分部：返回 (checks_fallback 标签,
    blockers, unknowns, notes, queue_reason)。替代核实成立
    标签为 actions+mergeable_state，红/未完成为
    actions_red/actions_pending，其余为空且照 unknown/披露。"""
    err = facts.get("checks_error") or "原因未知"
    runs = facts.get("actions_runs")
    if runs is not None:
        red, pending, n = _actions_diff(runs)
        if red:
            return ("actions_red",
                    ["checks 替代核实红灯（check-runs 读不到："
                     f"{err}；Actions runs head_sha 最新红："
                     + "、".join(red) + "）"], [], [], "CI 红灯")
        if pending:
            return ("actions_pending",
                    ["checks 替代核实未完成（check-runs 读不到："
                     f"{err}；Actions runs head_sha 未完成："
                     + "、".join(pending) + "）"], [], [], "等 checks")
        if ms in ("clean", "has_hooks"):
            return ("actions+mergeable_state", [], [],
                    [f"checks 替代核实通过（check-runs 读不到：{err}；"
                     f"Actions runs head_sha {n} 项最新全过/无运行＋"
                     f"mergeable_state={ms}；check-runs 本身未核实，"
                     "替代范围明示不假绿）"], "")
        if org:
            return ("", [], [],
                    ["checks 未核实（组织令牌 check-runs 读不到："
                     f"{err}；Actions runs 全过但 mergeable_state="
                     f"{ms or 'unknown'} 非 clean，组织仓以 verdict "
                     "明示为准，不假绿）"], "")
        return ("", [],
                [f"checks 未核实（check-runs 读不到：{err}；Actions "
                 f"runs 全过但 mergeable_state={ms or 'unknown'} 非 "
                 "clean，替代核实不成立，不假绿）"], [], "")
    if org:
        return ("", [], [],
                ["checks 未核实（组织令牌 check-runs 读不到："
                 f"{err}；组织仓以 verdict 明示为准，不假绿）"], "")
    extra = (f"；Actions 替代核实亦读不到：{facts['actions_runs_error']}"
             if facts.get("actions_runs_error") else "")
    return ("", [],
            [f"checks 未核实（check-runs 读不到：{err}{extra}，"
             "不假绿）"], [], "")
