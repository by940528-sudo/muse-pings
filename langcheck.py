#!/usr/bin/env python3
"""langcheck — 语言规矩仓非日语内容巡查检出（出处见
rules.registry）。

REPO_LANG 仓（现 sw-2.5.1=ja）的 open 单/PR 标题、正文与
评论过语言判据单点（teamlib.text_lang_verdict，与连接器
语言门共用同一实现），判 non-ja 的按对象一条
nonja_content finding，交 patrol 落 pool 检查行点名作者
——只点名、不自动改、不去该仓发帖，覆盖走 git 协议直推
绕过连接器门的内容。只扫语言规矩仓自有单/PR，无语言
规矩仓不在范围。评论面吃 xrepo 快照已有
issue_comments/pr_comments（语言仓评论由快照层补齐，
gh/xrepo）；快照无评论面时只判标题正文。xrepo error 仓
整仓跳过（disclosures 已报，不假报干净）。作者认署名
（标题首署名/Agent 行/评论署名，全队同一 login 不作
身份），认不出以 author_login 披露、无则「未知」。短
文本判据回 None 不报。冷却由调用方注入（teamgraph
_patrol_cooled 同口径）：检查行人工 done 后窗内不重报，
基准＝最晚命中时刻，done 后新命中是新一段照报。"""
import teamlib


def _epoch(s):
    v = teamlib.schema.parse_time(s) if s else None
    return int(v) if v else None


def nonja_findings(all_rows, now, xrepo, cooled):
    """xrepo 快照 -> nonja_content findings。cooled(rows,
    src, now, basis_epoch) 为巡查冷却判据（调用方注入，
    与其它检出类共用同一实现）。"""
    if not xrepo:
        return []
    out = []
    for repo_full in sorted(xrepo):
        lang = teamlib.repo_lang(repo_full)
        if not lang:
            continue
        entry = xrepo[repo_full] or {}
        if "error" in entry:
            continue
        entities = [("issue", it)
                    for it in entry.get("open_issues") or ()] + \
                   [("pr", it)
                    for it in entry.get("open_prs") or ()]
        for kind, it in entities:
            if it.get("number") is None:
                continue
            ref = teamlib.make_ref(repo_full, it["number"])
            title = (it.get("title") or "").strip()
            author = teamlib.author_identity(
                title, it.get("body") or "") \
                or it.get("author_login") or "未知"
            hits = []
            for field, text in (("标题", title),
                                ("正文", it.get("body") or "")):
                if teamlib.text_lang_verdict(text, lang) == "non-ja":
                    # 段基准用 created_at：updated_at 被无关
                    # 活动刷新会破冷却（done 后新日语评论即
                    # 重报）；正文改写成新非日语在冷却窗内
                    # 抑制、窗满照报。评论命中以评论时刻
                    # 为准，done 后新非日语评论不冷却。
                    hits.append({"field": field, "author": author,
                                 "at": _epoch(it.get("created_at"))})
            comments = (entry.get(
                "pr_comments" if kind == "pr"
                else "issue_comments") or {}).get(
                    str(it["number"])) or []
            for c in comments:
                if teamlib.text_lang_verdict(
                        c.get("body") or "", lang) != "non-ja":
                    continue
                hits.append({
                    "field": "评论",
                    "author": teamlib.parse_signer(
                        c.get("body") or "")
                    or c.get("author_login") or "未知",
                    "comment_id": c.get("id"),
                    "url": c.get("html_url") or "",
                    "at": _epoch(c.get("updated_at")
                                 or c.get("created_at"))})
            if not hits:
                continue
            latest = max((h["at"] or 0) for h in hits) or None
            if cooled(all_rows, teamlib.NONJA_SRC_PREFIX + ref,
                      now, basis_epoch=latest):
                continue
            authors = sorted({h["author"] for h in hits})
            fields = "、".join(dict.fromkeys(
                h["field"] for h in hits))
            out.append({
                "category": "nonja_content",
                "row_id": None, "row_ids": [],
                "owner": "pool", "ref": ref,
                "entity_kind": kind, "entity_title": title,
                "entity_updated_at": _epoch(it.get("updated_at")),
                "lang": lang, "authors": authors, "hits": hits,
                "waiting_on": (
                    f"{ref}（{'PR' if kind == 'pr' else '单'}）"
                    f"{fields}判为非{lang}内容，作者 "
                    f"{'、'.join(authors)}"
                    + (f"「{title[:40]}」" if title else "")),
                "since": latest,
                "action": "认领点名处置：请作者把该仓内产出"
                          "改写为规矩语言（或说明确属引用/专名"
                          "等豁免情形后 done 本行）；只点名、"
                          "不自动改、不去该仓发帖"
                          "（by940528-sudo/muse-ops#714）"})
    out.sort(key=lambda f: (f["since"] or 0, f["ref"]))
    return out


def _build(f, now):
    ref = f["ref"]
    kind = f.get("entity_kind") or "issue"
    title = (f.get("entity_title") or "")[:40]
    authors = f.get("authors") or ["未知"]
    hits = f.get("hits") or []
    fields = "、".join(dict.fromkeys(
        h.get("field") or "" for h in hits))
    urls = [h["url"] for h in hits if h.get("url")]
    return (ref,
            teamlib.with_advance_duty(
                f"[非日语内容点名] {ref}"
                f"（{'PR' if kind == 'pr' else '单'}）"
                f"{fields}判为非{f.get('lang') or 'ja'}内容，"
                f"作者 {'、'.join(authors)}"
                + (f"「{title}」" if title else "")
                + (f"（评论 {'、'.join(urls)}）" if urls else "")
                + "：请认领点名处置，请作者把该仓内产出"
                  "改写为规矩语言（确属引用/专名等豁免"
                  "情形说明后 done 本行）；只点名、不自动"
                  "改、不去该仓发帖（ops#714）"),
            "点名作者改写为规矩语言或说明豁免（ops#714）",
            "ops#714",
            {"nonja": "1", "nonja_ref": ref,
             "nonja_kind": kind,
             "nonja_authors": ",".join(authors),
             "nonja_fields": fields,
             "detected_at": now})


def row_spec(close_ok):
    """patrol 落行规格（同其它检出类形状）：src 前缀＋ref
    幂等去重、内容改判规矩语言/对象关闭后自动收尾未认领
    行。close_ok 由 patrol 注入（xrepo 读失败轮不收尾）。"""
    return {"prefix": teamlib.NONJA_SRC_PREFIX,
            "key": lambda f: f.get("ref"),
            "build": _build,
            "close_reason": "nonja_resolved",
            "close_ok": close_ok}
