#!/usr/bin/env python3
"""gh.client — GitHub 读单点客户端与 Facts 读模型
（by940528-sudo/muse-ops#649）。

Client(api=None, graphql=None)：一个读会话。同进程缓存：
get/entity/comments/verdicts 同键重复读不重复发请求，
任一写（call_api 非 GET）清缓存防读到写前状态；底层
gh.transport 另有 ETag 条件请求（304 不重拉全量）。
sync(prev=None, ...) -> Facts：since 水位增量（gh.sync），
Facts.unknown_repos/degraded 明示读不到的仓，unknown
保持三值不冒充空。xrepo_snapshot/open_snapshot、source()
（事件源富化）、open_pr_facts/issue_fact（现查事实面）
同在此收口，调用方不再散拼 REST 读法。
"""
import threading

import schema as _facts

from . import entity as _entity
from . import source as _source
from . import sync as _sync
from . import transport
from . import xrepo as _xrepo


class Facts:
    """统一 Facts 读模型：prs/issues/branches 实体面 +
    watermarks 增量水位 + degraded/unknown 披露 + rest 计量。
    as_dict() 与 world 快照 facts 形状同构。"""

    def __init__(self, data):
        self._data = data or {}
        inner = self._data.get("facts") or self._data
        self.prs = inner.get("prs") or []
        self.issues = inner.get("issues") or []
        self.branches = inner.get("branches") or []
        self.watermarks = self._data.get("watermarks") or {}
        self.degraded = self._data.get("degraded") or []
        self.rest = self._data.get("rest") or {}

    @property
    def unknown_repos(self):
        """增量列表读不到（保留旧实体、水位未推进）的仓全名
        列表，gh.sync 结构化产出；空列表＝全仓确知。"""
        return list(self._data.get("unknown_repos") or [])

    def as_dict(self):
        return self._data


