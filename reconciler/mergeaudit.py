#!/usr/bin/env python3
"""reconciler 已合入 PR verdict 链对账：合入头 verdict 链与
merge-trace 痕迹机械核，违规落 decide 进池；superseded/union
被并 PR 经载体 PR 识别降知悉。审查义务判据只认 derive。"""

import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import derive as _derive  # noqa: E402 唯一派生引擎
import selfmerge as _selfmerge  # noqa: E402 自合判据单点
from schema import parse_machine_line, parse_verdict  # noqa: E402
from rules.predicates import _members  # noqa: E402
from rules.mergeboard import (  # noqa: E402
    direct_merge_exempt, trace_approvers_consistent)
from .review import pr_decide_parties  # noqa: E402
from .common import needs_human, noop  # noqa: E402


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


_RED_CONCLUSIONS = ("failure", "timed_out", "cancelled",
                    "action_required", "startup_failure")


def _latest_red_checks(checks):
    """check-runs 同名取最新（id 大者）后红项名集；checks
    非 list（读不到）返回 None 与无红区分。"""
    if not isinstance(checks, list):
        return None
    latest = {}
    for c in checks:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        cur = latest.get(c["name"])
        if cur is None or (c.get("id") or 0) >= (cur.get("id") or 0):
            latest[c["name"]] = c
    return {name for name, c in latest.items()
            if c.get("status") == "completed"
            and c.get("conclusion") in _RED_CONCLUSIONS}


def _merged_red_violations(pr):
    """红灯合入对账（板行 10798，实证 pings#499 antibloat
    红 splice 直合）：合入头 check-runs 红项相对 base 头
    （merge commit 第一父）同名亦红者降存量红不计，其余
    列违规；头 checks 读不到（None）不判不假绿，base 读
    不到时头红全列（fail-closed 同 pr_ready_verdict 口径）。
    返回 (违规文案或空, 存量红名集)。"""
    head_red = _latest_red_checks(pr.get("head_checks"))
    if not head_red:
        return "", set()
    base_red = _latest_red_checks(pr.get("base_checks"))
    stock = head_red & base_red if base_red else set()
    bad = sorted(head_red - stock)
    if not bad:
        return "", stock
    return ("合入头 checks 红灯合入（非存量红："
            + "、".join(bad) + "）"), stock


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
        _sm_valid, sm_gap = _selfmerge.self_merge_trace_valid(trace)
        if trace.get("self_merge"):
            # 自合痕迹：认旧头 approve 链＋等价核痕迹，不按
            # 当前头链判；痕迹缺环/旧链不齐/缺声明帖照落。
            if sm_gap:
                violations.append(sm_gap)
            else:
                old_chain = _selfmerge.old_head_chain(
                    fact, trace["old_head"],
                    trace.get("old_pusher") or "")
                if not old_chain["ok"]:
                    violations += [
                        f"自合旧头链缺环：{m}"
                        for m in old_chain["missing"]]
                if not set(trace["approvers"]) <= set(
                        old_chain["approvers"]):
                    violations.append(
                        "merge-trace 自合 approvers 与旧头链不符")
                gap = _selfmerge.declaration_gap(
                    fact.get("comment_bodies") or [],
                    trace["old_head"], head,
                    trace.get("whitelist") or [])
                if gap:
                    violations.append(f"自合声明缺环：{gap}")
            # 当前头链缺环由自合通道覆盖，不计违规
            violations = [v for v in violations
                          if v not in chain["missing"]]
        elif not trace.get("exempt"):
            merger_chain = _derive.verdict_chain(
                fact, merger=trace["merger"])
            for m in merger_chain["missing"]:
                if m not in violations:
                    violations.append(m)
        if not trace.get("self_merge") and \
                not trace_approvers_consistent(chain, trace):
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


# 载体合入时刻窗：被并 PR 由载体合入触发自动标 merged，
# 载体合入只许在本 PR merged_at 前一日内至其后一小时
# （时刻读回抖动）之间，窗外不认载体关系。
_CARRIER_BEFORE_SEC = 86400
_CARRIER_AFTER_SEC = 3600


