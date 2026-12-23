#!/usr/bin/env python3
"""reconciler 租约/清理类（ops#653 ③、ops#655 第16条）：老化/静默/归档/板行回收（reconcile_reap 唯一执行动作）/转交清理，电平触发全量对账。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import boardactivity  # noqa: E402 预期等待判据单点
import teamlib  # noqa: E402
from rules import policy # noqa: E402 阈值单点
from rules.predicates import (  # noqa: E402 判据单点
    jst, _members, _epoch, parse_ask_row, _silence_ask_row, _silence_esc_row, SILENCE_REF, _silence_threshold, TRANSFER_DIR, TRANSFER_KEEP, parse_transfer_name,
)
from rules.lease import lease_verdict  # noqa: E402 租约判读单函数
from .common import (  # noqa: E402
    needs_human, noop,
)



def reconcile_aging(rows, now, stamps=None):
    """老化（收敛稿 §5 第 3 步）：/ask 到期默认生效翻转；
    到期无默认则只置 due_alerted 标记并留行内提示，不自动生效。"""
    actions = []
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["state"] == "done":
            continue
        a = parse_ask_row(r)
        if a is not None:
            if a["defaulted"]:
                continue
            if a["deadline"] and now >= a["deadline"]:
                if a["default"]:
                    veto_until = a["deadline"] + 24 * 3600
                    draft = (f"@{r['owner']} 行 #{r['id']} 的请求已到期未复，默认生效：{a['default']}"
                             f"（原期限至 {jst(a['deadline'])}；bai0 24 小时否决窗至 {jst(veto_until)}）。")
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    meta_r["defaulted"] = "1"
                    upd = {"meta": teamlib.fmt_meta(meta_r)}
                    suffix = ""
                    if a["src"] in _members(rows, stamps) and a["src"] != r["owner"]:
                        upd["owner"] = a["src"]  # 到期默认生效：行转请求人（P1-6）
                        suffix = f"，行转请求人 {a['src']}"
                    actions.append({
                        "kind": "ask-defaulted",
                        "text": (f"行 #{r['id']} /ask 到期翻转：默认「{a['default']}」生效"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过，"
                                 f"bai0 否决窗至 {jst(veto_until)}）{suffix}"),
                        "writes": 1, "draft": draft,
                        "update": {"id": r["id"], "set": upd}})
                    actions.append({
                        "kind": "veto-row",
                        "text": (f"建 24 小时否决行给 bai0：行 #{r['id']} 默认生效"
                                 f"（否决窗至 {jst(veto_until)}，src=ask-{r['id']} 幂等）"),
                        "writes": 1, "draft": None,
                        "row": {"owner": "bai0", "state": "ready",
                                "ref": r["ref"], "kind": "veto",
                                "src": f"ask-{r['id']}",
                                "due": str(veto_until),
                                "title": f"[否决窗] 行 #{r['id']} 默认已生效：{a['default'][:40]}",
                                "meta": teamlib.fmt_meta({"ask_row": str(r["id"])})}})
                else:
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    if meta_r.get("due_alerted") == "1":
                        continue
                    meta_r["due_alerted"] = "1"
                    actions.append({
                        "kind": "ask-due-alert",
                        "text": (f"行 #{r['id']} /ask 到期无默认：不翻转，升级告警"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过）"),
                        "writes": 1,
                        "draft": (f"@by940528-sudo /ask 行 #{r['id']} 已到期且未写"
                                  f"默认值，文员不自动生效，请裁断：{a['request']}"),
                        "update": {"id": r["id"],
                                   "set": {"meta": teamlib.fmt_meta(meta_r)}}})
    return actions


def reconcile_silence(rows, now, stamps):
    """静默检出（收敛稿 §5 第 3 步＋外部评审 P1-1/P1-2/P1-4，ops#198）。

    阈值＝期望间隔＋15 分钟宽限（间隔按用量档位：其余
    15/45 分钟档阈值 30/60 分钟，bai0 45/120 分钟档放宽
    120/150 分钟；判据正本 rules.predicates._silence_threshold，
    用户 2026-12-24 亲令）。戳龄超阈值
    即落问行给当事人走 /ask 升级链（两轮无应答升级落池行，涉事成员除外），不以
    名下有未阻塞活行为前提：无未完行、全行合法等待同样落行，文案
    注明行况——断戳本身即须有人处置，不等用户发现。戳整体缺失 =
    无从核实，本轮跳过只留注记。跨轮抑制：已问未满两轮不重复
    /ask、升级行已建未关闭不重复升级；判据走 kind/meta 列（旧行
    回退标题）。问行/升级行 src 按人分键（clerk-silence-<代号>／
    clerk-silence-esc-<代号>）：reconciler.apply 以 src+kind 判重，全队共用
    一键会把第二人的问行与本人的升级行当重复吞掉。"""
    if not stamps:
        return [noop("静默检出跳过：戳源数据整体缺失（stamps 为空），"
                     "无法核实成员新鲜度，本轮不点名、不建行")]
    live = [r for r in rows if r["state"] != "done"]
    actions = []
    for name in sorted(stamps, key=teamlib.member_sort_key):
        st = stamps[name]
        if st is None:
            continue
        age = now - st["epoch"]
        thr_sec, thr_src = _silence_threshold(st, name)
        if age <= thr_sec:
            continue
        mine = [r for r in live if r["owner"] == name]
        work = [r for r in mine if not r["blocked_by"]
                and not teamlib.is_silence_row(r)]
        if work:
            row_state = ("有未阻塞行 " + "、".join(f"#{r['id']}" for r in work)
                         + " 在办")
        elif mine:
            row_state = "名下行全在合法等待"
        else:
            row_state = "名下无未完行"
        ref = (work[0]["ref"] if work
               else mine[0]["ref"] if mine else SILENCE_REF)
        ask = _silence_ask_row(mine)
        if ask is not None:
            asked_at = _epoch(ask["updated"])
            if now - asked_at >= 2 * policy.SCAN_CYCLE_SEC:
                esc = _silence_esc_row(live, name)
                if esc is not None:
                    actions.append(noop(
                        f"L1 静默已升级：{name} 的升级行 #{esc['id']} 已建"
                        f"（{jst(_epoch(esc['updated']))}）且未关闭，跨轮抑制"
                        f"不重复升级；池内认领者处置前文员不再动作"))
                    continue
                actions.append({
                    "kind": "silence-escalate",
                    "text": (f"L1 升级：{name} 静默 {age // 60} 分钟（{thr_src}），"
                             f"文员 /ask 已两轮（>=60 分钟）无应答 -> 升级行进池"
                             f"（涉事成员 {name} 除外，有量者认领处置）；行况：{row_state}；"
                             f"升级行标题须含「静默升级 {name}」"
                             f"（跨轮去重键：未关闭的同键升级行在板则不再升级）"),
                    "writes": 1,
                    "draft": (f"@by940528-sudo 静默升级：{name} 静默超 {age // 60} 分钟"
                              f"且两轮未应答，已升级落池行；行况：{row_state}。"),
                    "row": {"owner": "pool", "state": "ready",
                            "ref": ref, "kind": "silence",
                            "src": f"clerk-silence-esc-{name}",
                            "title": f"[静默升级] {name} 静默两轮无应答，请池内认领者判读／改派（涉事 {name} 除外）",
                            "meta": teamlib.fmt_meta({"member": name, "esc": "1",
                                                              "exclude": name})}})
                continue
            actions.append(noop(
                f"L1 静默等待：{name} 已于 {jst(asked_at)} 被 /ask（行 #{ask['id']}），"
                f"未满两轮（已问 {(now - asked_at) // 60} 分钟 <60 分钟），"
                f"本轮不重复 /ask；下轮判读 {jst(asked_at + 2 * policy.SCAN_CYCLE_SEC)}"
                f"（届时仍无应答则升级）"))
            continue
        actions.append({
            "kind": "silence-ask",
            "text": (f"L1 静默检出：{name} 戳龄 {age // 60} 分钟（>{thr_src}），"
                     f"{row_state} -> 文员 /ask 本人确认，两轮无应答升级"),
            "writes": 1,
            "draft": (f"@{name} 文员静默检出：你的戳已 {age // 60} 分钟未更新"
                      f"（{thr_src}），{row_state}。请回岗落戳；退避/限流只停从 pool "
                      f"认领新活，不得停跑 team next 落戳，已分配活照常推进。"),
            "row": {"owner": name, "state": "ready", "ref": ref,
                    "kind": "silence", "src": f"clerk-silence-{name}",
                    "title": f"[问] 静默确认：{name} 请回岗落戳",
                    "meta": teamlib.fmt_meta({"member": name})}})
    return actions


def reconcile_archive(rows, now):
    """done 即归档（by940528-sudo/muse-ops#526，板行 3720）：全部
    done 行本轮移 archive 分支 board-archive/，无 24h 门、无攒批等待；候选判据
    单点 teamlib.archive_candidates，执行层整批一次 tree/commit
    并入文员当轮提交。"""
    return [{"kind": "archive-row",
             "text": f"归档行 #{r['id']}（done 即归档，移 archive 分支）",
             "writes": 1, "draft": None, "archive": r["id"]}
            for r in teamlib.archive_candidates(rows)]


def _stamp_epoch(stamps, who):
    st = (stamps or {}).get(who)
    if isinstance(st, dict):
        return st.get("epoch")
    return st


def _stamp_stale(stamps, who, t):
    epoch = _stamp_epoch(stamps, who)
    st = (stamps or {}).get(who)
    raw = st.get("raw") if isinstance(st, dict) else None
    return epoch is None or (t - epoch) > teamlib.stamp_ttl_sec(
        raw, t, member=who)


def _pick_new_owner(rows, stamps, exclude, t):
    """存活戳新鲜者中选最闲的；并列看戳更新鲜、再按代号序。
    全员过期返回 None（原 team.pick_new_owner，ops#655 迁入）。"""
    # bai0 永不入改派候选（出处见 rules.registry）：bai0 名下 ready
    # 行豁免回收，改派落 bai0 即成无回收路径的死行（5455 实证）；
    # 与下方 owner=bai0 豁免同口径，候选面与豁免面成对。
    cands = [c for c in (stamps or {})
             if c not in (exclude, "pool", "bai0")
             and _stamp_epoch(stamps, c) is not None
             and not _stamp_stale(stamps, c, t)]
    if not cands:
        return None
    cands.sort(key=lambda c: (teamlib.load_count(rows, c),
                              t - _stamp_epoch(stamps, c), c))
    return cands[0]


