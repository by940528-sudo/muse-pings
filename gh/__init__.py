#!/usr/bin/env python3
"""gh — GitHub 客户端（连接器链）。

传输层 gh.transport（鉴权/打点账本/重定向/重试/ETag）、
整仓读与实体视图 gh.repo、Git Data 批量提交 gh.batch。
上层只调本包登记接口，不自拼 REST 读法。
"""
from . import batch, repo, transport
from .batch import GhError, batch_commit
from .repo import comments_view, issue_view, pr_view, repo_read

__all__ = [
    "batch", "repo", "transport",
    "GhError", "batch_commit",
    "comments_view", "issue_view", "pr_view", "repo_read",
]
