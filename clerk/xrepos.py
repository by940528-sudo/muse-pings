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
      "open_prs":   [{"number", "title", "body", "created_at",
                                          "updated_at"}...],
                                          # created_at 供 PR 证据
                                          # 时间门（ops#467）
      "open_issues":[{"number", "title", "body", "created_at",
                                          "updated_at"}...],
                                          # M11 状态块维护消费（与 open_prs
                                          # 同一次列表读）；created_at 供
                                          # ops#84 B 无板行检出（仅读 muse-ops）
      "merged_prs": [{"number", "title", "body", "created_at",
                      "merged_at", "base_ref"}...],
                                          # 窗口内已合入；created_at 供
                                          # 时间门（ops#467），merged_at 供关单
                                          # B 级提议证据，base_ref 只为显式关联
                                          # muse-ops 单的 PR 补取（关单
                                          # 文案写实际目标分支）。裁定后
                                          # （derive.MERGE_AUDIT_EPOCH）合入
                                          # 者另带 verdict 链对账事实：
                                          # head_sha/head_pushed_at/
                                          # head_commit_message/comments/
                                          # changed_files(+truncated)/
                                          # merge_commit_message，缺失/
                                          # None＝读不到，planner 不判
                                          # 违规只披露（板行 3555）
      "closed_prs": [{"number", "merged_at"}...],
                                          # 窗口内已关闭 PR 全集（含未合入
                                          # 关闭，merged_at 空）；供对账收尾
                                          # 判文员待审行对应 PR 是否已不在
                                          # open（ops#195）
      "issue_bodies": {"<单号>": 正文},   # merged PR 关联单的正文
      "issue_states": {"<单号>": "open"/"closed"},
      "issue_created_ats": {"<单号>": 创建时刻},  # 时间门（ops#467）
      "issue_comments": {"<单号>": [{"id", "body", "created_at",
                                      "html_url",
                                      "author_association",
                                      "author_login"}...]
                                          # muse-ops：全部开放单评论
                                          # （close_when/B 级反馈＋评论请裁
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

REST 压量（by940528-sudo/muse-ops#452，打点定位承接 #437）：
注入 graphql 传输时快照批量读走 GraphQL 池（与 REST 分开计额）：
各仓开放/关闭 Issue 与 PR 列表、评论、头提交、base_ref 一次
查询取齐（分页续查同走 GraphQL）；REST 只留两件 GraphQL 给不了
的——开放 PR 逐张 pulls/{n} 取 mergeable_state（CI 红判读靠它，
GraphQL mergeable 只有冲突口径）与 check-runs（每仓只探第一张，
403 后本轮其余不再试，权限恢复下轮探针即发现）。GraphQL 按仓
回退（by940528-sudo/muse-ops#563：一仓失败只该仓走 REST 全量，
其余仓保留 GraphQL 成果；旧版任一仓失败整轮六仓重读 REST，
单轮 ~270 次即由此放大），回退原因记 last_fallback 供调用方
日志披露，不进 degraded 免刷行。重连接（closedPrs 带
comments/files、openIssues 带 comments）分页缩小，防单响应过大
中途截断（IncompleteRead）触发回退。
未注入 graphql（单测/ghread）走 REST 路径，同享 pulls/commits
同轮去重与 check-runs 每仓探一次。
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

    def __init__(self, api=None, graphql=None):
        if api is None:
            import team_transport
            api = team_transport.call_api
            if graphql is None:
                graphql = team_transport.call_graphql
        self._api = api
        self._graphql = graphql
        self.last_fallback = ""
        self._pull_cache = {}
        self._commit_ts_cache = {}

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
        # created_at 供 PR 证据时间门（by940528-sudo/muse-ops#467：
        # 只认单子创建后新建的 PR 作证据）；updated_at 供单/PR 级
        # 久未更新检测（by940528-sudo/muse-ops#499 板行 3417，
        # teamquery stale_entity）；列表响应自带，不增请求。
        return {"number": it.get("number"),
                "title": it.get("title") or "",
                "body": it.get("body") or "",
                "created_at": it.get("created_at") or "",
                "updated_at": it.get("updated_at") or "",
                "merged_at": (it.get("pull_request") or {}).get(
                    "merged_at") or "",
                "base_ref": ""}

    @staticmethod
    def _ops_linked_numbers(repo, pr):
        """已合入 PR -> 显式关联的 muse-ops 单号（ops#305：文本
        关联已删）：只认 Closes/Fixes/Resolves by940528-sudo/
        muse-ops#N 全称；muse-ops 本仓 PR 另走
        ghsource.linked_issue_numbers（Closes／机读行同仓口径）。
        标题/正文顺带提 ops#N 不算关联。"""
        import ghsource
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        nums = [int(x) for x in re.findall(
            r"(?i)\b(?:closes|fixes|resolves)\s+"
            r"by940528-sudo/muse-ops#(\d+)", text)]
        nums += [int(x) for x in re.findall(
            r"(?m)^关联\s*[:：]\s*by940528-sudo/muse-ops#(\d+)\s*$",
            text)]
        if repo == "muse-ops":
            nums += ghsource.linked_issue_numbers(text)
        return list(dict.fromkeys(nums))

    def _pull(self, repo, n):
        """pulls/{n} 同轮去重：verdict 头、CI 头、merged base_ref
        三处消费同一响应，一轮只取一次（by940528-sudo/muse-ops#452）。失败不缓存，
        各消费处按原口径各自降级。"""
        key = (repo, n)
        if key not in self._pull_cache:
            self._pull_cache[key] = self._get(
                f"{OWNER}/{repo}", f"pulls/{n}") or {}
        return self._pull_cache[key]

    def _commit_ts(self, repo, sha):
        """头提交时刻同轮去重（同 sha 只取一次，by940528-sudo/muse-ops#452）。"""
        key = (repo, sha)
        if key not in self._commit_ts_cache:
            cd = self._get(f"{OWNER}/{repo}", f"commits/{sha}") or {}
            commit = cd.get("commit") or {}
            self._commit_ts_cache[key] = (
                (commit.get("committer") or {}).get("date")
                or (commit.get("author") or {}).get("date") or "")
        return self._commit_ts_cache[key]

    def build_snapshot(self, repos=XREPO_REPOS, now=None):
        """快照入口：注入 graphql 时按仓走 GraphQL 挪池路径，
        单仓失败只该仓回退 REST 全量（ops#563：旧版任一仓失败
        整轮六仓 REST 重读，已成功的 GraphQL 成果全丢弃，单轮
        ~270 次 REST 的放大器）；未注入直接 REST。两路产出同形，
        plan 侧不感知。last_fallback 记各回退仓与原因。"""
        self._pull_cache = {}
        self._commit_ts_cache = {}
        self.last_fallback = ""
        if self._graphql is None:
            return self._build_snapshot_rest(repos=repos, now=now)
        # 按仓并行（ops#563）：六仓串行时小分页防截断与总时长
        # 互相挤压（实测串行 82 查询 238s）；仓间无共享状态
        # （pull/commit 缓存键含仓名、计数有锁、凭据线程级覆盖
        # 见 team_transport.set_thread_auth），并行后时长约等于
        # 最慢一仓。结果按 repos 原序合并、回退说明同序。
        def one(repo):
            try:
                return repo, self._build_snapshot_graphql(
                    repos=(repo,), now=now), ""
            except Exception as e:
                return repo, self._build_snapshot_rest(
                    repos=(repo,), now=now), \
                    f"{repo}: {type(e).__name__}: {e}"

        snap, fallbacks = {}, []
        if len(repos) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(repos)) as pool:
                results = list(pool.map(one, repos))
        else:
            results = [one(r) for r in repos]
        for _repo, part, fallback in results:
            snap.update(part)
            if fallback:
                fallbacks.append(fallback)
        self.last_fallback = "; ".join(fallbacks)
        # 混合回退补齐（ops#563 跟进）：单仓 REST 回退时
        # _ops_close_extras 只见单仓 snap，非 ops 仓已合入 PR
        # 关联 ops 单的 base_ref 补取缺席；合并后对全 snap
        # 再跑一次。评论已在位者跳过（见该函数），GraphQL
        # 仓 base_ref 已带回不重复取，只补缺席者。
        self._ops_close_extras(snap)
        return snap

    def build_open_snapshot(self, repos=XREPO_REPOS, deadline=None,
                            progress=None):
        """open 列表轻快照（by940528-sudo/muse-ops#379 板行 3832）：
        只取各仓 open 列表（每仓 1 请求），产出 {仓: {open_prs,
        open_issues, degraded}} 或 {仓: {error}}，形状为全量快照
        的子集，供只消费 open 面（number/title/updated_at）的
        查询面（team stuck zombie/stale_entity）用，不付 closed
        列表与逐 PR extras 的串行 REST 税。列表读法与条目形状
        复用 _list_issues/_pr_item 单点，不另拼口径。deadline 为
        time.monotonic() 时刻：到期后未读的仓标 error（预算
        unknown），不发起新请求；progress(repo) 每仓读前回调
        （分段进度）。单仓失败只标该仓 error，与全量同口径。"""
        import time as _time
        snap = {}
        for repo in repos:
            full = f"{OWNER}/{repo}"
            if deadline is not None and _time.monotonic() >= deadline:
                snap[repo] = {"error": "budget-exceeded: 时延预算耗尽，"
                                       "该仓 open 列表未读（unknown）"}
                continue
            if progress is not None:
                progress(repo)
            entry = {"open_prs": [], "open_issues": [], "degraded": []}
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
                entry["open_issues"] = [
                    {**self._pr_item(it),
                     "created_at": it.get("created_at") or ""}
                    for it in opened if "pull_request" not in it]
            except Exception as e:
                entry = {"error": f"{type(e).__name__}: {e}"}
            snap[repo] = entry
        return snap

    def _build_snapshot_rest(self, repos=XREPO_REPOS, now=None):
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
                     "issue_created_ats": {}, "issue_comments": {}, "pr_comments": {},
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
                    entry["issue_created_ats"][str(no)] = (
                        d.get("created_at") or "")
            except Exception as e:  # 单仓失败不拖垮整轮：标 error 待 planner 出声跳过
                entry = {"error": f"{type(e).__name__}: {e}"}
            snap[repo] = entry
        self._ops_close_extras(snap)
        self._pings_issue_comments_extras(snap)
        self._pr_verdict_extras(snap)
        self._merged_chain_extras(snap)
        self._pr_checks_extras(snap)
        return snap

    def _merged_chain_extras(self, snap):
        """已合入 PR verdict 链对账事实补齐（板行 3555，REST
        路径；GraphQL 路径同形字段随批量查询带回）：只补裁定
        后（derive.MERGE_AUDIT_EPOCH）合入者——历史合入不回溯。
        逐项失败记 comments=None＋degraded，planner 本轮跳过
        不判违规（证据不全不落行）。"""
        import derive as _derive
        for repo, entry in snap.items():
            if not entry or entry.get("error"):
                continue
            full = f"{OWNER}/{repo}"
            for pr in entry.get("merged_prs") or []:
                merged_epoch = _derive.parse_time(
                    pr.get("merged_at")) or 0
                if merged_epoch < _derive.MERGE_AUDIT_EPOCH:
                    continue
                n = pr.get("number")
                try:
                    d = self._pull(repo, n)
                    head_sha = (d.get("head") or {}).get("sha") or ""
                    if not head_sha:
                        raise RuntimeError("pulls 响应无 head sha")
                    pr["head_sha"] = head_sha
                    pr["base_ref"] = (d.get("base") or {}).get(
                        "ref") or pr.get("base_ref") or ""
                    cd = self._get(full, f"commits/{head_sha}") or {}
                    commit = cd.get("commit") or {}
                    pr["head_pushed_at"] = (
                        (commit.get("committer") or {}).get("date")
                        or (commit.get("author") or {}).get("date")
                        or "")
                    pr["head_commit_message"] = \
                        commit.get("message") or ""
                    merge_sha = d.get("merge_commit_sha") or ""
                    if merge_sha:
                        md = self._get(
                            full, f"commits/{merge_sha}") or {}
                        pr["merge_commit_message"] = (
                            (md.get("commit") or {}).get("message"))
                    else:
                        pr["merge_commit_message"] = None
                    files, page = [], 1
                    while True:
                        data = self._get(
                            full, f"pulls/{n}/files"
                                  f"?per_page={PER_PAGE}&page={page}")
                        if not isinstance(data, list):
                            raise RuntimeError("files 返回非 list")
                        files += [f.get("filename") or ""
                                  for f in data
                                  if isinstance(f, dict)]
                        if len(data) < PER_PAGE:
                            break
                        page += 1
                        if page > 30:
                            raise RuntimeError("改动文件超 3000")
                    pr["changed_files"] = files
                    pr["comments"] = [self._comment_item(c) for c in
                                      self._get_comments(full, n)]
                except Exception as e:
                    pr["comments"] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n} 已合入 verdict 链事实读取"
                        f"失败（{type(e).__name__}: {e}），对账本轮"
                        "跳过该 PR")

    def _pr_checks_extras(self, snap, known_heads=None):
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
        known_heads = known_heads or {}
        for repo, entry in snap.items():
            if not entry or entry.get("error"):
                continue
            full = f"{OWNER}/{repo}"
            # check-runs 每仓只探第一张（by940528-sudo/muse-ops#452）：令牌无 Checks
            # 权限是仓级事实，逐 PR 重试 403 是纯烧共享池；仅探针
            # 401/403（仓级无权限）才抑制本轮其余 PR 并记同一
            # 错误，权限恢复下轮探针即发现。404/5xx 等单 PR/
            # 瞬时错误不抑制，其余 PR 照常逐张尝试（与 worldio
            # 同口径）。探针成功（本仓 github.token）才逐张取。
            probe_error = None
            for pr in entry.get("open_prs") or []:
                n = pr.get("number")
                if n is None:
                    continue
                try:
                    d = self._pull(repo, n)
                    sha = (d.get("head") or {}).get("sha") or ""
                    if not sha:
                        raise RuntimeError("pulls 响应无 head sha")
                    known = known_heads.get((repo, n))
                    if known and known[0] == sha and known[1]:
                        ts = known[1]  # GraphQL 已给头时刻，免 commits
                    else:
                        ts = self._commit_ts(repo, sha)
                except Exception as e:
                    entry["pr_checks"][str(n)] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n} CI 状态读取失败"
                        f"（{type(e).__name__}: {e}），CI 红提醒"
                        f"本轮跳过该 PR")
                    continue
                checks, checks_error = None, ""
                if probe_error is not None:
                    entry["pr_checks"][str(n)] = {
                        "sha": sha, "ts": ts,
                        "mergeable_state": d.get("mergeable_state") or "",
                        "checks": None, "checks_error": probe_error}
                    _hb = (d.get("head") or {}).get("ref") or ""
                    if _hb:
                        entry["pr_checks"][str(n)]["head_branch"] = _hb
                    continue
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
                    if status in (401, 403):
                        probe_error = checks_error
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
                "updated_at": c.get("updated_at") or "",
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
                    d = self._pull(repo, n)
                    sha = (d.get("head") or {}).get("sha") or ""
                    if not sha:
                        raise RuntimeError("pulls 响应无 head sha")
                    ts = self._commit_ts(repo, sha)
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
        会漏掉最新的 B 级反馈与斜杠命令（证据面不全误判）。页数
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

    def _ops_close_extras(self, snap):
        """close_when/B 级提议的证据面补齐（仅 muse-ops，ops#305）：
        全部开放 ops 单 -> 补评论（B 级反馈、斜杠命令、评论请裁
        捕手 plan_ops_comment_escalation 同吃一面，ops#143）；
        显式关联 PR -> 补 base_ref（pr_merged 按 base_ref 判落地、
        回执写实际目标分支）。关联只认显式声明：PR 的 Closes
        全称/同仓机读行，或单机读头 close_when 点名的 PR 号；
        正文顺带提单号不关联（文本关联已删）。逐项失败只降级
        披露，评论读不到的单记 None、planner 本轮跳过该单；
        base 补取失败记 None（未知），已合入仍算落地证据。"""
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
        contract_named = []  # 机读头 close_when 点名一路，同样补 base
        for issue in ops.get("open_issues") or []:
            for repo, num in re.findall(
                    r"pr_merged\(by940528-sudo/([\w-]+)#(\d+)",
                    issue.get("body") or ""):
                pr = merged_by_key.get((repo, int(num)))
                if pr is not None:
                    candidates.add(issue.get("number"))
                    contract_named.append((repo, pr))
        candidates.discard(None)
        full = f"{OWNER}/muse-ops"
        for n in sorted(open_nums):
            if str(n) in (ops.get("issue_comments") or {}):
                continue  # 评论已由 GraphQL/先行 REST 补齐，不重取
            try:
                data = self._get_comments(full, n)
                ops["issue_comments"][str(n)] = [
                    self._comment_item(c) for c in data]
            except Exception as e:
                ops["issue_comments"][str(n)] = None
                ops["degraded"].append(
                    f"ops#{n} 评论读取失败（{type(e).__name__}: {e}），"
                    f"close_when 判读与评论请裁捕手本轮跳过该单")
        seen_pr = set()
        for repo, pr in ([(r, p) for r, p, _n in linked_prs]
                         + contract_named):
            key = (repo, pr.get("number"))
            if key in seen_pr or pr.get("base_ref"):
                continue
            seen_pr.add(key)
            try:
                d = self._pull(repo, pr["number"])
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


    # ---------- GraphQL 挪池路径（by940528-sudo/muse-ops#452） ----------
    _GQL_COMMENT_FIELDS = (
        "databaseId body createdAt updatedAt url authorAssociation "
        "author { login }")
    _GQL_ISSUE_FIELDS = (
        "id number title body createdAt updatedAt closedAt "
        "comments(first: 100) @include(if: $issueComments) "
        "{ totalCount pageInfo { hasNextPage endCursor } "
        "nodes { %s } }" % _GQL_COMMENT_FIELDS)
    _GQL_PR_FIELDS = (
        "id number title body createdAt updatedAt mergedAt closedAt "
        "headRefOid headRefName baseRefName "
        "commits(last: 1) { nodes { commit { committedDate } } } "
        "comments(first: 100) { totalCount "
        "pageInfo { hasNextPage endCursor } nodes { %s } }"
        % _GQL_COMMENT_FIELDS)
    _GQL_CLOSED_PR_FIELDS = (
        "id number title body createdAt updatedAt mergedAt closedAt "
        "baseRefName headRefOid "
        "commits(last: 1) { nodes { commit { committedDate message } } } "
        "mergeCommit { oid message } "
        "files(first: 100) { totalCount nodes { path } } "
        "comments(first: 100) { totalCount "
        "pageInfo { hasNextPage endCursor } nodes { %s } }"
        % _GQL_COMMENT_FIELDS)

    def _gql(self, query, variables):
        status, data = self._graphql(query, variables)
        if status != 200 or not isinstance(data, dict):
            raise RuntimeError(f"GraphQL -> {status}")
        if data.get("errors"):
            raise RuntimeError(
                f"GraphQL errors: {str(data['errors'])[:300]}")
        if not isinstance(data.get("data"), dict):
            raise RuntimeError("GraphQL 响应无 data")
        return data["data"]

    def _gql_connection(self, repo, kind, fields, issue_comments,
                        since_iso="", page_size=100):
        """一仓一连接分页取全（updated 降序）。closed 连接遇
        窗外条目即停分页；条目总数超上限抛错该仓回退 REST，
        不拿截断证据判读。page_size 按字段重量分档（ops#563）：
        带 comments/files 的重连接小页，防单响应过大中途截断。"""
        conn = {
            "openIssues": "issues(states: OPEN",
            "closedIssues": "issues(states: CLOSED",
            "openPrs": "pullRequests(states: OPEN",
            "closedPrs": "pullRequests(states: [MERGED, CLOSED]",
        }[kind]
        nodes, cursor = [], None
        max_pages = max(1, COMMENTS_MAX_PAGES * 100 // page_size)
        for _page in range(max_pages):
            after = ", after: $cursor" if cursor else ""
            uses_var = "$issueComments" in fields
            query = (
                "query($owner: String!, $name: String!"
                + (", $issueComments: Boolean!" if uses_var else "")
                + (", $cursor: String!" if cursor else "")
                + ") { repository(owner: $owner, name: $name) { "
                + kind + ": " + conn
                + f", first: {page_size}, orderBy: {{field: UPDATED_AT, "
                "direction: DESC}" + after + ") { totalCount "
                "pageInfo { hasNextPage endCursor } nodes { "
                + fields + " } } } }")
            variables = {"owner": OWNER, "name": repo}
            if uses_var:
                variables["issueComments"] = issue_comments
            if cursor:
                variables["cursor"] = cursor
            data = self._gql(query, variables)
            entry = ((data.get("repository") or {}).get(kind)
                     or {})
            batch = entry.get("nodes") or []
            nodes += batch
            page_info = entry.get("pageInfo") or {}
            if not page_info.get("hasNextPage"):
                return nodes
            if since_iso and batch and (
                    (batch[-1].get("updatedAt") or "") < since_iso):
                return nodes  # 降序已出窗，后页只会更旧
            cursor = page_info.get("endCursor")
            if not cursor:
                raise RuntimeError(f"{repo} {kind} 分页无 endCursor")
        raise RuntimeError(
            f"{repo} {kind} 超 {max_pages * page_size} 条分页上限")

    def _gql_comments_all(self, node):
        """节点评论分页取全；超限抛错由调用方记 None 跳过该单
        （证据面不全不判，同 REST 口径）。"""
        conn = node.get("comments") or {}
        out = list(conn.get("nodes") or [])
        page_info = conn.get("pageInfo") or {}
        pages = 1
        while page_info.get("hasNextPage"):
            if pages >= COMMENTS_MAX_PAGES:
                raise RuntimeError(
                    f"评论超 {COMMENTS_MAX_PAGES * 100} 条分页上限")
            query = (
                "query($id: ID!, $cursor: String!) { node(id: $id) { "
                "... on Issue { comments(first: 100, after: $cursor) "
                "{ pageInfo { hasNextPage endCursor } nodes { "
                + self._GQL_COMMENT_FIELDS + " } } } "
                "... on PullRequest { comments(first: 100, "
                "after: $cursor) { pageInfo { hasNextPage endCursor } "
                "nodes { " + self._GQL_COMMENT_FIELDS + " } } } } }")
            data = self._gql(query, {
                "id": node.get("id"),
                "cursor": page_info.get("endCursor")})
            conn = (data.get("node") or {}).get("comments") or {}
            out += conn.get("nodes") or []
            page_info = conn.get("pageInfo") or {}
            pages += 1
        return [self._gql_comment_item(c) for c in out]

    @staticmethod
    def _gql_comment_item(c):
        return {"id": c.get("databaseId"),
                "body": c.get("body") or "",
                "created_at": c.get("createdAt") or "",
                "updated_at": c.get("updatedAt") or "",
                "html_url": c.get("url") or "",
                "author_association": c.get("authorAssociation"),
                "author_login": (c.get("author") or {}).get("login")}

    def _build_snapshot_graphql(self, repos=XREPO_REPOS, now=None):
        """GraphQL 快照：形状与 REST 路径逐键同形。任一仓查询
        失败抛错由 build_snapshot 整轮回退 REST；逐项失败
        （评论分页、关联单补读）记 degraded/None 同 REST 口径。"""
        import ghsource
        if now is None:
            import time
            now = int(time.time())
        since_iso = datetime.fromtimestamp(
            now - MERGED_WINDOW_SEC, timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ")
        snap = {}
        known_heads = {}
        for repo in repos:
            issue_comments = repo in ("muse-ops", "muse-pings")
            open_issues = self._gql_connection(
                repo, "openIssues", self._GQL_ISSUE_FIELDS,
                issue_comments, page_size=25 if issue_comments else 100)
            closed_issues = [n for n in self._gql_connection(
                repo, "closedIssues", self._GQL_ISSUE_FIELDS,
                False, since_iso=since_iso, page_size=100)
                if (n.get("updatedAt") or "") >= since_iso]
            open_prs = self._gql_connection(
                repo, "openPrs", self._GQL_PR_FIELDS, False,
                page_size=25)
            closed_prs = [n for n in self._gql_connection(
                repo, "closedPrs", self._GQL_CLOSED_PR_FIELDS,
                False, since_iso=since_iso, page_size=25)
                if (n.get("updatedAt") or "") >= since_iso]
            entry = {"open_prs": [], "open_issues": [],
                     "merged_prs": [], "closed_prs": [],
                     "closed_issues": [], "issue_bodies": {},
                     "issue_states": {}, "issue_created_ats": {},
                     "issue_comments": {},
                     "pr_comments": {}, "pr_heads": {},
                     "pr_checks": {}, "degraded": []}
            for n in open_prs:
                entry["open_prs"].append({
                    "number": n.get("number"),
                    "title": n.get("title") or "",
                    "body": n.get("body") or "",
                    "created_at": n.get("createdAt") or "",
                    "updated_at": n.get("updatedAt") or "",
                    "merged_at": "",
                    "base_ref": n.get("baseRefName") or ""})
                commits = ((n.get("commits") or {}).get("nodes")
                           or [])
                ts = ""
                if commits:
                    ts = ((commits[-1].get("commit") or {})
                          .get("committedDate") or "")
                known_heads[(repo, n.get("number"))] = (
                    n.get("headRefOid") or "", ts,
                    n.get("headRefName") or "")
                try:
                    comments = self._gql_comments_all(n)
                except Exception as e:
                    entry["pr_comments"][str(n.get("number"))] = None
                    entry["degraded"].append(
                        f"{repo} PR #{n.get('number')} 评论读取失败"
                        f"（{type(e).__name__}: {e}），verdict 对账"
                        f"本轮跳过该 PR")
                    continue
                entry["pr_comments"][str(n.get("number"))] = comments
                if any("/verdict" in c["body"] for c in comments):
                    sha, ts, branch = known_heads[
                        (repo, n.get("number"))]
                    if sha:
                        head = {"sha": sha, "ts": ts}
                        if branch:
                            head["head_branch"] = branch
                        entry["pr_heads"][str(n.get("number"))] = head
                    else:
                        entry["pr_heads"][str(n.get("number"))] = None
                        entry["degraded"].append(
                            f"{repo} PR #{n.get('number')} 当前头"
                            f"读取失败（GraphQL 无 headRefOid），"
                            f"verdict 对账本轮跳过该 PR")
            for n in open_issues:
                entry["open_issues"].append({
                    "number": n.get("number"),
                    "title": n.get("title") or "",
                    "body": n.get("body") or "",
                    "merged_at": "", "base_ref": "",
                    "created_at": n.get("createdAt") or "",
                    "updated_at": n.get("updatedAt") or ""})
                if issue_comments:
                    try:
                        entry["issue_comments"][
                            str(n.get("number"))] = \
                            self._gql_comments_all(n)
                    except Exception as e:
                        entry["issue_comments"][
                            str(n.get("number"))] = None
                        entry["degraded"].append(
                            f"{repo}#{n.get('number')} 评论读取失败"
                            f"（{type(e).__name__}: {e}），本轮跳过"
                            f"该单")
            for n in closed_prs:
                item = {"number": n.get("number"),
                        "title": n.get("title") or "",
                        "body": n.get("body") or "",
                        "created_at": n.get("createdAt") or "",
                        "updated_at": n.get("updatedAt") or "",
                        "merged_at": n.get("mergedAt") or "",
                        "base_ref": n.get("baseRefName") or ""}
                entry["closed_prs"].append(item)
                if item["merged_at"]:
                    merged_item = dict(item)
                    # verdict 链对账事实（板行 3555）：只给裁定
                    # 后合入者填，历史合入不回溯对账。
                    import derive as _derive
                    merged_epoch = _derive.parse_time(
                        item["merged_at"]) or 0
                    if merged_epoch >= _derive.MERGE_AUDIT_EPOCH:
                        commits = ((n.get("commits") or {})
                                   .get("nodes") or [])
                        commit = (commits[-1].get("commit") or {}) \
                            if commits else {}
                        files = n.get("files") or {}
                        merged_item.update({
                            "head_sha": n.get("headRefOid") or "",
                            "head_pushed_at":
                                commit.get("committedDate") or "",
                            "head_commit_message":
                                commit.get("message") or "",
                            "merge_commit_message":
                                (n.get("mergeCommit") or {})
                                .get("message"),
                            "changed_files": [
                                f.get("path") or ""
                                for f in files.get("nodes") or []],
                            "changed_files_truncated":
                                (files.get("totalCount") or 0) > 100,
                        })
                        try:
                            merged_item["comments"] = \
                                self._gql_comments_all(n)
                        except Exception as e:
                            merged_item["comments"] = None
                            entry["degraded"].append(
                                f"{repo} PR #{n.get('number')} 已合入"
                                f"评论读取失败（{type(e).__name__}: "
                                f"{e}），verdict 链对账本轮跳过")
                    entry["merged_prs"].append(merged_item)
            for n in closed_issues:
                entry["closed_issues"].append({
                    "number": n.get("number"),
                    "title": n.get("title") or "",
                    "body": n.get("body") or "",
                    "created_at": n.get("createdAt") or "",
                    "updated_at": n.get("updatedAt") or "",
                    "merged_at": "", "base_ref": "",
                    "closed_at": n.get("closedAt") or ""})
            # merged PR 关联单正文/状态：先吃本仓列表已有事实，
            # 缺的（窗外关闭等）才 REST 逐个补读。
            by_number = {}
            for n in open_issues:
                by_number[n.get("number")] = (n.get("body") or "",
                                              "open",
                                              n.get("createdAt") or "")
            for n in closed_issues:
                by_number.setdefault(n.get("number"),
                                     (n.get("body") or "", "closed",
                                      n.get("createdAt") or ""))
            nums = []
            for pr in entry["merged_prs"]:
                nums += ghsource.linked_issue_numbers(pr["body"])
            for no in dict.fromkeys(nums):
                if no in by_number:
                    body, state, created = by_number[no]
                    entry["issue_bodies"][str(no)] = body
                    entry["issue_states"][str(no)] = state
                    entry["issue_created_ats"][str(no)] = created
                    continue
                try:
                    d = self._get(f"{OWNER}/{repo}",
                                  f"issues/{no}") or {}
                    entry["issue_bodies"][str(no)] = d.get("body") or ""
                    entry["issue_states"][str(no)] = d.get("state") or ""
                    entry["issue_created_ats"][str(no)] = (
                        d.get("created_at") or "")
                except Exception as e:
                    entry["degraded"].append(
                        f"{repo}#{no} 关联单读取失败"
                        f"（{type(e).__name__}: {e}），本轮跳过")
            snap[repo] = entry
        self._pr_checks_extras(snap, known_heads=known_heads)
        return snap