def _reap_terminate_unblock(ctx):
    rows, t, T1 = ctx["rows"], ctx["t"], ctx["T1"]
    emit, chain_active = ctx["emit"], ctx["chain_active"]
    guard_nudge, stamps = ctx["guard_nudge"], ctx["stamps"]
    by_id, archived_ids = ctx["by_id"], ctx["archived_ids"]
    for r in rows:
        by = teamlib.superseded_by_id(r)
        if by is not None and r["state"] != "done":
            emit("superseded-terminate", r,
                 f"行 #{r['id']} 已被 #{by} 取代 → 终结（done，"
                 f"gen {r['gen']}→{r['gen'] + 1}），不再催办／回弹",
                 state="done", lease_until=0, holder="",
                 gen=r["gen"] + 1)
    for r in rows:
        if teamlib.blocked_resolved(r["blocked_by"], by_id,
                                     archived_ids):
            meta_r = teamlib.parse_meta(r.get("meta") or "")
            if r["state"] != "done":
                meta_r["unblocked_at"] = str(t)
            emit("reap-unblock", r,
                 f"行 #{r['id']} 阻塞解除 → ready",
                 blocked_by=[], meta=teamlib.fmt_meta(meta_r))


def _reap_ready_doing(ctx):
    rows, t, T1 = ctx["rows"], ctx["t"], ctx["T1"]
    emit, chain_active = ctx["emit"], ctx["chain_active"]
    guard_nudge, stamps = ctx["guard_nudge"], ctx["stamps"]
    branch_pushed = ctx["branch_pushed"]
    skipped = 0
    for r in rows:
        if teamlib.is_held(r) or \
                boardactivity.expected_wait_active(r, t):
            continue
        # 个人机绑定行存量恢复（出处见 rules.registry）：带
        # personal_owner 标记的 ready 行若 owner 已被误改派给
        # 他人（含 bai0 死行面），机械回原绑定人 gen+1，不看
        # T1/戳——标记即机读事实，恢复不依赖标题。doing 行不
        #  yank（在办者可能正收口，租约过期走下方回绑定人路）。
        _po = teamlib.personal_owner(r)
        if _po and r["state"] == "ready" and r["owner"] != _po:
            emit("personal-restore", r,
                 f"行 #{r['id']} 个人机绑定行 owner {r['owner']} "
                 f"≠ personal_owner {_po} → 回绑定人 "
                 f"（gen {r['gen']}→{r['gen'] + 1}）",
                 owner=_po, gen=r["gen"] + 1, holder="")
            continue
        if (r["state"] == "ready" and not r["blocked_by"]
                and r["owner"] not in ("pool", "bai0")
                and not _po
                and not teamlib.is_check_row(r)):
            if (t - r["updated"]) > T1:
                if _stamp_epoch(stamps, r["owner"]) is None:
                    skipped += 1
                elif _stamp_stale(stamps, r["owner"], t):
                    if chain_active(r["owner"], r["ref"], r["id"]):
                        guard_nudge(
                            r, f"ready 超 T1 且 {r['owner']} 戳过期，"
                            f"但同 ref（{r['ref']}）自派链在推进")
                        continue
                    new = _pick_new_owner(rows, stamps,
                                          r["owner"], t)
                    if new:
                        emit("reap-reassign", r,
                             f"行 #{r['id']} ready 超 T1 且 "
                             f"{r['owner']} 戳过期 → 改派 {new}"
                             f"（gen {r['gen']}→{r['gen'] + 1}）",
                             owner=new, gen=r["gen"] + 1,
                             holder="")
        elif r["state"] == "doing" and r["lease_until"] \
                and r["lease_until"] < t:
            if _stamp_epoch(stamps, r["owner"]) is None:
                if r["owner"] != "pool":
                    skipped += 1
                continue
            branch = r.get("branch") or ""
            pushed = branch_pushed.get(branch) if branch else None
            verdict = lease_verdict(
                r, t, branch_pushed_at=pushed,
                branch_fact_known=branch in branch_pushed,
                by_id=ctx["by_id"],
                archived_ids=ctx["archived_ids"])
            if not verdict["stale"] and not verdict["unknown"]:
                continue
            meta = teamlib.parse_meta(r.get("meta") or "")
            meta.pop("dispatched", None)
            teamlib.clear_progress_meta(meta)
            if verdict["stale"]:
                meta.update({"returned_from": r["owner"],
                             "returned_at": str(t),
                             "stale_lease": "returned"})
                # 个人绑定行租约回收回绑定人、不进 pool（进池
                # 会被他人认领，claim 门另有硬拦兜底）。
                _back = _po or "pool"
                emit("stale-lease-return", r,
                     f"行 #{r['id']} stale-lease（租约过期且分支"
                     f"无新推送）→ 送回 {_back}（原 owner "
                     f"{r['owner']}，gen {r['gen']}→{r['gen'] + 1}，"
                     "meta returned_from 留痕）",
                     owner=_back, state="ready", lease_until=0,
                     holder="", gen=r["gen"] + 1,
                     meta=teamlib.fmt_meta(meta))
            else:
                emit("lease-expired", r,
                     f"行 #{r['id']} doing 租约过期 → ready"
                     f"（owner {r['owner']} 不变，gen "
                     f"{r['gen']}→{r['gen'] + 1}；分支事实 "
                     "unknown 不送池）",
                     state="ready", lease_until=0, holder="",
                     gen=r["gen"] + 1,
                     meta=teamlib.fmt_meta(meta))
    return skipped


