#!/usr/bin/env python3
"""reconciler 跨仓审查对账类（ops#653 ①）：跨仓 verdict/round/CI 行、审查销重、合入 verdict 审计。审查义务只由 derive 派生（唯一派生引擎），本模块只做存量收尾与审计落行。"""

import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import inbox  # noqa: E402
import bookkeep  # noqa: E402
import gh  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
from schema import (  # noqa: E402
    find_command, parse_machine_line, parse_signer, parse_verdict,
)
from rules.predicates import (  # noqa: E402 判据单点
    _members, thread_ref, _round_src_key, _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers, _open_rework_rows, _author_rereview_request, _rework_submitted, _rounds_skip_set, _pool_review_covers_head, _rounds_carrier, _xrepo_round_cmds, _is_clerk_auto_review_src, _iso_epoch,
)
from rules.close import close_rule  # noqa: E402
from rules.mergeboard import (  # noqa: E402
    direct_merge_exempt, trace_approvers_consistent)
from .review import pr_decide_parties, rounds_actions  # noqa: E402
from .common import (  # noqa: E402
    _tag_round_group, needs_human, noop, status_block_action,
)


def reconcile_xrepo_verdict_rows(repo, data, rows, stamps=None):
    """⑤ verdict 对账收尾（ops#197；建行段 by940528-sudo/muse-ops#300
    子单 2D-A 删除，派生单轨）：rework/re-review 义务由 derive 据
    verdict 事实与当前头派生，文员不再建返工/复审行。本段只保留
    存量行收尾职责：按开放 PR 最新有效 verdict 与当前头判读——
    返工交件门（ops#401：作者返工行未 done 且未明确请复审时新头
    是在途提交，存量文员自动复审行指当前头同门自动销、手工行不
    销只出声）；同 PR 同头复审行销重（保留指名/最早行，池覆盖
    当前头的未认领行本身即保留行，板行 2671）；义务已由 derive
    承接后未认领池待审行收尾（与 ③ 同口径只动 pool/ready），但
    新头无活保留行时不销存量池行（替代义务在派生面、未落板，
    销行即孤儿销行，muse-pings#121 板行 2658/2670）；头未变
    （当前头已有 verdict）池收尾照常。最新 verdict 为 approve
    时不动；当前头未知/新头判不准时出声跳过。轮次计数由
    reconcile_xrepo_rounds 同轮扫描计账（C5 T1），不在本段。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    pr_heads = data.get("pr_heads") or {}
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue  # 无评论/读取失败（降级已披露）：无 verdict 可判
        if not any("/verdict" in (c.get("body") or "")
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        verdicts = _xrepo_verdicts(comments, author, members, expected)
        if not verdicts:
            continue
        v = verdicts[-1]
        if v["action"] != "changes":
            continue
        signer, cid = v["signer"], v["cid"]
        head = pr_heads.get(str(n)) or {}
        head_sha = head.get("sha") or ""
        if not head_sha:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 已打回（评论 {cid}）"
                f"但当前头未知，本轮不落行"))
            continue
        head7 = head_sha[:7]
        head_ts = _iso_epoch(head.get("ts"))
        if v["sha"]:
            new_head = not head_sha.startswith(v["sha"])
        elif head_ts and v["ts"]:
            new_head = head_ts > v["ts"]
        else:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 打回未绑头且头时刻"
                f"未知，判不准是否已有返工新头，本轮不落行"))
            continue
        keep_ids = set()  # 本轮判定保留、池收尾不得销的行
        if not new_head:
            if not author:
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 已打回（评论 "
                    f"{cid}）但作者代号认不出，返工行无处落"))
                continue
            src = f"xrepo-verdict-{repo}-{n}-c{cid}"
            cover = _xrepo_row_covers(
                ref_rows, author, "[返工]", src, cid,
                [v["sha"][:7] if v["sha"] else head7], v["ts"])
            if not cover:
                # 本仓事件路已把审查行转移给作者（meta.rounds_src
                # 记来源评论）：义务已落，不另建返工行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == author and teamlib.is_review_row(r)
                     and f"c{cid}" in bookkeep.rounds_srcs(
                         teamlib.parse_meta(r.get("meta", "")))),
                    None)
        else:
            src = f"xrepo-rereview-{repo}-{n}-c{cid}-{head7}"
            open_rework = _open_rework_rows(ref_rows, author)
            requested = _author_rereview_request(
                comments, author, since_ts=v["ts"], head7=head7,
                head_ts=head_ts)
            if open_rework and not requested:
                # ops#401 交件门：在途新头不落可认领复审行；存量
                # 文员自动复审行指当前头且未认领的同门销掉，免
                # 审查者认领审在途头并机械计轮。手工行与已认领
                # 行不自动销，出声提示（其 verdict 不计轮，见
                # reconcile_xrepo_rounds 交件门）。
                ids = "、".join(f"#{r['id']}" for r in open_rework)
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 新头 {head7} "
                    f"为返工在途提交（返工行 {ids} 未 done、作者"
                    f"未请复审），不落复审行、不计轮"
                    f"（by940528-sudo/muse-ops#401）"))
                for r in ref_rows:
                    if (r["state"] != "done"
                            and "[复审]" in (r.get("title") or "")
                            and head7 in (r.get("title") or "")):
                        if ((r.get("src") or "").startswith(
                                "xrepo-rereview-")
                                and r["state"] == "ready"):
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账收尾：{repo} "
                                         f"PR #{n} 在途新头 {head7} "
                                         f"的自动复审行 #{r['id']} "
                                         f"被返工交件门销掉"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": r["id"]})
                        else:
                            keep_ids.add(r["id"])
                            actions.append(noop(
                                f"verdict 对账：{repo} PR #{n} "
                                f"复审行 #{r['id']} 指在途新头 "
                                f"{head7}（手工行或已认领），不"
                                f"自动销；该头 verdict 不计轮"
                                f"（by940528-sudo/muse-ops#401）"))
                cover = True  # 本轮不建行（交件门已处置）
            else:
                cover = _xrepo_row_covers(
                    ref_rows, signer, "[复审]", src, cid, [head7],
                    head_ts)
            if not cover:
                # 原审查人已持有指向当前头的活审查行：义务已在
                # 其名下，不另建复审行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == signer
                     and r["state"] != "done" and teamlib.is_review_row(r)
                     and teamlib.parse_meta(
                         r.get("meta", "")).get("head") == head7),
                    None)
            if not cover:
                # 板行 2671：未认领池审查行已覆盖当前头（作者
                # 返工交件手工落池请复审）即保留行，不另建指名
                # 行、不被池收尾取代销；多张覆盖池行留最早、
                # 余者销重（保留行在板，销重不孤儿）。
                pool_covers = sorted(
                    (r for r in ref_rows
                     if _pool_review_covers_head(
                         r, head7, head_ts, v["ts"])),
                    key=lambda r: r["id"])
                if pool_covers:
                    cover = pool_covers[0]
                    for dup in pool_covers[1:]:
                        actions.append({
                            "kind": "row-done",
                            "text": (f"verdict 对账销重：{repo} "
                                     f"PR #{n} 同头 {head7} 池复审"
                                     f"行重复，保留 "
                                     f"#{cover['id']}、销 "
                                     f"#{dup['id']}（板行 2671）"),
                            "writes": 1, "draft": None,
                            "done": dup["id"]})
            if not cover:
                # ops#401 去重：同 PR 同头已有活复审行（手工行/
                # 他人行/已认领池行）即覆盖，不再建第二行；
                # 多张 ready 重复行保留指名行、余者销重。未认领
                # 池行覆盖当前头已在上段作保留行，不进此段。
                live_rr = sorted(
                    (r for r in ref_rows
                     if r["state"] != "done"
                     and not (r["owner"] == "pool"
                              and r["state"] == "ready")
                     and "[复审]" in (r.get("title") or "")
                     and head7 in (r.get("title") or "")),
                    # 指名行优先于已认领池行保留
                    key=lambda r: (r["owner"] == "pool", r["id"]))
                if live_rr:
                    cover = live_rr[0]
                    for dup in live_rr[1:]:
                        if dup["state"] == "ready":
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账销重：{repo} "
                                         f"PR #{n} 同头 {head7} "
                                         f"复审行重复，保留 "
                                         f"#{live_rr[0]['id']}、销 "
                                         f"#{dup['id']}"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": dup["id"]})
        # 义务由 derive 承接（头未变 rework 进作者收件箱、新头
        # re-review 进池）：未认领池待审行收尾，免他人再认领审
        # 旧头。本轮判定保留的行（覆盖行、交件门明示不销的手工
        # 行）不在收尾之列。新头无活保留行时不销存量池行——
        # 替代义务只在派生面、未落板，销行即孤儿销行（板行
        # 2671）；已有活保留行时收尾属销重、照常执行；头未变
        # （当前头已有 verdict）收尾照常执行。
        if isinstance(cover, dict):
            keep_ids.add(cover["id"])
        keeper_live = (isinstance(cover, dict)
                       and cover.get("state") != "done")
        if new_head and not keeper_live:
            continue
        already_done = {a["done"] for a in actions
                        if a["kind"] == "row-done"}
        for r in ref_rows:
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and teamlib.is_review_row(r)
                    and r["id"] not in already_done
                    and r["id"] not in keep_ids):
                actions.append({
                    "kind": "row-done",
                    "text": (f"verdict 对账收尾：{repo} PR #{n} 已"
                             f"打回，池待审行 #{r['id']} 被派生"
                             f"返工/复审义务取代，自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]})
    return actions


def reconcile_xrepo_rounds(repo, data, rows, stamps=None,
                      archived_srcs=(), archived_rows=()):
    """⑦ 跨仓轮次机械计数（C5 T1，板行 1729）：跨仓 PR 评论不
    进本仓事件面，/verdict changes 与 /round 此前不计轮、靠人
    工对账。对账扫描按开放 PR 评论全集重演计轮事件（打回＋
    异议往返＋改派重开，判读与本仓事件路同口径），以来源评论
    id 幂等：已记入链上任一行 meta.rounds_src 的事件不重复
    +1，新事件逐条累加并落轮次账评论（落关联单，key 幂等）、
    已用=2 落池行调和、>=3 落 decide 行进池（rounds_actions
    同组动作，行 src 板+归档双查去重）。计数写回承载行 meta
    （_rounds_carrier），状态块轮次栏由 reconcile_bookkeep_scan 自动
    对账呈现（live 审查行优先、无 live 时取链最大值），两处不
    再人工对。无承载行（板上无
    该 PR 任何行）本轮跳过，认领落租约行后下轮再计。返工交件
    门（ops#401）：首轮打回照计；其后打回须在上一打回之后有
    返工交件信号（作者请复审帖，或返工行窗口内 done），或其间
    有 approve 开新周期，才计轮；无信号＝审的是在途新头，流程
    账不计轮，来源键落 meta.rounds_skip 留痕防后来重计。已计
    过轮的存量事件（rounds_src 在册）不回头改账，纠正走裁决。
    同头同结论去重（板行 2244）：同一审查人对同一头（绑头 sha
    前 7 位）重提同一打回结论（理由，理由已空白归一）只计
    一轮——机读行补提等机械重提不是新一轮审查，期间哪怕有返工
    交件信号也不计（头没变即无新代码可审）；重复来源落
    rounds_skip 留痕。未绑头的 verdict 判不准是否同头，不去重，
    仍走交件门。同头不同结论（理由不同）照常按新事件判读。
    去重键只登记真正计过轮的事件（本轮新计，或已在 rounds_src
    的存量已计）：in_transit skip（首提审在途新头、根本没计过）
    与 rounds_skip 存量 skip 都不登记——否则作者交件后审查人
    同头同结论重提会被误当重复吞掉、该头这一轮永不计数
    （板行 2286，bai4 打回 7672551759）。approve 开新周期后
    同头同结论再打回是新周期的新判读，同样不去重、照交件门
    计轮（approve 本身即开新周期信号）；该次计轮后无新 approve
    的同头同结论重提仍去重。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(archived_srcs or ())
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue
        if not any(("/verdict" in (c.get("body") or "")
                    or "/round" in (c.get("body") or ""))
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        carrier = _rounds_carrier(ref_rows)
        if carrier is None:
            continue
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        parties = {x for x in (author, expected) if x}
        all_verdicts = _xrepo_verdicts(comments, author,
                                       members, expected)
        events = [{"event": "打回", "signer": v["signer"],
                   "cid": v["cid"], "ts": v["ts"],
                   "sha": v.get("sha"), "reason": v.get("reason") or ""}
                  for v in all_verdicts if v["action"] == "changes"]
        events += _xrepo_round_cmds(comments, author, members,
                                    parties)
        if not events:
            continue
        events.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
        seen = {}
        for r in ref_rows:
            seen.update(bookkeep.rounds_srcs(
                teamlib.parse_meta(r.get("meta", ""))))
        used = max((bookkeep.rounds_of(r) for r in ref_rows),
                   default=0)
        meta = teamlib.parse_meta(carrier.get("meta", ""))
        skip = _rounds_skip_set(ref_rows)
        new_events, new_skips = [], []
        prev_changes_ts = None
        # 同头同结论去重键 -> 该键真正计轮的时刻（板行 2244/2286）
        verdict_keys = {}
        approve_ts = [v["ts"] for v in all_verdicts
                      if v["action"] != "changes" and v["ts"]]
        for e in events:
            src_key = f"c{e['cid']}"
            if e["event"] != "打回":
                # /round 不走交件门（经手人声明照计）
                if src_key not in seen:
                    used += 1
                    seen[src_key] = used
                    bookkeep.with_round_src(meta, src_key, used)
                    new_events.append((e, used))
                continue
            dedup_key = None
            if e.get("sha"):
                dedup_key = (e["signer"], e["sha"][:7],
                             e.get("reason") or "")
            if dedup_key is not None and dedup_key in verdict_keys \
                    and not any(
                        verdict_keys[dedup_key] is not None
                        and verdict_keys[dedup_key] < t
                        <= (e["ts"] or 0) for t in approve_ts):
                # 同头同结论重提（机读行补提等）：不计轮、不更新
                # 上一打回时刻（同一事件），来源落 rounds_skip。
                # 已在 rounds_src 的存量重复不回头改账，只跳过。
                # 计轮后有 approve 开新周期则不走这里：新周期
                # 同头同结论再打回是新判读，照交件门计轮。
                if src_key not in seen and src_key not in skip:
                    skip.add(src_key)
                    new_skips.append({**e, "skip_why": "dup"})
                continue
            in_transit = (
                prev_changes_ts is not None
                and not any(prev_changes_ts < t <= (e["ts"] or 0)
                            for t in approve_ts)
                and not _rework_submitted(
                    ref_rows, comments, author,
                    prev_changes_ts, e["ts"]))
            prev_changes_ts = e["ts"] or prev_changes_ts
            if src_key in seen:
                # 存量已计事件：登记去重键（其后同头同结论
                # 重提才判得准重复），不重复计轮。
                if dedup_key is not None:
                    verdict_keys[dedup_key] = e["ts"]
                continue
            if src_key in skip:
                # rounds_skip 存量（在途 skip／重复 skip）没计过
                # 轮，不登记去重键：交件后同头同结论重提须能
                # 计新轮；重复 skip 的原计轮事件在全集重演中
                # 先到、已登记，不靠本条登记。
                continue
            if in_transit:
                # 在途 skip 不登记去重键（板行 2286）：首提没
                # 计过，交件后同头同结论重提照交件门计轮。
                skip.add(src_key)
                new_skips.append(e)
                continue
            used += 1
            seen[src_key] = used
            bookkeep.with_round_src(meta, src_key, used)
            new_events.append((e, used))
            if dedup_key is not None:
                verdict_keys[dedup_key] = e["ts"]
        if new_skips:
            meta["rounds_skip"] = ",".join(sorted(skip)[-20:])
            for e in new_skips:
                why = ("与先前同头同结论打回重复（重提不重复计轮，"
                       "板行 2244）"
                       if e.get("skip_why") == "dup" else
                       "审的是返工未交件的在途新头，不计轮"
                       "（by940528-sudo/muse-ops#401）")
                actions.append(noop(
                    f"跨仓计轮 {repo} PR #{n}：打回评论 {e['cid']} "
                    f"{why}"))
            if not new_events:
                actions.append({
                    "kind": "rounds-skip",
                    "text": (f"跨仓计轮 {repo} PR #{n}：不计轮"
                             f"来源落承载行 #{carrier['id']} "
                             f"meta.rounds_skip"),
                    "writes": 1, "draft": None,
                    "update": {"id": carrier["id"],
                               "set": {"meta":
                                       teamlib.fmt_meta(meta)}}})
        if new_events:
            meta["rounds"] = str(used)
            actions.append({
                "kind": "rounds-count",
                "text": (f"跨仓计轮 {repo} PR #{n}：新计 "
                         f"{len(new_events)} 轮，已用 {used}/"
                         f"{bookkeep.ROUND_LIMIT}（承载行 "
                         f"#{carrier['id']}）"),
                "writes": 1, "draft": None,
                "update": {"id": carrier["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}})
        # 落账动作组：新计事件逐条出账（评论 key 幂等）。无新计
        # 时不重发账评论（防每轮扫描重复查评论面；计数正本在
        # meta＋状态块轮次栏，账评论失败由下一计轮事件的累计
        # 账呈现），只在两段升级行缺失时补产行动作（src 双查）。
        emit = list(new_events)
        if not emit and used >= bookkeep.ROUND_LIMIT - 1:
            counted = [e for e in events
                       if f"c{e['cid']}" in seen]
            if counted:
                emit = [(counted[-1], used)]
        for e, e_used in emit:
            if not e_used:
                continue
            syn_ev = {"repo": repo, "number": n,
                      "thread_body": pr.get("body") or "",
                      "body": "", "comment_id": e["cid"]}
            for a in rounds_actions(
                    syn_ev, carrier, e_used, e["event"],
                    e["signer"],
                    parties=pr_decide_parties(
                        ref, rows, archived_rows,
                        extra=tuple(
                            [author, expected]
                            + [v["signer"] for v in all_verdicts]
                            + [x["signer"] for x in events]))):
                if not new_events and a.get("comment"):
                    continue
                if a.get("row") and a["row"].get("src") in known_srcs:
                    continue
                actions.append(a)
                if a.get("row"):
                    known_srcs.add(a["row"].get("src"))
    return actions


def reconcile_xrepo_ci_rows(repo, data, rows, now):
    """⑥ CI 存量行收尾（CI 下架，by940528-sudo/muse-ops#473
    用户裁定、by940528-sudo/muse-ops#489 通知）：CI 红不再是
    处理事项，derive 不再派生 rework(ci-red)、文员不建 CI
    返工行；存量 clerk-ci 行的义务已消灭，不等回绿/PR 关闭，
    本仓全部活 clerk-ci 行（ready/doing）一律自动置 done。
    手工行（src 非 clerk-ci- 前缀）不碰。"""
    actions = []
    src_prefix = f"clerk-ci-{repo}-"
    for r in rows:
        if r["state"] == "done":
            continue
        if not (r.get("src") or "").startswith(src_prefix):
            continue
        actions.append({
            "kind": "row-done",
            "text": (f"CI 已下架收尾：{repo} CI 返工行 #{r['id']} "
                     "义务消灭，自动置 done"),
            "writes": 1, "draft": None, "done": r["id"]})
    return actions


def reconcile_review_dedup(rows):
    """⑧ 一审行同 ref 事后销重（板行 2299）：手工带依赖门审查行
    与文员跨仓自动行竞态双建（实证板行 2294/2295，updated 差
    5 秒，快照判据防不住）后，同 ref 出现两张活一审行。保留行
    判据：依赖门目标（有行 blocked_by 挂它）＞已认领（owner 非
    pool）＞手工行＞最早行——依赖门不因销重悬空，等于合并依赖
    门到保留行。冗余行是文员自动行且 ready 未认领（pool）时
    自动置 done；冗余行已被认领或为手工行时不强销（不夺已接手
    的活、不删手工标题里的门控说明），出声提示认领者按让路
    规矩销账。复审/复核/二审/返工行不计入（判据正本
    teamlib.is_first_review_row）；done 行不参与。"""
    actions = []
    gate_targets = set()
    for r in rows:
        if r["state"] == "done":
            continue
        for b in r.get("blocked_by") or []:
            if str(b).isdigit():
                gate_targets.add(int(b))
    by_ref = {}
    for r in rows:
        if r["state"] == "done" or not teamlib.is_first_review_row(r):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref:
            by_ref.setdefault(ref, []).append(r)
    for ref in sorted(by_ref):
        group = by_ref[ref]
        if len(group) < 2:
            continue

        def keeper_key(r):
            return (r["id"] not in gate_targets,
                    r["owner"] == "pool",
                    _is_clerk_auto_review_src(r.get("src")),
                    r["id"])

        keeper = min(group, key=keeper_key)
        for r in sorted(group, key=lambda x: x["id"]):
            if r["id"] == keeper["id"]:
                continue
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and _is_clerk_auto_review_src(r.get("src"))):
                actions.append({
                    "kind": "row-done",
                    "text": (f"一审行去重销重：ref={ref} 已有保留行"
                             f" #{keeper['id']}（owner={keeper['owner']} "
                             f"{keeper['state']}"
                             f"{'、依赖门目标' if keeper['id'] in gate_targets else ''}），"
                             f"文员自动行 #{r['id']}（src={r.get('src')} "
                             f"ready 未认领）自动置 done，防双认领双审"),
                    "writes": 1, "draft": None, "done": r["id"]})
            else:
                actions.append(noop(
                    f"一审行重复待让路：ref={ref} 活一审行 "
                    f"{'、'.join('#' + str(x['id']) for x in group)} "
                    f"并存，保留行判为 #{keeper['id']}；冗余行 "
                    f"#{r['id']}（owner={r['owner']} {r['state']}）"
                    f"已被认领或为手工行，文员不强销，请认领者读回"
                    f"双行后让路销账"))
    return actions


def _merge_audit_key(src):
    """merge-audit 幂等键归一单点：仓段全名/短名/旧别名一律归一
    稳定短名（仓改名不换键），非该形态或仓段不在注册表（含别名
    表）者原样返回不猜。仓段可含连字符/点号，自右切号与头8。"""
    s = src or ""
    if not s.startswith("merge-audit-"):
        return s
    parts = s[len("merge-audit-"):].rsplit("-", 2)
    if len(parts) != 3:
        return s
    token, number, head8 = parts
    full = teamlib.repo_full_name(token)
    if not full or not number.isdigit() \
            or not re.fullmatch(r"[0-9a-fA-F]{8}", head8):
        return s
    return (f"merge-audit-{teamlib.REPO_SHORT[full]}"
            f"-{int(number)}-{head8.lower()}")


def _merge_audit_known_keys(rows, ev):
    """已落 merge-audit 键集：活板任一状态（含 done 未归档）＋
    归档 src＋归档行三面并集归一；归档两面同源双载，任一载入
    路径缺席另一面兜底。"""
    keys = {_merge_audit_key(r.get("src")) for r in rows}
    keys.update(_merge_audit_key(s)
                for s in ev.get("archived_srcs") or [])
    keys.update(_merge_audit_key(r.get("src"))
                for r in ev.get("archived_rows") or [])
    return keys


def _merged_verdict_violations(fact, chain, trace, head, exempt_gap,
                               marker_gap=""):
    """verdict 链缺环与 merge-trace 痕迹不符项汇总。

    marker_gap 只在链或痕迹另有缺环时并列呈现：链齐且
    正门痕迹完整时合入本身合规，不合式的豁免标记（多为
    正文示例残留）不单独构成违规。"""
    violations = list(chain["missing"])
    if trace is None:
        violations.append(
            "merge commit 无 merge-trace 痕迹（未经 team "
            "merge 正门合入）")
    else:
        if exempt_gap:
            violations.append(exempt_gap)
        if not head.startswith(trace["head"]):
            violations.append(
                f"merge-trace 头 {trace['head'][:8]} 与合入头 "
                f"{head[:8]} 不符")
        if not trace.get("exempt"):
            merger_chain = _derive.verdict_chain(
                fact, merger=trace["merger"])
            for m in merger_chain["missing"]:
                if m not in violations:
                    violations.append(m)
        if not trace_approvers_consistent(chain, trace):
            violations.append(
                f"merge-trace approvers "
                f"{'、'.join(trace['approvers']) or '无'} 与现查"
                f"链 {'、'.join(chain['approvers']) or '无'} 不符")
    if marker_gap and violations:
        violations.append(marker_gap)
    return violations


def _merged_verdict_dedup_actions(ref, rows, archived_rows):
    """同 ref 同题决断覆盖判据，返回动作列表（空＝无覆盖）。

    src 幂等只认同一 merge-audit 来源键，手工转手 decide 行、
    仓名别名 src、异头 src 均不在 known_srcs 内，实体已裁或
    在办仍会再生同义 decide。派生前按 ref 查活板加归档的同题
    决断覆盖：已 done、带裁定证据锚（meta ref_anchor=evidence）、
    或未结在办，任一成立即不重派生。同题判据收窄为
    src=merge-audit-* 或标题含 verdict 链，防同 ref 无关决断
    误吞真违规。存量重复未结行同轮收尾：已有 done 或证据锚时
    未认领自动行自动销、已认领或手工行只出声待让路；无 done
    时多张未结保留一张（doing 优先、其次最早），冗余未认领
    自动行销、其余出声。无覆盖时返回空，调用方照旧落 decide。
    """
    def _audit_related(r):
        if teamlib.normalize_ref(r.get("ref") or "") != ref:
            return False
        title = r.get("title") or ""
        topical = ((r.get("src") or "").startswith("merge-audit-")
                   or "verdict 链" in title
                   or "verdict链" in title)
        if not topical:
            return False
        meta = teamlib.parse_meta(r.get("meta") or "")
        return (r.get("kind") == "decide"
                or meta.get("ref_anchor") == "evidence")

    related = [r for r in list(rows) + list(archived_rows)
               if _audit_related(r)]
    settled = [r for r in related if r.get("state") == "done"
               or teamlib.parse_meta(
                   r.get("meta") or "").get(
                       "ref_anchor") == "evidence"]
    open_related = [r for r in related
                    if r.get("state") in ("ready", "doing")]
    if not (settled or open_related):
        return []
    actions = []
    if settled:
        anchor = min(settled, key=lambda r: r["id"])
        why = (f"同 ref 已有决断/证据锚行 #{anchor['id']}"
               f"（{anchor.get('state')}）")
        settled_ids = {r["id"] for r in settled}
        redundant = [r for r in open_related
                     if r["id"] not in settled_ids]
    else:
        keeper = min(open_related, key=lambda r: (
            r.get("state") != "doing", r["id"]))
        why = (f"同 ref verdict 链决断行 #{keeper['id']}"
               f"（{keeper.get('owner')} "
               f"{keeper.get('state')}）未结在办")
        redundant = [r for r in open_related
                     if r["id"] != keeper["id"]]
    actions.append(noop(
        f"verdict 链对账防重派生 {ref}：{why}，不重落 "
        "decide 行（板行 5989，5977 裁定）"))
    for r in sorted(redundant, key=lambda x: x["id"]):
        if (r.get("state") == "ready"
                and r.get("owner") == "pool"
                and (r.get("src") or "").startswith(
                    "merge-audit-")):
            actions.append({
                "kind": "row-done",
                "text": (f"verdict 链对账存量重复销行："
                         f"{ref} {why}，未认领自动决断行 "
                         f"#{r['id']}（src={r.get('src')}）"
                         "自动置 done，防双裁"),
                "writes": 1, "draft": None,
                "done": r["id"]})
        else:
            actions.append(noop(
                f"verdict 链对账存量重复待让路：{ref} "
                f"{why}，重复决断行 #{r['id']}"
                f"（{r.get('owner')} {r.get('state')}）"
                "已认领或手工行，文员不强销，请认领者"
                "读回后让路销账/escape close"))
    return actions


def _exempt_audit_action(ref, pr, fact, chain, trace, head):
    """豁免合入知悉判读：正门痕迹豁免与直落标记豁免任一
    完整即降知悉不落 decide，只留痕。返回 (知悉动作或
    None, 痕迹豁免缺环, 标记豁免缺环, 标记)。"""
    exempt_ok, exempt_gap = _derive.merge_exempt_valid(trace)
    if exempt_ok and head.startswith(trace["head"]) \
            and trace_approvers_consistent(
                chain, trace, require_prefix=False):
        return noop(
            f"verdict 链对账知悉 {ref}：用户直达豁免合入"
            f"（exempt={trace['exempt']}，依据指针 "
            f"{trace['basis']}，合入者 {trace['merger']}，"
            f"合入头 {head[:8]}），结构化豁免痕迹完整，"
            "不落 decide（板行 3673 裁定）"), "", "", None
    marker_ok, marker_gap, marker = direct_merge_exempt(
        pr.get("body") or "", pr.get("merge_commit_message"),
        fact["author"], head)
    if marker_ok:
        return noop(
            f"verdict 链对账知悉 {ref}：bai0 直落豁免合入"
            f"（merge-exempt 标记在 {marker['source']}，"
            f"exempt={marker['exempt']}，依据指针 "
            f"{marker['basis']}，合入者 {marker['merger']}，"
            f"合入头 {head[:8]}），机读豁免标记完整，"
            "不落 decide（板行 6415，裁定 "
            "by940528-sudo/muse-ops#807 comment "
            "7910390908）"), "", "", marker
    return None, exempt_gap, marker_gap, marker

def reconcile_merged_verdict_audit(repo, data, rows, ev):
    """已合入 PR verdict 链对账（板行 3554 裁定旁门/板行 3555）：
    全队共用账号，merge 接口无法对个人封死，team merge 正门可
    被绕过——文员对裁定后合入的 PR 机械核合入头 verdict 链
    （derive.verdict_chain 唯一判据）与 merge-trace 痕迹，违规
    （链不齐/无痕迹/痕迹与链不符/豁免缺依据指针）自动落
    decide 行进池请非当事人裁。幂等：src=merge-audit-<仓短名>-<号>-<头8>，同 PR
    同头已有行任一状态（含 done 未归档/归档）即不重落，存量全名/旧别名仓段归一短名同判；
    同 ref 同题决断已裁/在办亦不重派生、存量重复未认领自动行自动销。证据不全（读不
    到、merge commit message 读不到、verdict 时刻读不到）只
    noop 披露不判违规；verdict 只计合入时刻（merged_at）及
    之前者，合入后补发不补齐缺环、也不误判合规合入（板行
    3561 返工）；裁定前合入不回溯。机读行判据生效时点
    （derive.MACHINE_LINE_AUDIT_EPOCH，板行 4119）前合入、
    唯一缺环为机读行者降知悉不落 decide。"""
    actions = []
    # 身份反查面＝活板＋归档行并集（板行 4682）：审查行合入后
    # 归档，对账天然在归档后跑，只传活板必误判无署名 verdict。
    id_rows = teamlib.identity_rows(rows, ev.get("archived_rows"))
    known_srcs = _merge_audit_known_keys(rows, ev)
    for pr in data.get("merged_prs") or []:
        merged_epoch = _derive.parse_time(pr.get("merged_at")) or 0
        if merged_epoch < _derive.MERGE_AUDIT_EPOCH:
            continue
        n = pr.get("number")
        head = pr.get("head_sha") or ""
        src = _merge_audit_key(f"merge-audit-{repo}-{n}-{head[:8]}")
        if src in known_srcs:
            continue
        ref = teamlib.make_ref(repo, n)
        if pr.get("comments") is None or not head \
                or "changed_files" not in pr \
                or pr.get("merge_commit_message") is None:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：已合入事实不全"
                "（评论/头/改动文件/merge commit message 读不到，"
                "读不到痕迹与确认无痕迹须区分），本轮不判违规"))
            continue
        verdicts = []
        verdict_time_unknown = False
        for c in pr.get("comments") or []:
            v = parse_verdict(c.get("body") or "")
            if v:
                at_epoch = _derive.parse_time(
                    c.get("created_at"))
                if not at_epoch:
                    verdict_time_unknown = True
                    break
                if at_epoch > merged_epoch:
                    continue
                verdicts.append({ "value": v["action"],
                    "head_sha": v.get("sha") or "",
                    "at": c.get("created_at") or "",
                    "by": teamlib.resolve_identity(
                        c.get("body") or "", id_rows, pr_ref=ref)})
        if verdict_time_unknown:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：verdict 评论时刻"
                "读不到，无法按 merged_at 截断，本轮不判违规"))
            continue
        fact = {"repo": f"by940528-sudo/{repo}", "number": n,
                "state": "closed", "merged_at": pr.get("merged_at"),
                "head_sha": head,
                "head_pushed_at": pr.get("head_pushed_at") or "",
                "head_pusher": teamlib.resolve_identity(
                    pr.get("head_commit_message") or "", id_rows, pr_ref=ref),
                "author": teamlib.author_identity(
                    pr.get("title") or "", pr.get("body") or ""),
                "title": pr.get("title") or "",
                "body": pr.get("body") or "",
                "changed_files": pr.get("changed_files"),
                "changed_files_truncated":
                    bool(pr.get("changed_files_truncated")),
                # 机读行事实（板行 4083）：缺有效机读行合入，
                # 即使 /verdict 与痕迹齐也判违规落 decide。
                "machine_line_valid": bool(parse_machine_line(
                    pr.get("body") or "",
                    _members(id_rows)).get("valid")),
                "verdicts": verdicts}
        chain = _derive.verdict_chain(fact)
        if chain["big"] is None:
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：{chain['big_reason']}"
                "，本轮不判违规"))
            continue
        trace = _derive.parse_merge_trace(
            pr.get("merge_commit_message"))
        exempt_action, exempt_gap, marker_gap, marker = \
            _exempt_audit_action(ref, pr, fact, chain, trace, head)
        if exempt_action:
            actions.append(exempt_action)
            continue
        violations = _merged_verdict_violations(
            fact, chain, trace, head, exempt_gap, marker_gap)
        # 机读行判据生效时点门（板行 4119，4110 裁定，实证
        # by940528-sudo/muse-pings#181）：4083 生效前合入、
        # 唯一缺环为机读行者降知悉不落 decide——violations
        # 只剩机读行一环即自动保证 approve 齐、merge-trace
        # 齐且头/approvers 相符、合入者适格、无豁免缺环；
        # 任一其他缺环照旧落 decide（下方路径不变）。
        if violations and merged_epoch < \
                _derive.MACHINE_LINE_AUDIT_EPOCH and all(
                    m.startswith("PR 正文缺有效机读行")
                    for m in violations):
            actions.append(noop( f"verdict 链对账知悉 {ref}："
                f"{pr.get('merged_at')} 合入（合入头 "
                f"{head[:8]}，当前头适格 approver："
                f"{'、'.join(chain['approvers']) or '无'}），"
                "approve 与 merge-trace 齐，唯一缺环为机读行；"
                "机读行判据生效（板行 4083，实现 "
                "by940528-sudo/muse-pings#213 于 "
                "2026-12-18T02:55:46Z 合入）前合入，"
                "不追溯该判据，不落 decide"
                "（板行 4119，板行 4110 裁定，实证 "
                "by940528-sudo/muse-pings#181）"))
            continue
        if not violations:
            continue
        dedup = _merged_verdict_dedup_actions(
            ref, rows, ev.get("archived_rows") or ())
        if dedup:
            actions.extend(dedup)
            continue
        # 当事人全集（板行 4116）：作者、推头者、合入前全部
        # verdict 作者（不限当前头/适格——旧头打回首审同为
        # 当事人）、当前头 approver、merge-trace approvers 与
        # 合入者、同 ref 全部评审行 owner（活板＋归档）。只记
        # 作者与当前头 approver 致旧头首审误认领自裁（板行
        # 4109）。合入后 verdict 已在上方按 merged_at 截断，
        # 不进 parties。
        parties = pr_decide_parties(
            ref, rows, ev.get("archived_rows") or (),
            extra=tuple(
                [fact["author"], fact["head_pusher"]]
                + [v.get("by") for v in verdicts]
                + chain["approvers"]
                + (list(trace["approvers"]) + [trace["merger"]]
                   if trace else [])
                + ([marker["merger"]] if marker
                   and marker.get("merger") else [])))
        evidence = (
            f"{ref} 已于 {pr.get('merged_at')} 合入"
            f"（合入头 {head[:8]}，"
            f"{'大件' if chain['big'] else '一般件'}"
            f"{'：' + chain['big_reason'] if chain['big_reason'] else ''}，"
            f"当前头适格 approver："
            f"{'、'.join(chain['approvers']) or '无'}），"
            "verdict 链对账违规：" + "；".join(violations)
            + "。请非当事人认领裁决（复盘/补机制/残留清理），"
            "出处板行 3554 裁定 by940528-sudo/muse-ops#512 "
            "comment 7738168049"
            + ("；豁免形态出处板行 3673 裁定 "
               "by940528-sudo/muse-trpg#410 "
               "comment 7762132022" if trace
               and trace.get("exempt") else "")
            + ("；直落豁免标记出处板行 6415 裁定 "
               "by940528-sudo/muse-ops#807 "
               "comment 7910390908" if marker else "")
            + "。")
        actions.append(needs_human(
            f"verdict 链对账违规落 decide 行进池：{ref}",
            evidence, "pool", ref, src, kind="decide",
            title=(f"[决断] {ref} 合入 verdict 链对账违规"
                   "（跳审/绕正门），请非当事人裁"),
            meta=teamlib.fmt_meta({
                "parties": ",".join(parties), "no_default": "1",
                "author": fact["author"]})))
        known_srcs.add(src)  # 同轮快照重现同 PR 同头亦零重落
    return actions