def _merged_pr_fact(repo, pr, id_rows):
    """已合入 PR 对账事实构造单点（本 PR 与载体 PR 共用）：
    verdict 只计合入时刻及之前者。返回 (fact, verdicts,
    error)，error 为 incomplete/verdict_time/None。"""
    n = pr.get("number")
    head = pr.get("head_sha") or ""
    merged_epoch = _derive.parse_time(pr.get("merged_at")) or 0
    if pr.get("comments") is None or not head \
            or "changed_files" not in pr \
            or pr.get("merge_commit_message") is None:
        return None, [], "incomplete"
    ref = teamlib.make_ref(repo, n)
    verdicts = []
    for c in pr.get("comments") or []:
        v = parse_verdict(c.get("body") or "")
        if not v:
            continue
        at_epoch = _derive.parse_time(c.get("created_at"))
        if not at_epoch:
            return None, [], "verdict_time"
        if at_epoch > merged_epoch:
            continue
        verdicts.append({"value": v["action"],
            "head_sha": v.get("sha") or "",
            "at": c.get("created_at") or "",
            "by": teamlib.resolve_identity(
                c.get("body") or "", id_rows, pr_ref=ref)})
    fact = {"repo": f"by940528-sudo/{repo}", "number": n,
            "state": "closed", "merged_at": pr.get("merged_at"),
            "head_sha": head,
            "head_pushed_at": pr.get("head_pushed_at") or "",
            "head_pusher": teamlib.resolve_identity(
                pr.get("head_commit_message") or "", id_rows,
                pr_ref=ref),
            "author": teamlib.author_identity(
                pr.get("title") or "", pr.get("body") or ""),
            "title": pr.get("title") or "",
            "body": pr.get("body") or "",
            "changed_files": pr.get("changed_files"),
            "changed_files_truncated":
                bool(pr.get("changed_files_truncated")),
            "machine_line_valid": bool(parse_machine_line(
                pr.get("body") or "",
                _members(id_rows)).get("valid")),
            "comment_bodies": [
                c.get("body") or ""
                for c in pr.get("comments") or []
                if isinstance(c, dict)
                and (_derive.parse_time(c.get("created_at")) or 0)
                <= merged_epoch],
            "verdicts": verdicts}
    return fact, verdicts, None


def _parent_graph(merged):
    """同仓已合入事实的提交父链图：各 PR 头提交与 merge
    commit 的父提交清单（事实面两路同形带回）。"""
    graph = {}
    for pr in merged or []:
        for sha, key in ((pr.get("head_sha"),
                          "head_commit_parents"),
                         (pr.get("merge_commit_sha"),
                          "merge_commit_parents")):
            parents = pr.get(key)
            if sha and isinstance(parents, list):
                graph.setdefault(sha, []).extend(
                    x for x in parents if x)
    return graph


def _head_is_ancestor(head, carrier_head, graph):
    """本头是否为载体头本身或其父链祖先（父链证据缺失
    即不成立，不猜）。"""
    seen, stack = set(), [carrier_head]
    while stack:
        cur = stack.pop()
        if cur == head:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(graph.get(cur) or [])
    return False


def _carrier_audit_info(repo, carrier, merged, id_rows, seen):
    """载体 PR 自身对账是否合规：verdict 链与 merge-trace
    齐且相符，或有效豁免痕迹，或载体本身又被另一载体
    并入（递归，seen 防环）。合规返回证据 dict，否则
    None（调用方 fail-closed 照旧落 decide）。"""
    fact, _verdicts, error = _merged_pr_fact(repo, carrier,
                                             id_rows)
    if error:
        return None
    head = carrier.get("head_sha") or ""
    chain = _derive.verdict_chain(fact)
    if chain["big"] is None:
        return None
    trace = _derive.parse_merge_trace(
        carrier.get("merge_commit_message"))
    ref = teamlib.make_ref(repo, carrier.get("number"))
    exempt_action, exempt_gap, marker_gap, marker = \
        _exempt_audit_action(ref, carrier, fact, chain, trace,
                             head)
    info = {"carrier": carrier, "head": head,
            "merge_commit_sha":
                carrier.get("merge_commit_sha") or "",
            "approvers": list(trace["approvers"]) if trace
                else [],
            "merger": (trace or marker or {}).get("merger")
                or "",
            "exempt": (trace or {}).get("exempt")
                or (marker or {}).get("exempt") or "",
            "via": []}
    if exempt_action:
        return info
    violations = _merged_verdict_violations(
        fact, chain, trace, head, exempt_gap, marker_gap)
    red_gap, _stock = _merged_red_violations(carrier)
    if red_gap:
        violations.append(red_gap)
    if not violations:
        return info
    merged_epoch = _derive.parse_time(
        carrier.get("merged_at")) or 0
    if merged_epoch < _derive.MACHINE_LINE_AUDIT_EPOCH \
            and all(m.startswith("PR 正文缺有效机读行")
                    for m in violations):
        return info
    sub = _superseded_carrier(repo, carrier, merged, id_rows,
                              seen)
    if sub:
        sub = dict(sub)
        sub["via"] = [carrier.get("number")] + sub["via"]
        return sub
    return None


def _superseded_carrier(repo, pr, merged, id_rows, seen=()):
    """superseded/union 被并 PR 的载体识别：仅当机读证据
    齐全才成立——本 PR 的 merge_commit_sha 等于同仓另一
    已合入载体 PR 的头或其 merge commit、本头为载体头
    父链祖先、载体合入时刻在合理窗内、载体自身 verdict
    链与 merge-trace 合规（或有效豁免）。任一缺失或不符
    返回 None，调用方照旧落 decide。"""
    head = pr.get("head_sha") or ""
    merge_sha = pr.get("merge_commit_sha") or ""
    own_epoch = _derive.parse_time(pr.get("merged_at")) or 0
    if not head or not merge_sha or not own_epoch:
        return None
    graph = _parent_graph(merged)
    seen = set(seen) | {pr.get("number")}
    for carrier in merged or []:
        if carrier.get("number") in seen:
            continue
        carrier_head = carrier.get("head_sha") or ""
        carrier_merge = carrier.get("merge_commit_sha") or ""
        if not carrier_head or not carrier_merge:
            continue
        if merge_sha not in (carrier_head, carrier_merge):
            continue
        carrier_epoch = _derive.parse_time(
            carrier.get("merged_at")) or 0
        if not carrier_epoch \
                or carrier_epoch < own_epoch - _CARRIER_BEFORE_SEC \
                or carrier_epoch > own_epoch + _CARRIER_AFTER_SEC:
            continue
        if not _head_is_ancestor(head, carrier_head, graph):
            continue
        info = _carrier_audit_info(repo, carrier, merged,
                                   id_rows, seen)
        if info:
            return info
    return None