def _reap_decide(ctx):
    rows, t, T1 = ctx["rows"], ctx["t"], ctx["T1"]
    emit, chain_active = ctx["emit"], ctx["chain_active"]
    guard_nudge, stamps = ctx["guard_nudge"], ctx["stamps"]
    contract_deciders = ctx["contract_deciders"]
    contract_error_repos = ctx["contract_error_repos"]
    for r in rows:
        if (r.get("kind") != "decide" or r["state"] != "ready"
                or r["owner"] != "pool" or not r.get("due")
                or int(r["due"]) > t):
            continue
        meta_r = teamlib.parse_meta(r.get("meta") or "")
        if meta_r.get("defaulted") == "1":
            continue
        default = meta_r.get("default", "")
        _decider = teamlib.row_decider(r)
        _contract_err = None
        _materialized = False
        if not _decider:
            norm = teamlib.normalize_ref(r.get("ref") or "")
            tgt = teamlib.ref_target(r.get("ref"))
            if tgt is not None:
                repo = tgt[0]
                if contract_deciders is None \
                        or repo in contract_error_repos:
                    _contract_err = (
                        f"合同 decider 核查失败（{norm} "
                        "文员快照面缺失）")
                else:
                    _decider = contract_deciders.get(norm, "")
            if _decider:
                _materialized = meta_r.get("decider") != _decider
                meta_r["decider"] = _decider
                meta_r["no_default"] = "1"
        if (default and meta_r.get("no_default") != "1"
                and not _decider and not _contract_err):
            meta_r["defaulted"] = "1"
            meta_r["defaulted_at"] = str(t)
            meta_r["default_actor"] = "tool"
            emit("decide-default-row", r,
                 f"行 #{r['id']} decide 到期无人认领 -> 默认裁定"
                 f"机械生效「{default}」（done，gen "
                 f"{r['gen']}→{r['gen'] + 1}，meta defaulted 留痕）",
                 state="done", lease_until=0, holder="",
                 gen=r["gen"] + 1, meta=teamlib.fmt_meta(meta_r),
                 keep_updated=True)
        elif meta_r.get("due_alerted") != "1" or _materialized:
            meta_r["due_alerted"] = "1"
            why = (f"decider={_decider} 专属裁定不走默认"
                   if _decider else
                   f"{_contract_err}，不凭缺失翻转默认"
                   if _contract_err else
                   "声明 --no-default（bai0 专属/无先例首例）"
                   if meta_r.get("no_default") == "1"
                   else "未带默认裁定")
            emit("decide-due-alert", r,
                 f"⚠ decide 行 #{r['id']} 已到期且{why} -> "
                 "不走默认，"
                 + (f"等 decider {_decider} 本人认领裁决"
                    if _decider else "行留池等非当事人认领裁决"),
                 meta=teamlib.fmt_meta(meta_r),
                 keep_updated=True)