class Client:
    """GitHub 读会话：api 注入面 (method, repo, path, body=None)
    -> (status, data)，缺省 gh.transport.call_api。"""

    def __init__(self, api=None, graphql=None):
        self._api = api or transport.call_api
        self._graphql = graphql
        self._cache = {}
        self._lock = threading.Lock()
        # 任一经 gh.transport 的写（team/store/clerk 直调亦然）
        # 都失效本会话缓存，不只认 Client.call_api 的写。
        transport.register_write_listener(self.invalidate)

    # ---------- 基础调用与缓存 ----------
    def call_api(self, method, repo, path, body=None, **kw):
        if method.upper() != "GET":
            self.invalidate()
        return self._api(method, repo, path, body, **kw) \
            if kw or body is not None else self._api(method, repo, path)

    def invalidate(self):
        with self._lock:
            self._cache.clear()

    def _cached(self, key, fn):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        value = fn()
        if value is not None:  # unknown 不缓存，下个调用点可重试
            with self._lock:
                self._cache[key] = value
        return value

    def get(self, repo, path):
        """缓存 GET -> (status, data)；同进程同键重复读零请求，
        非 200 不缓存。"""
        key = ("get", repo, path)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        status, data = self._api("GET", repo, path)
        if status == 200:
            with self._lock:
                self._cache[key] = (status, data)
        return status, data

    # ---------- 单实体读模型 ----------
    def entity(self, ref):
        """ref 状态 dict；读不到 None（unknown）。"""
        return self.entity_detail(ref)[0]

    def entity_detail(self, ref):
        """(ref 状态 dict|None, 失败原文)；成功走同进程缓存，
        unknown 不缓存，下个调用点可重试。"""
        key = ("entity", ref)
        with self._lock:
            if key in self._cache:
                return self._cache[key], ""
        st, err = _entity.ref_status_detail(self._api, ref)
        if st is not None:
            with self._lock:
                self._cache[key] = st
        return st, err

    def comments(self, ref):
        return self._cached(
            ("comments", ref),
            lambda: _entity.entity_comments(self._api, ref))

    def verdicts(self, ref):
        return self._cached(
            ("verdicts", ref),
            lambda: _entity.entity_verdicts(self._api, ref))

    def pr_review(self, ref, board_rows=None):
        return self.pr_review_detail(ref, board_rows=board_rows)[0]

    def pr_review_detail(self, ref, board_rows=None):
        """(PR 评审事实|None, 底层原因)：拒绝文案须带原因的
        调用方（claim/merge）直调，fail-closed 口径不变
        。"""
        return _entity.pr_review_facts_detail(
            self._api, ref, board_rows=board_rows)

    def pr_readiness(self, ref, board_rows=None):
        return self.pr_readiness_detail(
            ref, board_rows=board_rows)[0]

    def pr_readiness_detail(self, ref, board_rows=None):
        """(PR 就绪事实|None, 底层原因)：ready 拒绝文案带
        原因。"""
        return _entity.pr_readiness_facts_detail(
            self._api, ref, board_rows=board_rows)

    def branch_pushed_at(self, branch, ref=""):
        return _entity.branch_pushed_at(self._api, branch, ref=ref)

    # ---------- 现查事实面（原 team 内散读收编） ----------
    def open_pr_facts(self):
        """注册表全仓 open PR 事实面 -> (prs, err)；任一仓
        读不到 err 非空（fail-closed，不凭缺失放行）。"""
        def fetch():
            prs = []
            # 只扫团队仓：组织仓不进快照/巡查面
            for name in _facts.REPO_NAMES:
                repo = _facts.repo_full_target(name)
                page = 1
                while True:
                    try:
                        status, data = self._api(
                            "GET", repo,
                            f"pulls?state=open&per_page=100&page={page}")
                    except Exception as e:
                        return None, f"{repo} open PR 现查失败（{e}）"
                    if status != 200 or not isinstance(data, list):
                        msg = (data.get("message")
                               if isinstance(data, dict) else "")
                        return None, (f"{repo} open PR 现查失败"
                                      f"（status={status}"
                                      + (f"：{msg}" if msg else "")
                                      + "）")
                    for pr in data:
                        if isinstance(pr, dict):
                            prs.append({
                                "repo": repo,
                                "number": pr.get("number"),
                                "state": pr.get("state"),
                                "merged_at": pr.get("merged_at"),
                                "title": pr.get("title") or "",
                                "body": pr.get("body") or ""})
                    if len(data) < 100:
                        break
                    page += 1
            return prs, None
        # 不在 Client 层缓存：team 侧 60 秒缓存为唯一口径，
        # 避免双层缓存陈旧叠加。
        return fetch()

    def issue_fact(self, ref):
        """目标单据现查事实 -> (issue_fact, err)，不缓存
        （claim 一次性进程，已关判断不吃旧状态）。"""
        parsed = _facts.parse_ref(ref or "")
        if parsed is None:
            return None, f"{ref} ref 不可解析"
        short, num = parsed
        repo = _facts.repo_full_target(short)
        try:
            with transport.auth_scope(_facts.repo_auth(repo)):
                status, data = self._api(
                    "GET", repo, f"issues/{num}")
        except Exception as e:
            return None, f"{repo}#{num} 单据现查失败（{e}）"
        if status != 200 or not isinstance(data, dict) \
                or data.get("state") not in ("open", "closed"):
            msg = (data.get("message")
                   if isinstance(data, dict) else "")
            return None, (f"{repo}#{num} 单据现查失败"
                          f"（status={status}"
                          + (f"：{msg}" if msg else "") + "）")
        return {"repo": repo, "number": num,
                "state": data.get("state"),
                "title": data.get("title") or "",
                "body": data.get("body") or ""}, None

    def issue_raw(self, repo, num):
        """单据原始 dict 现查 -> (data, err)；合同判读等
        需正文全形的调用方用，缓存同 get。"""
        status, data = self.get(repo, f"issues/{num}")
        if status != 200 or not isinstance(data, dict):
            return None, f"issues/{num} 现查失败（status={status}）"
        return data, None

    # ---------- 快照与增量 ----------
    def sync(self, prev=None, repos=None, owner=_sync.OWNER,
             now=None, **kw):
        """Facts 增量同步：prev 为上一份 Facts/dict，since
        水位只拉变更，未变更实体零补取。"""
        prev_dict = prev.as_dict() if isinstance(prev, Facts) else prev
        return Facts(_sync.fetch_facts(
            self._api, prev=prev_dict, repos=repos, owner=owner,
            now=now, **kw))

    def xrepo_snapshot(self, now=None):
        return self._cached(
            ("xrepo_snapshot", now),
            lambda: _xrepo.XRepoSource(
                self._api, graphql=self._graphql).build_snapshot(
                    now=now))

    def xrepo_open_snapshot(self, deadline=None, progress=None):
        return _xrepo.XRepoSource(
            self._api, graphql=self._graphql).build_open_snapshot(
                deadline=deadline, progress=progress)

    def source(self):
        return _source.GhSource(self._api)
