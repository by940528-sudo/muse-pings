#!/usr/bin/env python3
"""xrepos — 文员跨仓对账的只读数据源（M7，2026-12-11）。

为什么存在：文员的事件面只有 muse-pings 本仓（Actions 只接本仓事件），
其余四仓的 PR 没有事件可达——审查行只能靠作者手工落，漏一步就晾住
（2026-12-11 muse-exp PR #15 漏落行、2 小时 20 分无人审即此病）。
跨仓事件转发（旧 CrossRepoSource 桩）从未建成且已删；M7 改走对账：
定时扫描每轮用 REST 只读接口列各仓现状，与活板对账补缺，不靠转发。
2026-12-11 起 muse-pings 本仓亦入对账：本仓虽有事件，但事件轮静默
丢行后无任何重试（熔断丢弃 PR #40/#41/#42/#44 的待审行），对账为
本仓开放 PR 补审查行兜底；本仓已合入 PR 的关单不走对账（planner
侧跳过，仍走事件链第 1 步）。

读法：GitHub 的 issues 列表接口在 Issues 读权限下即含 PR 条目
（带 pull_request 字段，含 merged_at）——CLERK_GH_TOKEN 只有 Issues
读写＋Metadata 只读、没有 PR 权限，走 /pulls 会 403，走 issues 列表
可达。单仓读取失败只标该仓 error（planner 跳过并出声），不拖垮整轮。

输出快照与回放夹具同形（挂在 schedule 载荷的 xrepo 字段）：
  {仓短名(muse-exp 等): {
      "open_prs":   [{"number", "title", "body"}...],
      "open_issues":[{"number", "title", "body", "created_at"}...],
                                          # M11 状态块维护消费（与 open_prs
                                          # 同一次列表读）；created_at 供
                                          # ops#84 B 无板行检出（仅读 muse-ops）
      "merged_prs": [{"number", "title", "body"}...],   # 窗口内已合入
      "issue_bodies": {"<单号>": 正文},   # merged PR 关联单的正文
      "issue_states": {"<单号>": "open"/"closed"},
      "error": "...",        # 该仓读取失败时只有此键
      "degraded": [...]}}    # 截断/非 list 逐项降级说明，planner 披露
plan 侧只消费快照，不感知来源（与 GhSource 同分工）。
"""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

OWNER = "by940528-sudo"
# 对账范围：五仓（含 muse-pings 本仓，理由见模块头注）。
XREPO_REPOS = ("muse-ops", "TRPG-muse", "muse-btc", "muse-exp",
               "muse-pings")
MERGED_WINDOW_SEC = 7 * 86400  # 已合入 PR 回看窗：覆盖文员长停机；关单
# 幂等靠单据状态＋评论标记，窗口放宽不产生重复动作。
PER_PAGE = 100


class XRepoSource:
    """只读跨仓源。api 为 (method, repo_full, path) -> (status, data)，
    与 GhSource 同注入法（单测可注入假 api）。"""

    def __init__(self, api=None):
        if api is None:
            import team_transport
            api = team_transport.call_api
        self._api = api

    def _get(self, repo_full, path):
        status, data = self._api("GET", repo_full, path)
        if status != 200:
            raise RuntimeError(f"XRepoSource GET {path} -> {status}")
        return data

    def _list_issues(self, repo_full, state, since=None):
        # sort=updated：since 按 updated_at 过滤，排序对齐过滤维度，
        # 截断时先丢最旧的（默认 sort=created 会把新近合入的老 PR 挤出窗外）。
        path = f"issues?state={state}&per_page={PER_PAGE}&sort=updated"
        if since:
            path += f"&since={since}"
        data = self._get(repo_full, path)
        if not isinstance(data, list):
            # 非 list 是降级不是空仓：带说明回调用方计数披露。
            return [], f"{state} 列表返回非 list（{type(data).__name__}），按空处理"
        return data, None

    @staticmethod
    def _pr_item(it):
        return {"number": it.get("number"),
                "title": it.get("title") or "",
                "body": it.get("body") or ""}

    def build_snapshot(self, repos=XREPO_REPOS, now=None):
        """各仓现状快照。now 为 epoch 秒（已合入 PR 的回看窗起点由此算）。
        单仓失败 -> 该仓 {"error": 说明}，其余仓照常。"""
        import ghsource
        if now is None:
            import time
            now = int(time.time())
        since = datetime.fromtimestamp(
            now - MERGED_WINDOW_SEC, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        snap = {}
        for repo in repos:
            full = f"{OWNER}/{repo}"
            entry = {"open_prs": [], "open_issues": [], "merged_prs": [],
                     "issue_bodies": {}, "issue_states": {},
                     "degraded": []}
            try:
                opened, deg = self._list_issues(full, "open")
                if deg:
                    entry["degraded"].append(deg)
                if len(opened) >= PER_PAGE:
                    entry["degraded"].append(
                        f"open 列表命中 per_page={PER_PAGE} 上限，"
                        f"可能截断、对账不全")
                entry["open_prs"] = [self._pr_item(it) for it in opened
                                     if "pull_request" in it]
                # 全仓开放 Issue（非 PR）入快照（M11 状态块维护）；
                # created_at 一并带上供 ops#84 B 无板行检出（clerk
                # 只读 muse-ops 一仓）。
                entry["open_issues"] = [
                    {**self._pr_item(it),
                     "created_at": it.get("created_at") or ""}
                    for it in opened if "pull_request" not in it]
                closed, deg = self._list_issues(full, "closed", since=since)
                if deg:
                    entry["degraded"].append(deg)
                if len(closed) >= PER_PAGE:
                    entry["degraded"].append(
                        f"closed 列表命中 per_page={PER_PAGE} 上限，"
                        f"可能截断、对账不全")
                entry["merged_prs"] = [
                    self._pr_item(it) for it in closed
                    if "pull_request" in it
                    and (it.get("pull_request") or {}).get("merged_at")]
                nums = []
                for pr in entry["merged_prs"]:
                    nums += ghsource.linked_issue_numbers(pr["body"])
                for no in dict.fromkeys(nums):
                    d = self._get(full, f"issues/{no}") or {}
                    entry["issue_bodies"][str(no)] = d.get("body") or ""
                    entry["issue_states"][str(no)] = d.get("state") or ""
            except Exception as e:  # 单仓失败不拖垮整轮：标 error 待 planner 出声跳过
                entry = {"error": f"{type(e).__name__}: {e}"}
            snap[repo] = entry
        return snap