def _reap_sla(ctx):
    rows, t, T1 = ctx["rows"], ctx["t"], ctx["T1"]
    emit, chain_active = ctx["emit"], ctx["chain_active"]
    guard_nudge, stamps = ctx["guard_nudge"], ctx["stamps"]
    for r in rows:
        if (r["state"] != "ready" or r["blocked_by"]
                or r["owner"] == "pool"
                or not teamlib.is_check_row(r)
                or teamlib.is_held(r)
                or boardactivity.expected_wait_active(r, t)):
            continue
        if (t - r["updated"]) <= 2 * T1:
            continue
        meta_r = teamlib.parse_meta(r.get("meta", ""))
        esc = meta_r.get("check_escalated", "")
        if esc.isdigit() and (t - int(esc)) < 2 * T1:
            continue
        meta_r["check_escalated"] = str(t)
        meta_r.pop("sla_nudged", None)
        emit("check-escalate", r,
             f"⚠ 验收行 #{r['id']} 超时未办（owner {r['owner']}，"
             f"已等 {max(0, (t - r['updated']) // 60)} 分钟）→ "
             "升级提醒：验收是专属职责，不退 pool，请 "
             f"{r['owner']} 处置或交棒",
             meta=teamlib.fmt_meta(meta_r), keep_updated=True)
    for r in rows:
        if (r["state"] != "ready" or r["blocked_by"]
                or r["owner"] in ("pool", "bai0")
                or teamlib.is_personal_row(r)
                or teamlib.is_held(r)
                or boardactivity.expected_wait_active(r, t)):
            continue
        if teamlib.is_check_row(r):
            continue
        if _stamp_epoch(stamps, r["owner"]) is None \
                or _stamp_stale(stamps, r["owner"], t):
            continue
        meta_r = teamlib.parse_meta(r.get("meta", ""))
        nudged = meta_r.get("sla_nudged", "")
        if nudged.isdigit() and (t - int(nudged)) >= 2 * T1:
            if chain_active(r["owner"], r["ref"], r["id"]):
                meta_r["sla_nudged"] = str(t)
                emit("sla-nudge", r,
                     f"行 #{r['id']} ready 超 SLA 且 nudge 后 "
                     f"2×T1 无动作，但同 ref（{r['ref']}）自派链"
                     "在推进 → 只 nudge 不退 pool（ops#203）",
                     meta=teamlib.fmt_meta(meta_r))
                continue
            meta_r.pop("sla_nudged", None)
            emit("sla-return-pool", r,
                 f"行 #{r['id']} ready 超 SLA 且 nudge 后 2×T1 "
                 f"无动作 → 退回 pool（gen {r['gen']}→"
                 f"{r['gen'] + 1}）",
                 owner="pool", gen=r["gen"] + 1, holder="",
                 meta=teamlib.fmt_meta(meta_r))
        elif not nudged and (t - r["updated"]) > 2 * T1:
            meta_r["sla_nudged"] = str(t)
            emit("sla-nudge", r,
                 f"行 #{r['id']} ready 超 SLA（行龄 >2×T1，"
                 f"owner {r['owner']} 戳新鲜未接）→ 已 nudge，"
                 "再 2×T1 无动作退 pool",
                 meta=teamlib.fmt_meta(meta_r))


