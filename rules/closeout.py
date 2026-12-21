#!/usr/bin/env python3
"""rules.closeout — 关单关联判读与 PR 合入收口落行（rules.close
子模块）。

拆分只为体量门（单文件 ≤1000 行），判据单点不变：PR↔单显式
关联、实质行、事实面索引的唯一实现在此，rules.close 导入复用
（待关判据/B 级提议/直关与合入收口共用同一关联口径，不各写
一份）；合入收口动作规划在此，入口仍是 rules.close.close_rule
扫描段。纯函数零 IO。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import teamlib  # noqa: E402 判据层同层单点（ref/meta/行形态）


# 合入收口行 src 前缀：src 按 PR 唯一（merged-closeout-<仓短名>-
# <PR 号>），同一 PR 只落一次的去重键；活板/归档任一状态见过
# 该 src 即不再落（apply 层 src 去重只挡未 done 行，终结后
# 防重落靠本判读查全状态＋归档）。
MERGED_CLOSEOUT_SRC_PREFIX = "merged-closeout-"

_REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
_CLOSES_RE = re.compile(
    r"\b(?:closes|fixes|resolves)\s+"
    r"(?:([\w.-]+/[\w.-]+)#(\d+)|#(\d+))", re.I)
_ASSOC_RE = re.compile(
    r"^关联\s*[:：]\s*([\w.-]+/[\w.-]+)#(\d+)\s*$", re.M)
# 机读行代次声明：正文首部「代次：板行 N gen=G」是结构化声明，
# 板行 ref 即该 PR 的交付单（跨仓 PR 模板无「关联：」行时靠
# 此派生，如 sword-world-2-5 交付 PR）。只认首部区机读行、
# 只认板上（活板＋归档）查得到的行，正文顺带提板行号不认。
_ROW_DECL_RE = re.compile(r"代次\s*[:：]\s*板行\s*(\d+)")


def _index(facts):
    """事实面索引：prs/issues 按 (repo 全称, number) 建表。"""
    facts = facts or {}
    prs = {(p.get("repo"), p.get("number")): p
           for p in facts.get("prs") or []}
    issues = {(i.get("repo"), i.get("number")): i
              for i in facts.get("issues") or []}
    return prs, issues


def _issue_of(issues, ref):
    m = _REF.match(str(ref or ""))
    return issues.get((m.group(1), int(m.group(2)))) if m else None


def _pr_linked_issues(pr, rows=None):
    """PR 显式关联的工单 ref 集：认 Closes/Fixes/Resolves 全称或
    同仓 #N、PR 模板「关联：owner/repo#N」整行声明，及首部锚定
    「单：」声明（正文前 4 行非空行、行首或 ｜/| 字段锚定、跳
    状态块行、只取首个；解析单点
    teamlib.parse_head_single_declaration），及机读行「代次：
    板行 N」经 rows（活板＋归档）查得的行 ref。标题尾全称、
    正文顺带提及、「清单：」子串不算关联。"""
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
        for _ln, line in teamlib.head_decl_lines(
                pr.get("body"), limit=6):
            if line.startswith(">"):
                continue
            m = _ROW_DECL_RE.search(line)
            if not m:
                continue
            row = by_id.get(int(m.group(1))) or {}
            parsed = teamlib.parse_ref(row.get("ref") or "")
            if not parsed:
                continue
            full = teamlib.repo_full_name(parsed[0])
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


def _merged_closeout_actions(facts, rows, archived_rows, planned):
    """PR 合入后给作者落收口行（扫描段）：显式关联单仍 open、
    PR 已合入、PR 作者名下仍有与该单相关的未终结实质行时，
    给作者落一张点名行（陈述句短标题、ref 指向关联单、标题
    带 PR ref），把「已合入」落到握着收口义务的人手里；作者
    收口后单子关闭仍走既有直关判据，本段不另设关单路径，
    也不改直关判据与审查合入流程。

    关联口径与关单判读同源（_pr_linked_issues 显式声明），
    无关联单的 PR 不触发；关联单不在事实面或已关闭不触发
    （读不到不猜）。相关行＝作者名下、ref 指向关联单或该
    PR、未终结的实质行（_substantive 同口径，本机制自家行
    不计）；作者行全终结不落（直关判据自会关单）。去重：
    src 按 PR 唯一，活板/归档任一状态已有同 src 行、或本轮
    planned 已落同 src，不再落——同一 PR 只落一次，多关联
    单同轮只落一张（ref 取排序首单，其余关联单列入行注）。
    本轮 planned 已销作者全部相关行、或已计划关该单时不落。
    作者代号认不出/不合法时不猜人、不落行；作者为 bai0/pool
    亦不落——valid_owner 对二者恒合法（行 owner 口径），但
    bai0 是协调者、pool 是未认领伪 owner，都不是握收口义务
    的 PR 作者本人，落行给二者只会制造无人收口的假义务。"""
    prs, issues = _index(facts)
    seen_srcs = {r.get("src") for r in
                 list(rows or ()) + list(archived_rows or ())
                 if str(r.get("src") or "").startswith(
                     MERGED_CLOSEOUT_SRC_PREFIX)}
    planned = list(planned or ())
    planned_done = {(a.get("update") or {}).get("id")
                    for a in planned
                    if ((a.get("update") or {}).get("set") or {})
                    .get("state") == "done"}
    planned_done |= {a.get("done") for a in planned
                     if a.get("done") is not None}
    planned_close_refs = {
        teamlib.normalize_ref(teamlib.make_ref(
            a["close_issue"]["repo"], a["close_issue"]["number"]))
        for a in planned if a.get("close_issue")}
    for a in planned:
        src = (a.get("row") or {}).get("src") or ""
        if src.startswith(MERGED_CLOSEOUT_SRC_PREFIX):
            seen_srcs.add(src)
    actions = []
    for (repo, num), pr in sorted(
            prs.items(), key=lambda kv: (str(kv[0][0]),
                                         kv[0][1] or 0)):
        if not pr.get("merged_at") or num is None:
            continue
        linked = sorted(_pr_linked_issues(
            {**pr, "repo": repo},
            list(rows or ()) + list(archived_rows or ())))
        if not linked:
            continue  # 无关联单不触发
        repo_short = str(repo or "").split("/")[-1]
        src = f"{MERGED_CLOSEOUT_SRC_PREFIX}{repo_short}-{num}"
        if src in seen_srcs:
            continue  # 同一 PR 只落一次
        pr_ref = teamlib.make_ref(repo_short, num)
        author = pr.get("author") or ""
        qualifying = []
        for ref in linked:
            issue = _issue_of(issues, ref)
            if not issue or issue.get("state") != "open":
                continue
            issue_ref = teamlib.normalize_ref(ref)
            if issue_ref in planned_close_refs:
                continue
            related = [r for r in rows or ()
                       if r.get("owner") == author
                       and _substantive(r)
                       and not teamlib.dependency_terminal(r)
                       and not str(r.get("src") or "").startswith(
                           MERGED_CLOSEOUT_SRC_PREFIX)
                       and teamlib.normalize_ref(
                           r.get("ref") or "")
                       in (issue_ref, pr_ref)
                       and r.get("id") not in planned_done]
            if related:
                qualifying.append((ref, issue_ref, related))
        if (not author or author in ("bai0", "pool")
                or not teamlib.valid_owner(author)):
            continue  # 作者认不出不猜人；bai0/pool 非作者本人
        if not qualifying:
            continue
        seen_srcs.add(src)
        ref, issue_ref, related = qualifying[0]
        row_ids = "、".join(f"#{r['id']}" for r in sorted(
            related, key=lambda r: r.get("id") or 0))
        others = [q[0] for q in qualifying[1:]]
        draft = (
            f"已合入 PR {repo}#{num}（合入时刻 "
            f"{pr.get('merged_at')}）；关联单 {ref} 仍 open；"
            f"{author} 名下未终结相关行：{row_ids}。"
            + (f"同一 PR 其余关联单：{'、'.join(others)}。"
               if others else "")
            + "本行记录相关行收口状态与关联单未完部分核对"
              "结果；关联单关闭走文员既有判据。")
        actions.append({
            "kind": "merged-closeout-row", "writes": 1,
            "text": (f"合入收口行落给 {author}：{pr_ref} 已合入、"
                     f"{issue_ref} 仍 open，名下相关行 {row_ids} "
                     "未终结"),
            "draft": draft,
            "row": {"owner": author, "state": "ready",
                    "ref": issue_ref, "kind": "work", "src": src,
                    "title": (f"[文员] {pr_ref} 已合入，"
                              f"{issue_ref} 仍 open，{author} "
                              "名下相关行收口状态待核对")}})
    return actions
