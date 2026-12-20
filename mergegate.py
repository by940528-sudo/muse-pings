#!/usr/bin/env python3
"""mergegate — team merge 合入执行段（常规/豁免两形态共用）。

调 merge 接口带 merge-trace 痕迹、删源分支读回、合入读回确认；
合并提交标题/注记走 schema.merge_commit_text 单点。判据（verdict
链/就绪）在 team/derive/teamlib，本模块只执行已判定的合入。
"""
import sys
from urllib.parse import quote

import localfacts
import schema
from gh import transport


def merge_via_api(me, norm, repo, num, pr, head, trace,
                  error_cls, exempt=False):
    """team merge 合入执行段（常规/豁免两形态共用）：调 merge
    接口带 merge-trace 痕迹、删源分支读回、合入读回确认。
    合并提交标题/注记走 schema.merge_commit_text 单点（按
    PR 所在仓 REPO_LANG，ja 仓日语模板）。"""
    title, note = schema.merge_commit_text(
        repo, norm, pr.get("base_ref"), me, exempt=exempt)
    status, data = transport.call_api(
        "PUT", repo, f"pulls/{num}/merge",
        {"sha": head, "merge_method": "merge",
         "commit_title": title,
         "commit_message": trace + "\n\n" + note})
    if status != 200 or not isinstance(data, dict) \
            or not data.get("merged"):
        raise error_cls(
            f"{norm} merge 接口失败 status={status}："
            f"{str(data)[:300]}（未合入，核对后重试）")
    merge_sha = data.get("sha") or ""
    print(f"已合入 {norm} -> {pr.get('base_ref')}，"
          f"merge commit {merge_sha[:8]}，痕迹：{trace}")
    # 删源分支并读回（保护分支不删）；删除失败不回滚合入， 明示待手工删，不谎报全办结。
    branch = pr.get("head_branch") or ""
    rc = 0
    if branch and pr.get("head_repo") != repo:
        # fork PR（或 head 仓读不到）：源分支不在本仓，不删，
        # 防误删本仓同名分支。
        print(f"源分支 {branch} 属 {pr.get('head_repo') or '未知仓'}"
              "，非本仓，不删")
    elif branch and branch not in ("main", "dev", "master", "stamps"):
        st, _d = transport.call_api( "DELETE", repo,
            "git/refs/heads/" + quote(branch, safe="/"))
        try:
            st2, _d2 = localfacts.api(
                "GET", repo, "branches/" + quote(branch, safe=""))
        except Exception:
            st2 = None  # world 未刷新不谎报未删，DELETE 结果为准
        if st in (200, 204) and st2 == 404:
            print(f"源分支 {branch} 已删并读回确认（404）")
        elif st in (200, 204):
            # DELETE 成功即删除确认；world facts 滞后未刷新只披露。
            print(f"源分支 {branch} 已删（DELETE {st}；world 读回 "
                  f"status={st2} 未刷新，不谎报未删）")
        else:
            print(f"警告：源分支 {branch} 删除未确认"
                  f"（DELETE status={st}，读回 status={st2}），"
                  "请手工删并读回", file=sys.stderr)
            rc = 1
    try:
        st, d = localfacts.api("GET", repo, f"pulls/{num}")
    except Exception:
        st, d = None, None  # world 未刷新，merge 接口响应为准
    if st == 200 and isinstance(d, dict) and d.get("merged"):
        print(f"读回确认：{norm} merged_at={d.get('merged_at')}")
    else:
        # merge 接口已回 merged+sha 为合入确认；world 滞后只披露。
        print(f"合入已由 merge 接口确认（merge commit "
              f"{merge_sha[:8]}；world 读回 status={st} 未刷新）")
    return rc