def reconcile_reap(rows, now, stamps=None, branch_pushed=None,
                   archived_ids=(), contract_deciders=None,
                   contract_error_repos=()):
    """板行回收唯一执行动作（by940528-sudo/muse-ops#655 终稿
    第 16 条）：原成员机 team.reap 全部职责迁 Actions 扫描，
    成员机不再跑回收。判读单函数 rules.lease.lease_verdict；
    本函数只规划 update 动作（电平触发、幂等：回收后行状态
    已变，下轮同判读零动作），执行与 CAS fencing 在
    reconciler.apply（update.expect 核 gen/owner/state，
    并发已换手即跳过不 clobber）。

    规则（沿用原 reap 口径逐条）：
    0) 未终结 superseded_by 行终结兜底；blocked_by 全解清空
       并落 unblocked_at（自由文本门控永不自动解除）。
    1) ready 超 T1 未动且 owner 戳过期 -> 改派新鲜最闲者
       gen+1（候选永不含 bai0，出处见 rules.registry）；个人机
       绑定行（meta personal_owner）不改派、误改派 ready 行
       机械回绑定人；同 ref 自派链推进中只 nudge 不改派
       （chain_active 判据，出处见 rules.registry）；二次读戳
       护栏的事故形态是成员快照旧于 stamps
       分支，Actions 面 stamps 与板面同轮取数、stamps 经
       fetch 现读，不再另设二次读）。owner=bai0 ready 点名
       行、验收行豁免改派；owner 无戳条目（未迁移）永不
       回收、只计跳过数出声。
    2) doing 租约判读（lease_verdict）：推送续期/派单保护
       零写保行；双条件 stale 送回 pool＋returned_from
       留痕（定版默认开，无开关面）；分支事实 unknown 只
       回 ready owner 不变。/hold 行不回收。
    3) decide 池行到期默认机械生效/专属不走默认只标
       due_alerted（合同 decider 回退走文员快照面
       contract_deciders，快照缺失仓 fail-safe 不翻转）。
    4) ready SLA：验收行超时升级提醒不退 pool；普通行
       nudge 后再满 2×T1 退 pool（链推进中只续 nudge）。
    stamps 为 {代号: epoch} 或 {代号: {epoch,...}}；
    branch_pushed 为 {分支: 头时刻}（值 None＝确知无此分支，
    不在面内记 unknown）。
    """
    t = now
    T1 = policy.T1_SEC
    rows = [dict(r) for r in rows]
    by_id = {r["id"]: r for r in rows}
    branch_pushed = branch_pushed or {}
    actions = []

    def emit(kind, r, text, keep_updated=False, **changes):
        expect = {"gen": r["gen"], "owner": r["owner"],
                  "state": r["state"]}
        for k, v in changes.items():
            r[k] = v
        if not keep_updated:
            r["updated"] = t
        upd = {"id": r["id"], "expect": expect,
               "set": dict(changes)}
        if keep_updated:
            upd["keep_updated"] = True
        actions.append({"kind": kind, "text": text, "writes": 1,
                        "draft": None, "update": upd})

    def chain_active(owner, ref, self_id):
        if not ref:
            return False
        for r2 in rows:
            if (r2["id"] == self_id or r2["owner"] != owner
                    or r2["ref"] != ref):
                continue
            if r2["state"] == "doing":
                return True
            if r2["state"] == "done" and (t - r2["updated"]) <= T1:
                return True
        return False

    def guard_nudge(r, why):
        meta_r = teamlib.parse_meta(r.get("meta", ""))
        nudged = meta_r.get("sla_nudged", "")
        if nudged.isdigit() and (t - int(nudged)) < T1:
            return
        meta_r["sla_nudged"] = str(t)
        emit("reap-nudge", r,
             f"行 #{r['id']} {why} → 只 nudge 不改派（ops#203）",
             meta=teamlib.fmt_meta(meta_r))

    ctx = {"rows": rows, "by_id": by_id, "t": t, "T1": T1,
           "emit": emit, "chain_active": chain_active,
           "guard_nudge": guard_nudge, "stamps": stamps,
           "branch_pushed": branch_pushed,
           "archived_ids": archived_ids,
           "contract_deciders": contract_deciders,
           "contract_error_repos": contract_error_repos}
    _reap_terminate_unblock(ctx)
    skipped = _reap_ready_doing(ctx)
    _reap_decide(ctx)
    _reap_sla(ctx)
    if skipped:
        actions.append(noop(
            f"跳过未迁移 owner 行 {skipped}"
            "（原主从未落戳，回收护栏不碰）"))
    return actions


