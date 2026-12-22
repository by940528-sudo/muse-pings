#!/usr/bin/env python3
"""gh — GitHub 唯一客户端（by940528-sudo/muse-ops#649，
终稿第 9 条）。

读 GitHub 只此一处：鉴权/打点账本/重定向/重试/ETag 在
gh.transport，Facts 读模型与增量 sync 在 gh.sync/gh.client，
单实体读在 gh.entity，跨仓快照在 gh.xrepo，事件源富化在
gh.source，整仓读与实体视图在 gh.repo，Git Data 批量提交
在 gh.batch。同进程缓存与 unknown 三值口径见 gh.client。
上层只调本包登记接口，不自拼 REST 读法。
"""
from . import batch, client, entity, repo, source, sync, transport, xrepo
from .batch import GhError, batch_commit
from .client import Client, Facts
from .entity import (branch_pushed_at, entity_comments, entity_verdicts,
                     parse_rework_done, parse_verdict, pr_readiness_facts,
                     pr_readiness_facts_detail, pr_review_facts,
                     pr_review_facts_detail, ref_status, ref_status_detail,
                     ref_target,
                     verdicts_in_comments)
from .repo import comments_view, issue_view, pr_view, repo_read
from .source import (GhSource, close_when_pr_refs, linked_issue_numbers,
                     ops_linked_numbers)
from .sync import OWNER, RestMeter, fetch_facts, repo_fulls
from .transport import (auth_scope, call, call_api, call_graphql, call_root,
                        commit_gm_delta, delete_contents, download,
                        ensure_ledger_file, get_sha, last_rate_signal,
                        last_response_remaining, ledger_file,
                        peek_gm_delta, probe_core_reading, probe_counter_b_reading,
                        put_contents,
                        record_response, request_raw, response_message,
                        set_thread_auth, single_doc_readings,
                        gm_snapshot)
from .xrepo import PER_PAGE, XREPO_REPOS, XRepoSource

__all__ = [
    "batch", "client", "entity", "repo", "source", "sync", "transport",
    "xrepo", "GhError", "batch_commit", "Client", "Facts",
    "branch_pushed_at", "entity_comments", "entity_verdicts",
    "parse_rework_done", "parse_verdict", "pr_readiness_facts",
    "pr_readiness_facts_detail", "pr_review_facts",
    "pr_review_facts_detail", "ref_status", "ref_status_detail",
    "ref_target", "verdicts_in_comments",
    "comments_view", "issue_view", "pr_view", "repo_read",
    "GhSource", "close_when_pr_refs", "linked_issue_numbers",
    "ops_linked_numbers", "RestMeter", "fetch_facts", "repo_fulls",
    "auth_scope", "call", "call_api", "call_graphql", "call_root",
    "commit_gm_delta", "delete_contents", "download",
    "ensure_ledger_file", "get_sha", "last_rate_signal",
    "last_response_remaining", "ledger_file", "peek_gm_delta",
    "probe_core_reading", "probe_counter_b_reading", "put_contents",
    "record_response", "request_raw",
    "response_message", "set_thread_auth",
    "single_doc_readings", "gm_snapshot", "OWNER", "PER_PAGE",
    "XREPO_REPOS", "XRepoSource",
]
