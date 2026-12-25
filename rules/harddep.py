#!/usr/bin/env python3
"""rules.harddep — 硬依赖下游改挂义务派生单点（出处见
rules.registry）。

落门控当刻的硬依赖提示（teamlib.hard_dep_warnings）在审查行
尚不存在且标题无硬依赖语义时不触发，工作行交件 done 后
clerk 清门控，下游会假 ready。改挂义务须在事实变化的转换
点再派生：工作行 done 且有下游挂靠时本模块当场点名下游与
改挂命令，done 作者正是刚开 PR/审查行、知道硬软的人。
独立小模块承接判据，teamlib 灰名单体量只许缩（同
checksready 先例）。纯判读零 IO，行形态判据复用 teamlib
单点不复刻。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import teamlib  # noqa: E402 判据层同层单点（审查行/对应审查行读法）


def work_done_downstream_notice(rows, row, downstream_ids):
    """工作行 done 时的下游改挂义务派生：下游 blocked_by 挂
    工作行时，工作行交件 done 即自动解锁下游——硬依赖（开工
    前提是成果已进目标分支）会假 ready，落门控当刻的提示在
    审查行尚不存在且标题无硬依赖语义时不触发，义务只能靠
    人记。done 当刻作者刚交件、知道 PR 与硬软，在此点名
    下游：已有对应活审查行则给出逐下游的 team gate 改挂
    命令；无可认对应审查行（审查行标题未带本行号/ref 时
    corresponding_review_rows 认不出）则提示本轮已开 PR 的
    同动作落审查行并改挂。软依赖（只需结论/交件内容）解锁
    合法，提示明示可忽略。不拦截 done：硬/软判据在作者，
    工具只把义务端到转换点，与 hard_dep_warnings 同口径。
    返回提示串，无下游/非工作行返回 ""。"""
    if not downstream_ids or teamlib.is_review_row(row):
        return ""
    if (row.get("kind") or "") not in ("", "work"):
        return ""
    tid = row.get("id")
    ids = "、".join(f"#{i}" for i in downstream_ids)
    reviews = teamlib.corresponding_review_rows(rows, row)
    if reviews:
        rids = ",".join(str(r["id"]) for r in reviews)
        cmds = "；".join(
            f"team gate {i} --blocked-by {rids} "
            "--reason <PR链接>"
            for i in downstream_ids)
        return (
            f"notice: 下游 {ids} 的 blocked_by 挂本工作行 "
            f"#{tid}，本行 done 将自动解锁下游；已有对应活审查行 "
            f"{'、'.join('#' + str(r['id']) for r in reviews)}——"
            "若下游开工前提是本行成果已进目标分支（硬依赖，"
            "by940528-sudo/muse-ops#415 裁定），现在改挂审查行"
            f"（合入才 done）：{cmds}；仅需结论/交件内容的"
            "软依赖解锁合法，可忽略本提示")
    return (
        f"notice: 下游 {ids} 的 blocked_by 挂本工作行 #{tid}，"
        "本行 done 将自动解锁下游，板上无标题可认的对应活审查行"
        "——若本轮已开 PR 且下游开工前提是成果已进目标分支"
        "（硬依赖，by940528-sudo/muse-ops#415 裁定），同动作落"
        "审查行并把下游改挂审查行（合入才 done，team gate "
        "<下游行号> --blocked-by <审查行号> --reason "
        "<PR链接>），否则下游假 ready；"
        "仅需结论/交件内容的软依赖解锁合法，可忽略本提示")
