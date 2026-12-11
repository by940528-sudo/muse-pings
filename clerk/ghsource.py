#!/usr/bin/env python3
"""ghsource — 文员的只读 GitHub 事件源（ops #27 外部评审 P0-1）。

为什么存在：旧版 clerk 直接读 payload['comments'] / payload['issue_bodies']
——这两个字段是回放夹具自造的，真实 GitHub 载荷里不存在，线上永远走
「读不到」分支。本模块用 REST 只读接口取真实数据，输出与夹具同形的
dict，plan() 不动：

- recent_comments() -> [{number, is_pr, body, author, id, created_at, repo}]
  （schedule 扫描载荷的 comments 字段；is_pr 在评论端点不可知，置 None，
  线程匹配靠同仓编号唯一性，不靠 is_pr）
- issue_body() -> 单据正文（pr-merged 的 issue_bodies 字段）
- pr_head() -> PR 当前头 sha（/verdict 绑头校验用）

只读是硬约束：本模块只有 GET。传输走 team_transport.call_api
（与 team 同一凭据通道）；单测可注入假 api。
"""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

COMMENT_KEYS = ("number", "is_pr", "body", "author", "id", "created_at", "repo")


def _iso(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


class GhSource:
    """只读事件源。api 为 (method, repo_full, path) -> (status, data)。"""

    def __init__(self, api=None):
        if api is None:
            import team_transport
            api = team_transport.call_api
        self._api = api

    def _get(self, repo, path):
        status, data = self._api("GET", repo, path)
        if status != 200:
            raise RuntimeError(f"GhSource GET {path} -> {status}")
        return data

    def recent_comments(self, repo, since_epoch, max_pages=5):
        """取 since 之后的新评论（issues/comments 端点含 PR 的 issue 评论），
        按创建时间升序，输出与扫描夹具同形的 dict 列表。"""
        out = []
        since = _iso(since_epoch)
        for page in range(1, max_pages + 1):
            items = self._get(
                repo, f"issues/comments?since={since}&sort=created"
                      f"&direction=asc&per_page=100&page={page}")
            if not isinstance(items, list) or not items:
                break
            for c in items:
                url = c.get("issue_url") or ""
                try:
                    number = int(url.rstrip("/").rsplit("/", 1)[1])
                except (ValueError, IndexError):
                    continue
                out.append({
                    "number": number,
                    "is_pr": None,
                    "body": c.get("body") or "",
                    "author": (c.get("user") or {}).get("login", "?"),
                    "id": c.get("id"),
                    "created_at": c.get("created_at") or "",
                    "repo": repo,
                })
            if len(items) < 100:
                break
        return out

    def issue_body(self, repo, number):
        data = self._get(repo, f"issues/{number}")
        return (data or {}).get("body") or ""

    def pr_head(self, repo, number):
        data = self._get(repo, f"pulls/{number}")
        return ((data or {}).get("head") or {}).get("sha") or ""

    def build_schedule_payload(self, repo, now, hours=26):
        """schedule 事件的真实载荷：近 hours 小时评论（/blocked 到期动作
        回读与跨轮抑制的判读面）。repository.name 用仓短名以对齐
        normalize_event 的既有口径，评论自带 repo 全名供线程匹配。"""
        comments = self.recent_comments(repo, now - hours * 3600)
        short = repo.rsplit("/", 1)[-1]
        return {"repository": {"name": short, "full_name": repo},
                "comments": comments}

    def enrich_payload(self, payload, event_name, repo):
        """把真实载荷缺的字段从 API 补齐（就地修改并返回 payload）：
        - pull_request merged：按 PR 正文 Closes #N 补 issue_bodies；
        - issue_comment（PR 线程）：补 pr_head 供 /verdict 绑头校验。
        补不到就保持缺省（plan 走「读不到」分支），不抛错给主流程。"""
        import re as _re
        try:
            if event_name == "pull_request":
                pr = payload.get("pull_request") or {}
                if payload.get("action") == "closed" and pr.get("merged"):
                    bodies = {}
                    nums = [int(x) for x in _re.findall(
                        r"(?:closes|fixes|resolves)\s+#(\d+)",
                        pr.get("body") or "", _re.I)]
                    # 机读行「单：#N」也是关联（clerk plan 同口径）：只认
                    # 首行，避免正文随口提及的号被误取正文判机械关单。
                    first = ((pr.get("body") or "").splitlines() or [""])[0]
                    m1 = _re.search(r"单\s*[:：]\s*#?(\d+)", first)
                    if m1:
                        nums.append(int(m1.group(1)))
                    for no in dict.fromkeys(nums):
                        bodies[str(no)] = self.issue_body(repo, no)
                    if bodies:
                        payload["issue_bodies"] = bodies
            elif event_name == "issue_comment":
                issue = payload.get("issue") or {}
                if "pull_request" in issue:
                    payload["pr_head"] = self.pr_head(repo, issue.get("number"))
        except Exception:
            pass
        return payload
