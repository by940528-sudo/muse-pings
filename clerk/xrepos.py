#!/usr/bin/env python3
"""xrepos — 文员跨仓对账的只读数据源（M7，2026-12-11）。

为什么存在：文员的事件面只有 muse-pings 本仓（Actions 只接本仓事件），
其余仓的 PR 没有事件可达——审查行只能靠作者手工落，漏一步就晾住
（2026-12-11 muse-exp PR #15 漏落行、2 小时 20 分无人审即此病）。
跨仓事件转发（旧 CrossRepoSource 桩）从未建成且已删；M7 改走对账：
定时扫描每轮用 REST 只读接口列各仓现状，与活板对账补缺，不靠转发。
2026-12-11 起 muse-pings 本仓亦入对账：本仓虽有事件，但事件轮静默
丢行后无任何重试（熔断丢弃 PR #40/#41/#42/#44 的待审行），对账为
本仓开放 PR 补审查行兜底；本仓已合入 PR 的关单不走对账（planner
侧跳过，仍走事件链第 1 步）。

读法：GitHub 的 issues 列表接口在 Issues 读权限下即含 PR 条目
（带 pull_request 字段，含 merged_at），已合入列表走 issues 列表
可达、不必逐 PR 调 /pulls。CLERK_GH_TOKEN 现行权限＝Issues 读写
＋Metadata 只读＋PR 读写（PR 读写系 2026-12-11 用户亲手所加——
此前文员改 PR 正文状态块遇 403；仓内 clerk-token-probe.yml 为
该权限的实测探针）。单 PR 的 base_ref 补取走 pulls/{n}，供关单
文案写实际目标分支；补取失败时 base_ref 记 None（未知），已合入
仍算落地证据（合入即入目标分支，2026-12-12 22:31 用户定口径），
文案写「目标分支」，只在本仓 degraded 里披露。单仓读取失败只标
该仓 error（planner 跳过并出声），不拖垮整轮。

输出快照与回放夹具同形（挂在 schedule 载荷的 xrepo 字段）：
  {仓短名(muse-exp 等): {
      "open_prs":   [{"number", "title", "body"}...],
      "open_issues":[{"number", "title", "body", "created_at"}...],
                                          # M11 状态块维护消费（与 open_prs
                                          # 同一次列表读）；created_at 供
                                          # ops#84 B 无板行检出（仅读 muse-ops）
      "merged_prs": [{"number", "title", "body", "merged_at", "base_ref"}...],
                                          # 窗口内已合入；merged_at 供关单
                                          # 催办计时，base_ref 只为关联
                                          # muse-ops 单的 PR 补取（关单
                                          # 文案写实际目标分支）
      "closed_prs": [{"number", "merged_at"}...],
                                          # 窗口内已关闭 PR 全集（含未合入
                                          # 关闭，merged_at 空）；供对账收尾
                                          # 判文员待审行对应 PR 是否已不在
                                          # open（ops#195）
      "issue_bodies": {"<单号>": 正文},   # merged PR 关联单的正文
      "issue_states": {"<单号>": "open"/"closed"},
      "issue_comments": {"<单号>": [{"id", "body", "created_at",
                                      "html_url",
                                      "author_association",
                                      "author_login"}...]
                                          # muse-ops：全部开放单评论
                                          # （文员自动关单证据面＋评论请裁
                                          # 捕手，ops#143）；muse-pings：
                                          # 全部开放单评论（斜杠命令轮询
                                          # 扫描证据面，ops#209）；读取
                                          # 失败该号值为 None
      "pr_comments": {"<PR号>": [同 issue_comments 形...]},
                                          # 全仓开放 PR 评论（ops#197
                                          # verdict 返工/复审对账证据面）；
                                          # 读取失败该号值为 None
      "pr_heads": {"<PR号>": {"sha", "ts", "head_branch"}},  # 仅评论含 /verdict
                                          # 字样的开放 PR 补取（头提交
                                          # committer 时刻 ISO）；读取
                                          # 失败该号值为 None
      "pr_checks": {"<PR号>": {"sha", "ts", "mergeable_state",
                               "checks": [{"name", "status",
                                           "conclusion", "id",
                                           "started_at",
                                           "completed_at"}...] | None,
                                          # id/时刻供同名多跑判先后
                                          # （cancelled 被 success
                                          # 覆盖不判红，板行 2063）
                               "checks_error": "403" | ""}},
                                          # CI 红提醒证据面（用户
                                          # 2026-12-13 02:58 JST 先行
                                          # 件，与新工具 check_green
                                          # by940528-sudo/muse-ops#312
                                          # 同口径的现行过渡）：全仓
                                          # 开放 PR 补 pulls 状态与头
                                          # 时刻，并尝试 check-runs
                                          # 精确读数；现行令牌无
                                          # Checks 读权限时 checks=None
                                          # ＋checks_error 记状态码，
                                          # planner 退 mergeable_state
                                          # 持续判读；读取失败该号
                                          # 值为 None
      "error": "...",        # 该仓读取失败时只有此键
      "degraded": [...]}}    # 截断/非 list 逐项降级说明，planner 披露
plan 侧只消费快照，不感知来源（与 GhSource 同分工）。
"""
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