def _self_merge_sample_action(repo, n, ref, trace, head):
    """自合抽查动作：机械抽中或带白名单偏差全数抽查时
    落 check 行进池（非自合者认领），否则 None。"""
    if not trace or not trace.get("self_merge"):
        return None
    whitelisted = trace.get("whitelist") or []
    if not _selfmerge.self_merge_sampled(repo, n, whitelisted):
        return None
    why = ("带白名单偏差全数抽查" if whitelisted
           else "机械抽中（sha256 mod 3）")
    return needs_human(
        f"自合抽查落 check 行进池：{ref}",
        f"{ref} 解冲突自合（旧头 "
        f"{(trace.get('old_head') or '')[:8]}，"
        f"approvers {'、'.join(trace['approvers'])}，"
        f"equiv=pass，白名单偏差 "
        f"{'、'.join(whitelisted) or '无'}）{why}，"
        "请非自合者认领抽查等价核复算与冲突处置。",
        "pool", ref,
        _merge_audit_key(
            f"self-merge-sample-{repo}-{n}-{head[:8]}"),
        kind="check",
        title=(f"[抽查] {ref} 解冲突自合等价核复算"
               "（非自合者认领）"),
        meta=teamlib.fmt_meta({
            "parties": trace["merger"], "no_default": "1"}))


def _carrier_noop(repo, ref, pr, head, carrier_info):
    """superseded/union 被并 PR 经载体合入的知悉动作。"""
    carrier = carrier_info["carrier"]
    carrier_ref = teamlib.make_ref(repo, carrier.get("number"))
    via = "".join(
        f"（经载体 {teamlib.make_ref(repo, num)}）"
        for num in carrier_info["via"])
    return noop(
        f"verdict 链对账知悉 {ref}：superseded/union "
        f"被并 PR，内容随载体 {carrier_ref}{via} 合入"
        f"（本头 {head[:8]} 为载体头 "
        f"{carrier_info['head'][:8]} 父链祖先，本 PR "
        f"merge_commit_sha="
        f"{(pr.get('merge_commit_sha') or '')[:8]}，"
        f"载体 merge commit "
        f"{carrier_info['merge_commit_sha'][:8]}，"
        f"approvers："
        f"{'、'.join(carrier_info['approvers']) or '无'}"
        + (f"，exempt={carrier_info['exempt']}"
           if carrier_info["exempt"] else "")
        + f"，合入者 {carrier_info['merger'] or '未知'}）"
        "，载体 verdict 链与 merge-trace 合规，"
        "不落 decide")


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
        fact, verdicts, fact_error = _merged_pr_fact(
            repo, pr, id_rows)
        if fact_error == "incomplete":
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：已合入事实不全"
                "（评论/头/改动文件/merge commit message 读不到，"
                "读不到痕迹与确认无痕迹须区分），本轮不判违规"))
            continue
        if fact_error == "verdict_time":
            actions.append(noop(
                f"verdict 链对账跳过 {ref}：verdict 评论时刻"
                "读不到，无法按 merged_at 截断，本轮不判违规"))
            continue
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
        red_gap, stock_red = _merged_red_violations(pr)
        if exempt_action:
            if red_gap:
                # 豁免带红合入降知悉明示，不落 decide
                # （板行 10798：豁免覆盖 verdict 链，红灯
                # 事实仍留痕供巡查）。
                exempt_action = dict(exempt_action)
                exempt_action["text"] = (
                    exempt_action.get("text") or "") + \
                    f"；带红合入知悉：{red_gap}"
            actions.append(exempt_action)
            continue
        violations = _merged_verdict_violations(
            fact, chain, trace, head, exempt_gap, marker_gap)
        if red_gap:
            violations.append(red_gap)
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
            act = _self_merge_sample_action(
                repo, n, ref, trace, head)
            if act:
                actions.append(act)
                known_srcs.add(src)
            continue
        dedup = _merged_verdict_dedup_actions(
            ref, rows, ev.get("archived_rows") or ())
        if dedup:
            actions.extend(dedup)
            continue
        carrier_info = _superseded_carrier(
            repo, pr, data.get("merged_prs") or [], id_rows)
        if carrier_info:
            actions.append(_carrier_noop(
                repo, ref, pr, head, carrier_info))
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
