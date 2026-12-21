#!/usr/bin/env python3
"""关单判据与动作规划单点（工具重构二轮终稿第 15 条；
出处见 rules.registry）。

原四套入口——文员 close_when 自动关单/B 级提议、板行全终结直关、
/close 斜杠命令、derive 待关判读——并为本文件一个函数
close_rule：输入事实＋板面＋合同，输出关单动作＋证据。旧入口
同批删除、不留兼容层；调用方只做输入组装（快照->事实面、命令
文本解析、合同解析）与执行（reconciler.apply 投递、义务去抖、claim 硬拒
文案），判读不在调用方另写一份。

待关判据原样保留现行口径：实质
板行（活板＋归档）至少一行且全部终结，且无未合显式关联 PR，
才算待关；常驻/总单/档案形态与常设锚点豁免。面板（world
pending_close 字段）、文员直关、work 派生抑制、claim 硬拒共用
同一份 verdicts 推导，不许两边各算。

纯函数零 IO。close_when 谓词求值不在本文件重写：调用方注入
evaluate(preds, ctx) -> (ok, unknown, detail)（正本
derive.eval_all，gate_pr_evidence 由注入方按原调用口径带上）；
合同带 close_when 而未注入 evaluate 时响亮抛错，不静默跳过。
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import teamlib  # noqa: E402 判据层同层单点（ref/meta/行形态）
from schema import parse_time  # noqa: E402 事实层单点（时刻解析）

REJECT_RATE_LIMIT = 0.30     # B 级驳回率超 30% 降 C
REJECT_MIN_SAMPLE = 10       # 样本 ≥10 才判降级
RULE_LINKED_MERGED_PR = "linked-merged-pr"

# 关单关联判读（PR↔单显式关联、实质行、事实面索引）：
# 待关判据/B 级提议/直关共用同一关联口径，不各写一份。
_REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
_CLOSES_RE = re.compile(r"\b(?:closes|fixes|resolves)\s+"
                        r"(?:([\w.-]+/[\w.-]+)#(\d+)|#(\d+))", re.I)
_ASSOC_RE = re.compile(r"^关联\s*[:：]\s*([\w.-]+/[\w.-]+)#(\d+)\s*$", re.M)
# 机读行代次声明：首部「代次：板行 N」经板行 ref 派生交付单
# （跨仓 PR 无「关联：」行时靠此）；只认首部区、板上查得到的行。
_ROW_DECL_RE = re.compile(r"代次\s*[:：]\s*板行\s*(\d+)")


def _index(facts):
    """事实面索引：prs/issues 按 (repo 全称, number) 建表。"""
    facts = facts or {}
    prs = {(p.get("repo"), p.get("number")): p for p in facts.get("prs") or []}
    issues = {(i.get("repo"), i.get("number")): i
              for i in facts.get("issues") or []}
    return prs, issues


def _issue_of(issues, ref):
    m = _REF.match(str(ref or ""))
    return issues.get((m.group(1), int(m.group(2)))) if m else None


def _pr_linked_issues(pr, rows=None):
    """PR 显式关联的工单 ref 集：Closes/Fixes/Resolves、模板
    「关联：owner/repo#N」整行、首部锚定「单：」声明（解析单点
    teamlib.parse_head_single_declaration），及机读行「代次：
    板行 N」经 rows 查得的行 ref。顺带提及不算关联。"""
    text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
    out = set()
    for repo, num, short in _CLOSES_RE.findall(text):
        if repo:
            out.add(f"{repo}#{num}")
        elif pr.get("repo"):
            out.add(f"{pr['repo']}#{short}")
    for repo, num in _ASSOC_RE.findall(text):
        out.add(f"{repo}#{num}")
    decl = teamlib.parse_head_single_declaration(pr.get("body"))
    if decl:
        repo, num = decl
        if repo:
            out.add(f"{repo}#{num}")
        elif pr.get("repo"):
            pr_repo = str(pr["repo"])
            if "/" not in pr_repo:
                full = teamlib.repo_full_name(pr_repo)
                if full:
                    pr_repo = f"{teamlib.ACCOUNT_LOGIN}/{full}"
            out.add(f"{pr_repo}#{num}")
    if rows:
        by_id = {r.get("id"): r for r in rows}
        for _ln, line in teamlib.head_decl_lines(pr.get("body"), limit=6):
            if line.startswith(">"):
                continue
            m = _ROW_DECL_RE.search(line)
            if not m:
                continue
            row = by_id.get(int(m.group(1))) or {}
            parsed = teamlib.parse_ref(row.get("ref") or "")
            full = teamlib.repo_full_name(parsed[0]) if parsed else None
            if not full:
                continue
            ref = f"{teamlib.ACCOUNT_LOGIN}/{full}#{parsed[1]}"
            if ref != f"{pr.get('repo')}#{pr.get('number')}":
                out.add(ref)
            break
    return out


def _substantive(row):
    """行是否计入待关判读的实质行集：巡查机制行、文员静默行永不
    计；文员自建待判行（b-proposal 提议行、无板行检出行、origin
    检查行）未认领（ready/done）不计——否则自家 check 行挡死
    待关或冒充实质行触发；已认领（doing）计入且其未终结态挡
    待关，留认领者收口。"""
    row = row or {}
    if teamlib.is_patrol_row(row) or teamlib.is_silence_row(row):
        return False
    src = row.get("src") or ""
    if (teamlib.is_b_proposal_row(row)
            or teamlib.is_norow_check_row(row)
            or src.startswith("origin-check:")):
        return row.get("state") == "doing"
    return True

def _noop(text):
    return {"kind": "noop", "text": text, "writes": 0, "draft": None}
def _open_linked_prs(prs, issue_ref, rows=None):
    """显式关联 issue_ref 且未终结（open 未合入）的 PR 短 ref
    列表。关单 PR 维度单点：有关联 PR 未终结不直关，调用方呈现
    本列表为缺环；关联口径只认 _pr_linked_issues 显式声明，
    顺带提及不挡。已合入/已关闭 PR 不在列表。"""
    want = teamlib.normalize_ref_key(issue_ref)
    out = []
    for pr in prs or []:
        if pr.get("state") != "open" or pr.get("merged_at"):
            continue
        if any(teamlib.normalize_ref_key(r) == want
               for r in _pr_linked_issues(pr, rows)):
            repo = str(pr.get("repo") or "").split("/")[-1]
            out.append(teamlib.make_ref(repo, pr.get("number"))
                       if repo and pr.get("number") is not None
                       else f"#{pr.get('number')}")
    return sorted(set(out))


def _verdicts(facts, board, archived_rows):
    """待关判据推导：返回 {全称 ref: {ref, pending_close,
    row_ids, linked_prs, open_linked_prs}}，只含实质行全终结的
    open 单（行未全终结/无实质行不入表）；pending_close=False
    即被未合关联 PR 挡住。事实面不全时调用方须先挡，本函数只
    判读已给事实。"""
    prs, issues = _index(facts)
    rows_by_ref = {}
    seen_ids = set()
    for r in list(board or ()) + list(archived_rows or ()):
        if r.get("id") in seen_ids:
            continue  # 活板与归档同 id 只计一次（归档迁移竞态）
        seen_ids.add(r.get("id"))
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref and _substantive(r):
            rows_by_ref.setdefault(ref, []).append(r)
    linked_by_issue = {}
    for (repo, num), pr in sorted(
            prs.items(),
            key=lambda kv: (str(kv[0][0]), kv[0][1] or 0)):
        for ref in _pr_linked_issues({**pr, "repo": repo},
                list(board or ()) + list(archived_rows or ())):
            linked_by_issue.setdefault(ref, []).append(
                {**pr, "repo": repo, "number": num})
    out = {}
    for (repo, num), issue in sorted(
            issues.items(),
            key=lambda kv: (str(kv[0][0]), kv[0][1] or 0)):
        if issue.get("state") != "open":
            continue
        if teamlib.is_standing_title(issue.get("title") or ""):
            continue
        if teamlib.is_standing_anchor(issue.get("body") or ""):
            continue
        ref = f"{repo}#{num}"
        issue_rows = sorted(
            rows_by_ref.get(teamlib.normalize_ref(ref)) or (),
            key=lambda r: r.get("id") or 0)
        if not issue_rows or any(
                not teamlib.dependency_terminal(r)
                for r in issue_rows):
            continue
        linked = linked_by_issue.get(ref) or []
        open_linked = [f"{p['repo']}#{p['number']}" for p in linked
                       if p.get("state") == "open"
                       and not p.get("merged_at")]
        out[ref] = {
            "ref": ref,
            "pending_close": not open_linked,
            "row_ids": [r.get("id") for r in issue_rows],
            "linked_prs": [f"{p['repo']}#{p['number']}"
                           for p in linked],
            "open_linked_prs": open_linked,
        }
    return out


def _work_block(facts, board, archived_rows, ref, verdicts):
    """工单 work 派生/认领的已关/待关阻断：目标单 state=closed，
    或待关成立时返回 {kind: closed|pending_close, ref, row_ids,
    open_linked_prs}，否则 None。单据事实缺席返回 None——缺失
    不冒充阻断，现查失败的 fail-closed 由调用方处置。"""
    _prs, issues = _index(facts)
    issue = _issue_of(issues, ref)
    if issue is None:
        return None
    verdict = verdicts.get(ref) or {}
    row_ids = verdict.get("row_ids") or []
    if issue.get("state") == "closed":
        if not row_ids:
            # 已关单不在 verdicts 表内（只收 open 单）：终结实质
            # 行号作证据回明，同实质行判读，不另造口径。
            want = teamlib.normalize_ref(ref)
            seen = set()
            for r in list(board or ()) + list(archived_rows or ()):
                if r.get("id") in seen:
                    continue
                seen.add(r.get("id"))
                if teamlib.normalize_ref(r.get("ref") or "") == want \
                        and _substantive(r) \
                        and teamlib.dependency_terminal(r):
                    row_ids.append(r.get("id"))
            row_ids.sort(key=lambda i: i or 0)
        return {"kind": "closed", "ref": ref, "row_ids": row_ids,
                "open_linked_prs": verdict.get("open_linked_prs")
                or []}
    if verdict.get("pending_close"):
        return {"kind": "pending_close", "ref": ref,
                "row_ids": row_ids,
                "open_linked_prs": verdict.get("open_linked_prs")
                or []}
    return None


def contract_version(contract):
    """合同版本：机读头原文哈希（解析时带 version）优先，无原文
    时以 close_when/needs 规范化内容哈希——条件变更即新版本，
    回执标记引用版本号。"""
    v = (contract or {}).get("version")
    if v:
        return str(v)
    core = {"close_when": list((contract or {}).get("close_when")
                               or []),
            "needs": list((contract or {}).get("needs") or [])}
    return hashlib.sha256(json.dumps(
        core, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:12]


def _receipt(ref, contract, detail):
    """A 级关单逐项回执：谓词逐项取值、合同版本、事实链接。"""
    return {"ref": ref,
            "contract_version": contract_version(contract),
            "predicates": [{"pred": d["pred"], "value": d["value"],
                            "reason": d.get("reason", ""),
                            "link": d.get("link", "")}
                           for d in detail]}


def _receipt_body(receipt):
    """关单回执评论正文＋幂等 key（key 含合同版本＋证据摘要，
    条件/证据变即新标记）。"""
    lines = []
    for p in receipt["predicates"]:
        val = {True: "true", False: "false", None: "unknown"}[
            p["value"]]
        line = f"- `{p['pred']}` = {val}"
        if p.get("reason"):
            line += f"（{p['reason']}）"
        if p.get("link"):
            line += f" {p['link']}"
        lines.append(line)
    ev = hashlib.sha256(json.dumps(
        receipt["predicates"], ensure_ascii=False,
        sort_keys=True).encode()).hexdigest()[:12]
    key = f"close-when-receipt:{receipt['contract_version']}:{ev}"
    head = "[文员] 自动关单：close_when 证据全真，当轮关单，逐项回执："
    return (f"{head}\n" + "\n".join(lines)
            + f"\n合同版本 `{receipt['contract_version']}`。"
            + f"\n<!-- clerk:{key} -->"), key


def _proposal_stats(records):
    """B 级提议反馈记录 -> {rule: {proposed, accepted, rejected,
    pending, sample, reject_rate, demoted}}。驳回率＝驳回/
    (采纳+驳回)，样本为已决数；超阈值（>30% 且样本≥10）
    demoted=True（自动降 C）。"""
    out = {}
    for r in records or []:
        rule = r.get("rule") or ""
        st = out.setdefault(rule, {"proposed": 0, "accepted": 0,
                                   "rejected": 0, "pending": 0})
        st["proposed"] += 1
        outcome = r.get("outcome")
        if outcome in ("accept", "reject"):
            st[outcome + "ed"] += 1
        else:
            st["pending"] += 1
    for st in out.values():
        st["sample"] = st["accepted"] + st["rejected"]
        st["reject_rate"] = (st["rejected"] / st["sample"]
                             if st["sample"] else None)
        st["demoted"] = bool(st["sample"] >= REJECT_MIN_SAMPLE
                             and st["reject_rate"] is not None
                             and st["reject_rate"]
                             > REJECT_RATE_LIMIT)
    return out


def _proposals(facts, contracts, board, records, archived_rows=()):
    """无合同旧单 B 级提议：开放单无 close_when、显式关联 PR 已
    合入其目标分支、无活板行覆盖 -> 提议关单（不自动关）。规则
    已降 C 时不提议、只在 stats 里留数。返回 (proposals, stats)。
    PR 证据时间门：只认单子创建后新建的 PR 作提议证据，旧 PR
    引用（背景/先例）不生提议；时刻缺失不采信。"""
    prs, issues = _index(facts)
    stats = _proposal_stats(records)
    contracted = {teamlib.normalize_ref(
                      f"{c.get('repo')}#{c.get('number')}")
                  for c in contracts or [] if c.get("close_when")}
    live_refs = set()
    for r in board or []:
        # 文员 B 级提议行是提议本身的待判行，不算活行覆盖；
        # 无板行检出行未认领（ready）同理，已认领照常挡。
        if teamlib.is_b_proposal_row(r):
            continue
        if r.get("state") == "ready" and \
                teamlib.is_norow_check_row(r):
            continue
        if r.get("state") in ("ready", "doing", "open", "claimed"):
            for v in (r.get("ref"), r.get("wo")):
                if v:
                    live_refs.add(teamlib.normalize_ref(str(v)))
    merged_by_issue = {}
    for (repo, num), pr in sorted(
            prs.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if not pr.get("merged_at"):
            continue
        for ref in _pr_linked_issues({**pr, "repo": repo},
                list(board or ()) + list(archived_rows or ())):
            merged_by_issue.setdefault(ref, []).append(
                {"repo": repo, "number": num,
                 "base_ref": pr.get("base_ref"),
                 "created_at": pr.get("created_at"),
                 "merged_at": pr.get("merged_at"),
                 "link": pr.get("url") or _fact_link(
                     "pr", f"{repo}#{num}")})
    proposals = []
    if (stats.get(RULE_LINKED_MERGED_PR) or {}).get("demoted"):
        return proposals, stats
    for (repo, num), issue in sorted(
            issues.items(), key=lambda kv: (str(kv[0][0]),
                                            kv[0][1])):
        ref = f"{repo}#{num}"
        if issue.get("state") != "open" \
                or teamlib.normalize_ref(ref) in contracted:
            continue
        if teamlib.normalize_ref(ref) in live_refs:
            continue
        linked = []
        for p in merged_by_issue.get(ref) or []:
            pr_t = parse_time(p.get("created_at"))
            issue_t = parse_time(issue.get("created_at"))
            if pr_t is not None and issue_t is not None \
                    and pr_t > issue_t:
                linked.append(p)
        if not linked:
            continue
        pr = max(linked, key=lambda p: parse_time(p["merged_at"])
                 or 0)
        proposals.append({
            "rule": RULE_LINKED_MERGED_PR, "ref": ref,
            "evidence": (f"显式关联 PR {pr['repo']}#{pr['number']} "
                         f"已合入 {pr['base_ref'] or '目标分支'}"
                         f"（{pr['merged_at']}），本单无 close_when "
                         "合同"),
            "link": pr["link"], "command": "/close"})
    return proposals, stats


def _fact_link(kind, ref):
    m = _REF.match(str(ref or ""))
    if not m:
        return ""
    return (f"https://github.com/{m.group(1)}/"
            f"{'pull' if kind == 'pr' else 'issues'}/{m.group(2)}")


def _latest_rejection(records, number, rule):
    """同单同规则最近一次驳回决断 record（无则 None）。

    records 按评论序产出（rules.scans._proposal_records），同单
    同规则取最后一条 outcome=reject：重提议 pending 期间最近
    驳回仍是武装它的那次，key 恒定不重复催；重提议再被
    /hold 后最近驳回换代，恰再武装一次。"""
    latest = None
    for rec in records or []:
        if rec.get("number") == number \
                and rec.get("rule") == rule \
                and rec.get("outcome") == "reject":
            latest = rec
    return latest


def _rejection_identity(rec):
    """驳回决断的稳定身份：决断评论 id 优先，次 url；两者皆
    缺（事实面降级）退提议 key＋署名——提议 key 每代不同，
    仍保证每次驳回恰换一次 key，不因身份缺失永久吞没。"""
    if rec.get("verdict_id") is not None:
        return f"comment:{rec['verdict_id']}"
    if rec.get("verdict_url"):
        return f"url:{rec['verdict_url']}"
    return (f"proposal:{rec.get('proposal_key') or ''}"
            f":{rec.get('signer') or ''}")


def _proposal_body(proposal, rejection=None):
    """B 级提议评论正文＋幂等 key：采纳回署名 /close（或直接
    关单），驳回回署名 /hold <原因>；反馈计入驳回率。

    去重键材料：无驳回记录时只含证据（与存量 key 一致，存量
    去重不破）；有最近驳回决断时并入该决断身份
    （by940528-sudo/muse-ops#798 关单复盘、板行 6328）——
    /hold 后同证据 key 换代，条件再成立时恰重提议一次，
    pending 期间 key 恒定不重复催，再次 /hold 再换代。"""
    if rejection is None:
        material = proposal["evidence"]
        rearm = ""
    else:
        material = json.dumps(
            [proposal["evidence"], _rejection_identity(rejection)],
            ensure_ascii=False)
        rearm = ("此前同证据提议已被 /hold 驳回"
                 + (f"（{rejection['verdict_url']}）"
                    if rejection.get("verdict_url") else "")
                 + "，提议条件再成立，重提议判读。\n")
    key = (f"b-proposal:{proposal['rule']}:"
           + hashlib.sha256(material.encode()).hexdigest()[:12])
    body = (f"[文员] B 级提议关单（规则 `{proposal['rule']}`）："
            f"{proposal['evidence']}。{proposal.get('link') or ''}\n"
            f"{rearm}"
            "采纳：回 `[代号] /close` 或直接关单；"
            "驳回：回 `[代号] /hold <原因>`。"
            "采纳/驳回计入本规则驳回率，超 30%（样本≥10）自动降 C。"
            f"\n<!-- clerk:{key} -->")
    return body, key


def _command_actions(command, board, now):
    """/close [理由]：销署名者本线程行；无他人未 done 行时关单。
    command 为调用方解析好的命令事实 {repo, number, is_pr,
    signer, reason, ref, src_key, seen}（文本解析在 facts/
    rules.predicates 单点）。关单动作与行销账分两写：行先 done
    （close_src 同批落痕），关单 PATCH 后置；关单失败时下轮重扫
    见 close_src 且无未 done 行，只重发关单动作（回执评论带幂等
    标记不重复发），不重复销行。"""
    reason = command.get("reason") or ""
    n = command["number"]
    if command.get("is_pr"):
        return [_noop(f"/close 只在工单线程有效（#{n} 是 PR），"
                      "PR 合入/关闭走审查链，不执行")]
    signer = command.get("signer")
    if not signer:
        return [_noop(f"/close 未署名 [代号]/Agent: 机读行，身份"
                      f"缺失，不关单（#{n}）")]
    ref = command["ref"]
    rows = list(board or ())
    live = [r for r in rows if r["ref"] == ref
            and r["state"] != "done"]
    mine = [r for r in live if r["owner"] == signer]
    others = [r for r in live if r["owner"] != signer]
    src_key = command.get("src_key")
    seen = bool(command.get("seen"))
    if seen and mine:
        return [_noop(f"/close 来源评论已执行过（meta.close_src="
                      f"{src_key}），新行不凭旧命令销账")]
    if not mine and not seen:
        return [_noop(f"本线程无 {signer} 未 done 的行，/close 无行"
                      f"可销、不代关（#{n}）")]
    actions = []
    for row in sorted(mine, key=lambda r: r["id"]):
        meta = teamlib.parse_meta(row.get("meta", ""))
        for k in ("hold", "hold_by", "hold_at", "hold_ref",
                  "expected_wait_until",
                  "expected_wait_evidence"):
            meta.pop(k, None)
        meta["close_by"] = signer
        meta["close_at"] = str(now)
        # 销行 meta 必记理由：未附理由也落明示缺省，不留无理由销账。
        meta["close_reason"] = reason or "（/close 未附理由）"
        if src_key:
            srcs = [t.strip() for t in
                    (meta.get("close_src") or "").split(",")
                    if t.strip()]
            meta["close_src"] = ",".join((srcs + [src_key])[-20:])
        actions.append({
            "kind": "close-row",
            "text": f"行 #{row['id']} /close 销账 done（{signer}"
                    f"{'：' + reason if reason else ''}）",
            "writes": 1,
            "draft": f"@{signer} 已销行 #{row['id']}（/close）。",
            "update": {"id": row["id"],
                       "set": {"state": "done", "lease_until": 0,
                               "holder": "",
                               "meta": teamlib.fmt_meta(meta)}}})
    if others:
        ids = "、".join(f"行 {r['id']}（{r['owner']}）"
                        for r in others)
        actions.append(_noop(
            f"/close 已销 {signer} 的行，本单仍有未 done 行 {ids}，"
            f"等其行主各自 /close 后最后一手关单（#{n}）"))
        return actions
    done_ids = "、".join(str(r["id"])
                         for r in sorted(mine,
                                         key=lambda r: r["id"]))
    body = (f"[clerk] /close 回执：{signer} 已销本单板行"
            f"{(' ' + done_ids) if done_ids else ''}"
            f"{'，理由：' + reason if reason else ''}，"
            "本单无未 done 行，文员关单。")
    actions.append({
        "kind": "close-issue",
        "text": f"关单 #{n}（/close，{signer}）",
        "writes": 1, "draft": None,
        "close_issue": {"repo": command["repo"], "number": n},
        "comment": {"repo": command["repo"], "number": n,
                    "key": f"slash-close-{command['repo']}-{n}-"
                           f"{src_key or 'nosrc'}",
                    "body": body}})
    return actions


def _scan_actions(scan, facts, board, contracts, contract_close,
                  proposals, stats, verdicts, planned,
                  archived_rows):
    """文员定时扫描的关单动作：close_when A 级自动关单＋无合同
    旧单 B 级提议回路＋板行全终结直关，同函数内按原序产出，
    直关抑制同轮 B 级提议、斜杠 /close 已办的同轮去重。

    scan 为调用方组装的快照事实 {owner, ops_repo, ops_ok,
    board_done_ok, ops_open_numbers, closed_numbers,
    open_truncated, comments_map, records, board_done_issues}：
    ops_ok=False（工单正本仓快照缺失/error）时 A/B 段不判；
    board_done_ok=False（任一仓快照 error 或 open 列表不完整，
    PR 一维未知）时直关段不判——读不到不当无 PR。planned 为本
    轮先行计划动作（斜杠扫描等）：同单已计划关单不重复、本轮
    新落实质行的单本轮不直关、/close 已销行/关单的提议收口
    不重复。"""
    owner = scan["owner"]
    ops_repo = scan["ops_repo"]
    rows = list(board or ())
    actions = []
    if scan.get("ops_ok"):
        actions += _close_when_actions(
            scan, facts, rows, contracts, contract_close,
            proposals, stats)
    if scan.get("board_done_ok"):
        actions += _board_done_actions(
            scan, facts, rows, verdicts,
            list(planned or ()) + actions, archived_rows)
    # 直关抑制提议：本轮被直关的单，其 B 级提议动作一律抑制
    # （识别即关、不落池行；存量提议行下轮自收口 done）。
    direct_closed_refs = {
        teamlib.make_ref(a["close_issue"]["repo"],
                         a["close_issue"]["number"])
        for a in actions
        if a.get("kind") == "close-issue" and a.get("close_issue")
        and str((a.get("comment") or {}).get("key") or "")
        .startswith("board-done-close-")}
    if direct_closed_refs:
        rows_by_id = {r.get("id"): r for r in rows}

        def _proposal_ref(a):
            comment = a.get("comment") or {}
            if comment.get("repo") and comment.get("number"):
                return teamlib.make_ref(comment["repo"],
                                        comment["number"])
            new_row = a.get("row") or {}
            if new_row.get("ref"):
                return teamlib.normalize_ref(new_row["ref"])
            target = rows_by_id.get((a.get("update") or {})
                                    .get("id"))
            if target:
                return teamlib.normalize_ref(target.get("ref")
                                             or "")
            return None

        actions = [a for a in actions if not (
            a.get("kind") in ("b-proposal", "b-proposal-row",
                              "b-proposal-row-note")
            and _proposal_ref(a) in direct_closed_refs)]
    # 同轮去重：认领者 /close 时斜杠路径已销提议行＋关单，B 级
    # 采纳/自收口不重复发关单与 row-done。
    slash_closed = {(a.get("close_issue") or {}).get("number")
                    for a in planned or ()
                    if str((a.get("comment") or {}).get("key")
                           or "").startswith("slash-close-")}
    slash_done = {(a.get("update") or {}).get("id")
                  for a in planned or ()
                  if ((a.get("update") or {}).get("set") or {})
                  .get("state") == "done"}
    actions = [a for a in actions if not (
        (a.get("kind") == "row-done" and a.get("done") in slash_done)
        or (str((a.get("comment") or {}).get("key") or "")
            .startswith("b-proposal-accept-")
            and (a.get("close_issue") or {}).get("number")
            in slash_closed))]
    return actions


class _ProposalSync:
    """B 级提议行同步状态：落行／去重留痕／自收口／存量回填。
    同单恰一活提议行；提议评论与提议行同动作双写（先落行后
    发帖、失败不留半截）。"""

    def __init__(self, scan, rows, stats, actions):
        self.owner = scan["owner"]
        self.ops_repo = scan["ops_repo"]
        self.comments_map = scan.get("comments_map") or {}
        self.records = scan.get("records") or []
        self.stats = stats
        self.actions = actions
        self.open_numbers = set(scan.get("ops_open_numbers") or [])
        self.closed_numbers = set(scan.get("closed_numbers") or [])
        # open 列表截断时「不在 open」不作已关证据（宁可留行下轮再判）
        self.open_truncated = bool(scan.get("open_truncated"))
        self.prop_rows = {}
        for r in rows:
            if teamlib.is_b_proposal_row(r) \
                    and r.get("state") in ("ready", "doing"):
                n = _src_issue_number(r.get("src"), "b-proposal-")
                if n is not None:
                    self.prop_rows.setdefault(n, r)
        self.ensured = set()  # 本轮已计划落行/留痕的单号（防叠行）

    def ensure(self, n, rule, evidence):
        if n in self.ensured:
            return None
        self.ensured.add(n)
        row = self.prop_rows.get(n)
        if row is not None:
            return {
                "kind": "b-proposal-row-note", "writes": 1,
                "text": f"B 级提议新依据留痕行 #{row['id']}（ops#{n}，"
                        f"规则 {rule}，同单不叠行）",
                "draft": f"新提议依据（规则 {rule}）：{evidence}",
                "update": {"id": row["id"], "set": {}}}
        return {
            "kind": "b-proposal-row", "writes": 1,
            "text": f"B 级提议落 pool 行 ops#{n}（规则 {rule}）",
            "draft": (f"提议依据：{evidence}。采纳：回 `[代号] /close` "
                      "或直接关单；驳回：回 `[代号] /hold <原因>`。"
                      "本行关闭条件：单被关／出现 /close 或 /hold "
                      "决断／规则降 C 时文员自收口 done（或认领者附"
                      "证据链接自行 done）。"),
            "row": {"owner": "pool", "state": "ready",
                    "ref": teamlib.make_ref(self.ops_repo, n),
                    "kind": "check",
                    "src": f"{teamlib.B_PROPOSAL_SRC_PREFIX}{n}",
                    "title": (f"[文员B级提议] ops#{n} 规则 {rule}："
                              "判关单提议采纳/驳回（/close 或 /hold）")}}

    def append(self, n, text, body, key, rule, evidence):
        comment = {"repo": self.ops_repo, "number": n,
                   "key": key, "body": body}
        row_act = self.ensure(n, rule, evidence)
        if row_act is not None and row_act.get("row"):
            self.actions.append({
                "kind": "b-proposal", "text": text, "writes": 1,
                "draft": row_act.get("draft"),
                "row": row_act["row"], "comment": comment})
            return
        self.actions.append({"kind": "b-proposal", "writes": 1,
                             "draft": None, "text": text,
                             "comment": comment})
        if row_act is not None:
            self.actions.append(row_act)

    def done(self, n, reason, evidence_url):
        row = self.prop_rows.pop(n, None)
        if row is None:
            return
        link = evidence_url or (
            f"https://github.com/{self.owner}/{self.ops_repo}"
            f"/issues/{n}")
        self.actions.append({
            "kind": "row-done", "writes": 1,
            "text": f"B 级提议行 #{row['id']} 文员自收口 done"
                    f"（ops#{n}：{reason}）",
            "draft": f"文员自收口：{reason}。证据：{link}",
            "done": row["id"]})

    def sync(self):
        by_issue = {}
        for rec in self.records:
            if rec.get("number") is not None:
                by_issue.setdefault(rec["number"], []).append(rec)
        for n in sorted(set(by_issue) | set(self.prop_rows)):
            if self.comments_map.get(str(n)) is None \
                    and n in self.open_numbers:
                continue  # 评论面读不到：反馈无从判，不销不回填
            recs = by_issue.get(n) or []
            pending = [r for r in recs
                       if r["outcome"] == "pending"
                       and not (self.stats.get(r["rule"]) or {})
                       .get("demoted")]
            issue_closed = n in self.closed_numbers or (
                n not in self.open_numbers
                and not self.open_truncated)
            if pending and not issue_closed \
                    and n in self.open_numbers:
                if n in self.prop_rows:
                    continue  # 行已在板；新依据留痕走新提议路径
                rec = pending[-1]
                act = self.ensure(
                    n, rec["rule"],
                    f"存量 pending B 级提议回填，提议评论 "
                    f"{rec.get('proposal_url') or '（链接缺失）'}")
                if act:
                    self.actions.append(act)
            elif n in self.prop_rows:
                decided = [r for r in recs
                           if r["outcome"] != "pending"]
                if issue_closed:
                    self.done(n, "单已关闭", "")
                elif decided and not pending:
                    rec = decided[-1]
                    verb = ("采纳 /close"
                            if rec["outcome"] == "accept"
                            else "驳回 /hold")
                    self.done(
                        n, f"提议已{verb}"
                           + (f"（{rec['signer']}）"
                              if rec.get("signer") else ""),
                        rec.get("verdict_url") or "")
                elif recs and not pending:
                    self.done(n, "规则已降 C，提议被取代",
                              recs[-1].get("proposal_url") or "")


def _close_when_actions(scan, facts, rows, contracts,
                        contract_close, proposals, stats):
    """close_when A 级＋B 级提议回路（扫描段）。

    A 级：合同 close_when 全真＋无活板行覆盖 -> 当轮关单＋逐项
    回执，不等下一轮扫描。谓词 unknown/false、活行覆盖、显式
    关联 PR 未终结：一律不关（缺环 noop 呈现）。活行覆盖不含
    文员自建待判行（b-proposal 提议行、未认领 norow 检出行；
    norow 已认领照常挡）。B 级：无 close_when 旧单显式关联 PR
    已合入＋无活行 -> 提议评论＋pool 提议行同动作双写（先落行
    后发帖）；反馈驳回率超阈值规则自动降 C、不再提议，统计每
    轮 noop 出数。采纳执行：提议后首个署名 /close 且仍无活行、
    无未合关联 PR 时关单。提议行自收口：单已关／已 /close 或
    /hold 决断／规则降 C 时 done 并留证据链接；存量 pending
    提议无行时回填一行。"""
    owner = scan["owner"]
    ops_repo = scan["ops_repo"]
    comments_map = scan.get("comments_map") or {}
    records = scan.get("records") or []
    by_number = {c["number"]: c for c in contracts or []}
    live_refs = {r.get("ref") for r in rows
                 if r.get("state") in ("ready", "doing")
                 and not teamlib.is_b_proposal_row(r)
                 and not (r.get("state") == "ready"
                          and teamlib.is_norow_check_row(r))}
    actions = []
    for rule, st in sorted(stats.items()):
        rate = ("无样本" if st["reject_rate"] is None
                else f"{st['reject_rate']:.0%}")
        actions.append(_noop(
            f"B 级提议回路统计 规则 {rule}：提议 {st['proposed']} "
            f"采纳 {st['accepted']} 驳回 {st['rejected']} "
            f"待反馈 {st['pending']} 驳回率 {rate}"
            f"（样本 {st['sample']}）"
            + ("，已自动降 C 不再提议" if st["demoted"] else "")))
    sync = _ProposalSync(scan, rows, stats, actions)
    sync.sync()
    open_numbers_all = sync.open_numbers

    # --- B 级采纳执行：提议后署名 /close -> 关单
    closing = set()
    for rec in records:
        n = rec.get("number")
        if rec.get("outcome") != "accept" or not rec.get("signer"):
            continue
        if n is None or n not in open_numbers_all or n in closing:
            continue
        if teamlib.make_ref(ops_repo, n) in live_refs:
            continue  # 有活行：交 /close 行主口径，不代关
        open_prs = _open_linked_prs((facts or {}).get("prs"),
                                    f"{owner}/{ops_repo}#{n}", rows)
        if open_prs:
            actions.append(_noop(
                f"B 级采纳关单 {ops_repo}#{n} 暂缓：关联 PR 未终结"
                f"（{'、'.join(open_prs)}），缺环待 PR 合入/关闭"))
            continue
        closing.add(n)
        body = (f"[文员] B 级提议采纳回执：{rec['signer']} 已回 "
                f"`/close` 采纳规则 `{rec['rule']}` 提议，"
                "本单无未 done 板行，文员关单。")
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"B 级提议采纳关单 {ops_repo}#{n}"
                    f"（{rec['signer']} /close）",
            "close_issue": {"repo": ops_repo, "number": n},
            "comment": {"repo": ops_repo, "number": n,
                        "key": f"b-proposal-accept-{n}",
                        "body": body}})
    # --- A 级：有 close_when 合同的单
    for n in sorted(open_numbers_all):
        contract = by_number.get(n)
        if not contract or not contract.get("close_when"):
            continue
        if n in closing:
            continue
        ref = teamlib.make_ref(ops_repo, n)
        if ref in live_refs:
            continue  # 活行覆盖：有人在办，不自动关（误关防护）
        verdict = contract_close.get(f"{owner}/{ops_repo}#{n}")
        if not verdict or not verdict["ok"]:
            continue  # false/unknown 都不关；unknown 义务面另行呈现
        if verdict["open_linked_prs"]:
            actions.append(_noop(
                f"自动关单 {ops_repo}#{n} 暂缓：close_when 全真但"
                f"关联 PR 未终结"
                f"（{'、'.join(verdict['open_linked_prs'])}），"
                "缺环待 PR 合入/关闭"))
            continue
        body, key = _receipt_body(verdict["receipt"])
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"文员自动关单 {ops_repo}#{n}（close_when 证据"
                    "全真，当轮关单，逐项回执）",
            "close_issue": {"repo": ops_repo, "number": n},
            "comment": {"repo": ops_repo, "number": n,
                        "key": key, "body": body}})
    # --- B 级：无合同旧单提议（规则降 C 时 proposals 已抑制）
    for proposal in proposals:
        m = _REF.match(proposal["ref"])
        if not m or m.group(1) != f"{owner}/{ops_repo}":
            continue  # 提议评论只发工单正本仓（评论面同源）
        n = int(m.group(2))
        if n in closing:
            continue
        comments = comments_map.get(str(n))
        if comments is None:
            continue
        # 去重键纳入最近驳回决断：/hold 后条件再成立恰重提议
        # 一次并经 sync.append 回填提议行（板行 6328）；无驳回
        # 时 key 与存量一致，同证据已提议过不重复催。
        body, key = _proposal_body(
            proposal, _latest_rejection(records, n,
                                        proposal["rule"]))
        if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
               for c in comments):
            continue  # 同证据＋同决断已提议过，不重复催
        sync.append(
            n, f"B 级提议关单 {ops_repo}#{n}（规则 "
               f"{proposal['rule']}：{proposal['evidence']}）",
            body, key, proposal["rule"], proposal["evidence"])
    return actions


def _src_issue_number(src, prefix):
    """src 形如 <prefix><单号> 时取单号，否则 None。"""
    src = src or ""
    if not src.startswith(prefix):
        return None
    tail = src[len(prefix):]
    return int(tail) if tail.isdigit() else None


def _board_done_actions(scan, facts, rows, verdicts, planned,
                        archived_rows):
    """板行全终结直关（扫描段）：待关判据 verdicts 成立（实质行
    全终结且无未合显式关联 PR）-> 当轮直接关单＋证据评论（各
    行行号与状态、显式关联 PR 合入状态）。识别即关，不落池行、
    不等宽限、不要求正文关闭合同。planned 为本轮先行计划：同
    单已计划关单不重复；本轮新落实质行/更新行回活态的单本轮
    不关（新义务已产生，下轮按新板面重判），机制行落行不挡。
    评论 key 幂等，关单走 reconciler.apply close_issue 真投递。"""
    owner = scan["owner"]
    archived = list(archived_rows or ())
    archived_ids = {r.get("id") for r in archived}
    rows_by_id = {}
    for r in list(rows) + archived:
        rows_by_id.setdefault(r.get("id"), r)
    planned_close = {((a.get("close_issue") or {}).get("repo"),
                      (a.get("close_issue") or {}).get("number"))
                     for a in planned or ()
                     if a.get("close_issue")}
    by_id = {r.get("id"): r for r in rows}
    planned_live_refs = set()
    for a in planned or ():
        new_row = a.get("row") or {}
        if new_row.get("ref") and _substantive(
                dict(new_row,
                     state=new_row.get("state") or "ready")):
            planned_live_refs.add(
                teamlib.normalize_ref(new_row["ref"]))
        upd = a.get("update") or {}
        target = by_id.get(upd.get("id"))
        if target and (upd.get("set") or {}).get("state") \
                in ("ready", "doing"):
            planned_live_refs.add(
                teamlib.normalize_ref(target.get("ref") or ""))
    actions = []
    for issue in scan.get("board_done_issues") or []:
        repo = issue["repo"]
        n = issue.get("number")
        if n is None or (repo, n) in planned_close:
            continue
        if teamlib.is_standing_title(issue.get("title") or ""):
            continue
        if teamlib.is_standing_anchor(issue.get("body") or ""):
            continue
        ref = teamlib.make_ref(repo, n)
        if ref in planned_live_refs:
            continue
        verdict = verdicts.get(f"{owner}/{repo}#{n}")
        if not verdict or not verdict["pending_close"]:
            continue  # 非待关：行未全终结/豁免/未合关联 PR 挡关
        issue_rows = [rows_by_id[rid]
                      for rid in verdict["row_ids"]
                      if rid in rows_by_id]
        row_evidence = "、".join(
            "#%s（%s%s）" % (
                r["id"],
                "cancelled" if teamlib.is_cancelled(r)
                else r.get("state"),
                "，已归档" if r.get("id") in archived_ids else "")
            for r in issue_rows)
        full_ref = f"{owner}/{repo}#{n}"
        pr_evidence = []
        for pr in (facts or {}).get("prs") or []:
            if full_ref not in _pr_linked_issues(pr, list(rows) + archived):
                continue
            pr_ref = teamlib.make_ref(
                pr["repo"].split("/")[-1], pr["number"])
            if pr.get("merged_at"):
                pr_evidence.append(
                    f"{pr_ref} 已合入"
                    + (f" {pr['base_ref']}"
                       if pr.get("base_ref") else ""))
            elif pr.get("state") == "open":
                pr_evidence.append(f"{pr_ref} 仍 open（未合入）")
            else:
                pr_evidence.append(f"{pr_ref} 已关闭（未合入）")
        body = (
            f"[文员] 板行全终结直关 {full_ref}：名下实质板行"
            f" {len(issue_rows)} 行全部终结（{row_evidence}），"
            "单子仍 open 且无未合显式关联 PR，按板面事实"
            "直接关单（识别即关，by940528-sudo/muse-ops#559"
            " 用户裁定＋#574 待关判据补 PR 一维；不落池行、"
            "不等宽限、不要求正文关闭合同）。"
            + ("显式关联 PR：" + "、".join(pr_evidence) + "。"
               if pr_evidence else
               "无显式关联 PR（快照面内）。")
            + "如关错请重开并落新行。")
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"文员板行全终结直关 {repo}#{n}"
                    f"（{len(issue_rows)} 行全终结："
                    f"{row_evidence}）",
            "close_issue": {"repo": repo, "number": n},
            "comment": {"repo": repo, "number": n,
                        "key": f"board-done-close-{repo}-{n}",
                        "body": body}})
    return actions


def close_rule(facts=None, board=(), contracts=(), *, now=0,
               archived_rows=(), command=None, scan=None,
               planned=(), ref=None, proposal_records=None,
               evaluate=None):
    """关单单函数：输入事实＋板面＋合同，输出关单动作＋证据。

    facts：{prs, issues} 规范化事实面（repo 全称）；board：活板
    行；archived_rows：归档行（待关判据必要一半）；contracts：
    合同列表（repo 全称/number/close_when）；evaluate(preds, ctx)
    为 close_when 谓词求值注入（合同带 close_when 时必填）。

    可选输入决定动作面（判读同源，不另设入口）：
    - command：/close 命令事实 -> actions 为销行/关单动作；
    - scan：文员扫描快照事实 -> actions 为 A 级/B 级/直关动作；
    - ref：单目标 ref -> work_block 与 open_linked_prs（短称）。
    两者皆无时 actions 为空，只出判读面（面板/派生/claim 用）。

    返回 {actions, verdicts, contract_close, proposals,
    proposal_stats, work_block, open_linked_prs}：
    - verdicts：待关判据全集（面板与文员共用同一推导）；
    - contract_close：{全称 ref: {ok, unknown, detail,
      open_linked_prs, receipt}}，close_when 求值＋PR 一维；
    - proposals/proposal_stats：B 级提议与反馈统计；
    - work_block：ref 的已关/待关阻断（无 ref 时 None）；
    - open_linked_by_ref：合同 ref -> 未合显式关联 PR 短称列表
      （work 派生抑制与 close 判读同源，不另算一份）。"""
    rows = list(board or ())
    archived = list(archived_rows or ())
    verdicts = _verdicts(facts, rows, archived)
    contract_close = {}
    open_linked_by_ref = {
        f"{c.get('repo')}#{c.get('number')}": _open_linked_prs(
            (facts or {}).get("prs"), f"{c.get('repo')}#{c.get('number')}",
            rows + archived)
        for c in contracts or []}
    for contract in contracts or []:
        if not contract.get("close_when"):
            continue
        if evaluate is None:
            raise ValueError(
                "close_rule: 合同带 close_when 须注入 evaluate "
                "谓词求值（正本 derive.eval_all），不静默跳过")
        cref = f"{contract.get('repo')}#{contract.get('number')}"
        ok, unknown, detail = evaluate(contract["close_when"], cref)
        contract_close[cref] = {
            "ok": ok, "unknown": unknown, "detail": detail,
            "open_linked_prs": _open_linked_prs(
                (facts or {}).get("prs"), cref, rows + archived),
            "receipt": _receipt(cref, contract, detail) if ok
                       else None}
    records = proposal_records
    if records is None and scan is not None:
        records = scan.get("records")
    proposals, stats = _proposals(facts, contracts, rows, records, archived)
    actions = []
    if command is not None:
        actions = _command_actions(command, rows, now)
    elif scan is not None:
        actions = _scan_actions(
            scan, facts, rows, contracts, contract_close,
            proposals, stats, verdicts, planned, archived)
    return {
        "actions": actions,
        "verdicts": verdicts,
        "contract_close": contract_close,
        "proposals": proposals,
        "proposal_stats": stats,
        "work_block": (_work_block(facts, rows, archived, ref,
                                   verdicts)
                       if ref else None),
        "open_linked_prs": (_open_linked_prs((facts or {}).get("prs"), ref,
                                rows + archived) if ref else []),
        "open_linked_by_ref": open_linked_by_ref,
    }