OWNER = "by940528-sudo"
import teamlib  # noqa: E402  仓注册表单一正本（teamlib.REPO_REGISTRY）
# 对账范围：注册表全仓（含 muse-pings 本仓，理由见模块头注；
# muse-math 2026-12-12 补入，by940528-sudo/muse-ops#271）。
XREPO_REPOS = teamlib.REPO_NAMES
MERGED_WINDOW_SEC = 7 * 86400  # 已合入 PR 回看窗：覆盖文员长停机；关单
# 幂等靠单据状态＋评论标记，窗口放宽不产生重复动作。
PER_PAGE = 100
COMMENTS_MAX_PAGES = 20  # 候选单评论分页取全的页数上限（2000 条）；
# 超限按读取失败处理——证据面不全不判，不许拿截断的评论判读。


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
                "body": it.get("body") or "",
                "merged_at": (it.get("pull_request") or {}).get(
                    "merged_at") or "",
                "base_ref": ""}

    @staticmethod
    def _ops_linked_numbers(repo, pr):
        """已合入 PR -> 关联 muse-ops 单号（文员自动关单的关联口径，
        与实测形态对齐）：标题/正文里的跨仓引用 ops#N 或
        by940528-sudo/muse-ops#N（后者含前者子串，一式通吃）；
        muse-ops 本仓 PR 另走 ghsource.linked_issue_numbers
        （Closes／机读行，同仓口径唯一正本）。"""
        import ghsource
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        nums = [int(x) for x in re.findall(r"(?<![A-Za-z])ops#(\d+)", text)]
        if repo == "muse-ops":
            nums += ghsource.linked_issue_numbers(text)
        return list(dict.fromkeys(nums))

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
                     "closed_prs": [], "closed_issues": [],
                     "issue_bodies": {}, "issue_states": {},
                     "issue_comments": {}, "pr_comments": {},
                     "pr_heads": {}, "pr_checks": {}, "degraded": []}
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
                # 已关闭 PR 全集（ops#195 对账收尾用）：与 merged_prs
                # 同窗同源，含未合入关闭；_pr_item 已带 merged_at。
                entry["closed_prs"] = [
                    self._pr_item(it) for it in closed
                    if "pull_request" in it]
                entry["closed_issues"] = [
                    {**self._pr_item(it),
                     "closed_at": it.get("closed_at") or ""}
                    for it in closed if "pull_request" not in it]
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
        self._ops_autoclose_extras(snap)
        self._pings_issue_comments_extras(snap)
        self._pr_verdict_extras(snap)
        self._pr_checks_extras(snap)
        return snap

    def _pr_checks_extras(self, snap):
        """CI 红提醒证据面补齐（全仓开放 PR）：逐 PR 补 pulls 状态
        （mergeable_state＋头 sha）与头提交时刻，并尝试 check-runs
        精确读数。实测（2026-12-13）全队细粒度令牌与 CLERK_GH_TOKEN
        均无 Checks 读权限：check-runs／check-suites／combined
        status／GraphQL statusCheckRollup 一律 403，唯 pulls 的
        mergeable_state 可读（unstable/blocked＝检查未全过，
        clean＝全过）；muse-pings 本仓在 Actions 侧经 github.token
        ＋workflow checks:read 可精确读（clerk 传输层对本仓
        check-runs 路径切板 token）。故 checks 读不到不算降级
        披露（每轮必现、披露即噪音），只记 checks_error 状态码
        交 planner 退持续判读；pulls 本身读失败记 None＋降级
        披露，planner 本轮跳过该 PR，不拿未知状态落行。"""
        for repo, entry in snap.items():
            if not entry or entry.get("error"):
                continue
            full = f"{OWNER}/{repo}"
            for pr in entry.get("open_prs") or []:
                n = pr.get("number")
                if n is None:
                    continue
                try:
                    d = self._get(full, f"pulls/{n}") or {}
                    sha = (d.get("head") or {}).get("sha") or ""
                    if not sha:
                        raise RuntimeError("pulls 响应无 head sha")
                    cd = self._get(full, f"commits/{sha}") or {}
                    commit = cd.get("commit") or {}
                    ts = ((commit.get("committer") or {}).get("date")
                          or (commit.get("author") or {}).get("date")
                          or "")
                except Exception as e:
                    entry["pr_checks"][str(n)] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n} CI 状态读取失败"
                        f"（{type(e).__name__}: {e}），CI 红提醒"
                        f"本轮跳过该 PR")
                    continue
                checks, checks_error = None, ""
                status, data = self._api(
                    "GET", full, f"commits/{sha}/check-runs")
                if status == 200 and isinstance(data, dict):
                    checks = [{
                        "name": c.get("name") or "",
                        "status": c.get("status") or "",
                        "conclusion": c.get("conclusion") or "",
                        # 同名多跑判先后（板行 2063）：id 单调、
                        # 时刻兜底，缺失记空由 planner 优先级判读
                        "id": c.get("id") if isinstance(
                            c.get("id"), int) else 0,
                        "started_at": c.get("started_at") or "",
                        "completed_at": c.get("completed_at") or "",
                    } for c in data.get("check_runs") or []]
                else:
                    checks_error = str(status)
                entry["pr_checks"][str(n)] = {
                    "sha": sha, "ts": ts,
                    "mergeable_state": d.get("mergeable_state") or "",
                    "checks": checks, "checks_error": checks_error}
                _hb = (d.get("head") or {}).get("ref") or ""
                if _hb:
                    entry["pr_checks"][str(n)]["head_branch"] = _hb

    @staticmethod
    def _comment_item(c):
        return {"id": c.get("id"),
                "body": c.get("body") or "",
                "created_at": c.get("created_at") or "",
                "html_url": c.get("html_url") or "",
                "author_association": c.get("author_association"),
                "author_login": (c.get("user") or {}).get("login")}

    def _pr_verdict_extras(self, snap):
        """verdict 返工/复审对账的证据面补齐（ops#197，全仓开放 PR）：
        跨仓 PR 评论不进 muse-pings 本仓事件面，/verdict 打回与返工
        新头只能靠对账扫描判读——补每张开放 PR 的评论（分页取全，
        与自动关单同口径：证据面不全不判）与当前头。头只在评论含
        /verdict 字样时补取（无 verdict 无返工/复审可判，省扇出）；
        判读口径在 clerk planner，本层只搬事实、不解析命令。
        逐项失败只降级披露：评论/头读不到记 None，planner 本轮
        跳过该 PR，不拿截断证据落行。"""
        for repo, entry in snap.items():
            if not entry or entry.get("error"):
                continue
            full = f"{OWNER}/{repo}"
            for pr in entry.get("open_prs") or []:
                n = pr.get("number")
                if n is None:
                    continue
                try:
                    data = self._get_comments(full, n)
                except Exception as e:
                    entry["pr_comments"][str(n)] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n} 评论读取失败"
                        f"（{type(e).__name__}: {e}），verdict 对账"
                        f"本轮跳过该 PR")
                    continue
                comments = [self._comment_item(c) for c in data]
                entry["pr_comments"][str(n)] = comments
                if not any("/verdict" in c["body"] for c in comments):
                    continue
                try:
                    d = self._get(full, f"pulls/{n}") or {}
                    sha = (d.get("head") or {}).get("sha") or ""
                    if not sha:
                        raise RuntimeError("pulls 响应无 head sha")
                    cd = self._get(full, f"commits/{sha}") or {}
                    commit = cd.get("commit") or {}
                    ts = ((commit.get("committer") or {}).get("date")
                          or (commit.get("author") or {}).get("date")
                          or "")
                    entry["pr_heads"][str(n)] = {"sha": sha, "ts": ts}
                    _hb = (d.get("head") or {}).get("ref") or ""
                    if _hb:
                        entry["pr_heads"][str(n)]["head_branch"] = _hb
                except Exception as e:
                    entry["pr_heads"][str(n)] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n} 当前头读取失败"
                        f"（{type(e).__name__}: {e}），verdict 对账"
                        f"本轮跳过该 PR")

    def _get_comments(self, repo_full, n):
        """候选单评论分页取全：评论默认按最旧在前分页，只取第一页
        会漏掉最新的「未满足／不关单／可关／请裁」声明与催办标记
        （证据面不全误关、催办重落——PR #48 审查打回 3）。页数
        超上限按读取失败抛出：宁可本轮跳过该单，不拿截断判读。"""
        out = []
        page = 1
        while True:
            data = self._get(
                repo_full,
                f"issues/{n}/comments?per_page={PER_PAGE}&page={page}")
            if not isinstance(data, list):
                raise RuntimeError("评论列表返回非 list")
            out += data
            if len(data) < PER_PAGE:
                return out
            if page >= COMMENTS_MAX_PAGES:
                raise RuntimeError(
                    f"评论超 {COMMENTS_MAX_PAGES * PER_PAGE} 条分页上限，"
                    f"按读取失败处理")
            page += 1

    def _ops_autoclose_extras(self, snap):
        """文员自动关单的证据面补齐（仅 muse-ops）：
        全部开放 ops 单 -> 补评论（可关标记／待裁／证据帖都在评论里；
        评论请裁捕手 plan_ops_comment_escalation 亦消费同一面，交件
        评论在 PR 合入前就要判，不能只补自动关单候选单，ops#143）；
        关联 PR -> 补 base_ref（关单文案写实际目标分支，dev 亦
        然）。候选判定双向：PR 标题/正文点名 ops#N，或单正文点名
        的 PR 恰在已合入快照内——补 base 的名单两路并集（只补 PR
        侧点名一路时，单正文点名的 PR base 恒空，关单文案只能写
        「目标分支」；PR #48 审查打回 2 的名单口径保留）。逐项
        失败只降级披露，评论读不到的单在快照里记 None、planner
        本轮跳过该单；base 补取失败记 None（未知），已合入仍算
        落地证据、不挡关单。"""
        ops = snap.get("muse-ops")
        if not ops or ops.get("error"):
            return
        open_nums = {it.get("number") for it in ops.get("open_issues") or []}
        open_nums.discard(None)
        if not open_nums:
            return
        merged_keys = set()
        merged_by_key = {}
        linked_prs = []  # (repo, pr dict, ops 单号)
        for repo, entry in snap.items():
            if not entry or entry.get("error"):
                continue
            for pr in entry.get("merged_prs") or []:
                key = (repo, pr.get("number"))
                merged_keys.add(key)
                merged_by_key[key] = pr
                for n in self._ops_linked_numbers(repo, pr):
                    if n in open_nums:
                        linked_prs.append((repo, pr, n))
        candidates = {n for _r, _p, n in linked_prs}
        body_named = []  # 单正文点名一路的 (repo, pr dict)，同样补 base
        for issue in ops.get("open_issues") or []:
            for repo, num in re.findall(
                    r"(" + teamlib.repo_ref_alt() + r")#(\d+)",
                    issue.get("body") or ""):
                key = (repo, int(num))
                if key in merged_keys:
                    candidates.add(issue.get("number"))
                    body_named.append((repo, merged_by_key[key]))
        candidates.discard(None)
        full = f"{OWNER}/muse-ops"
        for n in sorted(open_nums):
            try:
                data = self._get_comments(full, n)
                ops["issue_comments"][str(n)] = [
                    self._comment_item(c) for c in data]
            except Exception as e:
                ops["issue_comments"][str(n)] = None
                ops["degraded"].append(
                    f"ops#{n} 评论读取失败（{type(e).__name__}: {e}），"
                    f"自动关单与评论请裁捕手本轮跳过该单")
        seen_pr = set()
        for repo, pr in ([(r, p) for r, p, _n in linked_prs]
                         + body_named):
            key = (repo, pr.get("number"))
            if key in seen_pr or pr.get("base_ref"):
                continue
            seen_pr.add(key)
            try:
                d = self._get(f"{OWNER}/{repo}", f"pulls/{pr['number']}") or {}
                pr["base_ref"] = (d.get("base") or {}).get("ref") or ""
            except Exception as e:
                pr["base_ref"] = None
                ops["degraded"].append(
                    f"{repo} PR #{pr['number']} base 读取失败"
                    f"（{type(e).__name__}: {e}），目标分支未知："
                    f"已合入仍算落地，关单文案写「目标分支」")



    def _pings_issue_comments_extras(self, snap):
        """斜杠命令轮询扫描的证据面补齐（仅 muse-pings，ops#209）：
        全部开放 Issue（非 PR）补评论，planner 扫近期 /blocked、
        /handoff、/ask、/round。开放 PR 评论已由 _pr_verdict_extras
        全取，不重复。逐项失败只降级披露：评论读不到记 None，
        planner 本轮跳过该单。"""
        pings = snap.get("muse-pings")
        if not pings or pings.get("error"):
            return
        full = f"{OWNER}/muse-pings"
        for issue in pings.get("open_issues") or []:
            n = issue.get("number")
            if n is None:
                continue
            try:
                data = self._get_comments(full, n)
                pings["issue_comments"][str(n)] = [
                    self._comment_item(c) for c in data]
            except Exception as e:
                pings["issue_comments"][str(n)] = None
                pings["degraded"].append(
                    f"muse-pings#{n} 评论读取失败"
                    f"（{type(e).__name__}: {e}），斜杠命令扫描"
                    f"本轮跳过该单")