def reconcile_transfer_cleanup(files, now):
    """transfer/ 过期清理（ops#87）：files 为 [{name, sha}] 或文件名列表，
    None 表示清单未取到（计划层跳过并出声，不当空目录；入口层
    main() 在 transfer_files 为 None 时回退读本地 transfer/ 目录
    清单、删除 sha 由 tree 快照补，故 gh 清单取失败实际走本地回退
    而非跳过——本地 checkout 即仓内现状，sha 校验兜底）。过期（放置时刻
    +48h <= now）-> transfer-expired 删除动作（reconciler.apply 走 Contents API
    DELETE 带 sha，提交信息留痕）；README 与未过期不动；命名不合规或
    时间戳在未来 1 小时以上 -> 不删、needs-human 真建行请处置
    （ops#94：带 row 载荷投递，owner 取可解析的放置者、解析不出
    落 pool，src 带文件名去重，同文件未 done 行在板不重建；无对应
    单据 ref 为空，与 emit 非法 owner 行同口径），直到放文件的人
    改名或自删后关行。"""
    if files is None:
        return [noop("transfer 清理跳过：暂存区文件清单未取到"
                     "（transfer_files 缺失），本轮不判过期")]
    actions = []
    for f in files:
        name = f.get("name") if isinstance(f, dict) else f
        sha = f.get("sha") if isinstance(f, dict) else None
        if not name or name in TRANSFER_KEEP:
            continue
        info = parse_transfer_name(name)
        if info is None or info["placed"] > now + 3600:
            why = ("命名不合规" if info is None
                   else f"时间戳 {jst(info['placed'])} 在未来")
            actions.append(needs_human(
                f"transfer/{name} {why}，文员不删；"
                f"请放文件的人按 transfer/README.md 命名改名或自删",
                f"transfer/{name} {why}，文员不会自动清理。"
                f"合规命名：<from>-to-<to>-<YYYYMMDDHHMM JST>"
                f"-<slug>.<ext>，48 小时过期即删。"
                f"改名或自删后关本行。",
                info["from"] if info else "pool", "",
                f"needs-human:transfer:"
                f"{'future' if info else 'badname'}:{name}",
                title=f"[问] transfer/{name} {why}，请改名或自删"))
            continue
        expires = info["placed"] + policy.TRANSFER_TTL_SEC
        if now >= expires:
            actions.append({
                "kind": "transfer-expired",
                "text": (f"清 transfer/{name}（{info['from']}->{info['to']}，"
                         f"放置 {jst(info['placed'])}，48 小时已过期于 "
                         f"{jst(expires)}，过期即删不留档）"),
                "writes": 1, "draft": None,
                "delete_file": {"path": f"{TRANSFER_DIR}/{name}",
                                "sha": sha}})
    return actions
