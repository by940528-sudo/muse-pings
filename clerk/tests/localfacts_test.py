#!/usr/bin/env python3
"""localfacts 行为断言（ops#651 成员机零 REST 读）：
world facts 本地适配 gh 查询面、过期 fail-closed、
成员侧散读入口 grep 门（BRIEF/doctor 探针登记豁免）。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import gh  # noqa: E402
import localfacts  # noqa: E402

NOW = 1797669000
DOC = {
    "generated_at": NOW - 60,
    "facts": {
        "issues": [{"repo": "by940528-sudo/muse-ops", "number": 651,
                    "state": "open", "title": "[工具] 零 REST 读",
                    "body": "Agent: bai12\n审查者：pool\n",
                    "author": "bai0", "created_at": "2026-12-19T00:00:00Z",
                    "updated_at": "2026-12-19T01:00:00Z",
                    "url": "https://example/651"}],
        "prs": [{"repo": "by940528-sudo/muse-pings", "number": 264,
                 "state": "open", "title": "[bai12] stuck 证据锚",
                 "body": "Agent: bai12\n审查者：pool\n代次：板行 4688 gen=2\n",
                 "author": "bai12", "base_ref": "main",
                 "head_branch": "bai12/4688-evidence-anchor",
                 "head_sha": "c8e91c9610543c57ada9d3bed86d4ca911a56dbf",
                 "head_pushed_at": "2026-12-19T08:00:00Z",
                 "head_pusher": "bai12", "mergeable": "clean",
                 "merged_at": "", "created_at": "2026-12-19T07:00:00Z",
                 "updated_at": "2026-12-19T08:00:00Z",
                 "url": "https://example/264",
                 "verdicts": [{"value": "approve",
                               "head_sha": "c8e91c96",
                               "at": "2026-12-19T08:05:00Z",
                               "by": "bai6", "url": "https://example/c1"}],
                 "rework_done": [{"by": "bai12",
                                  "at": "2026-12-19T07:50:00Z",
                                  "url": "https://example/c0"}],
                 "changed_files": ["team", "teamlib.py"],
                 "checks": [{"name": "mech-gates", "status": "completed",
                             "conclusion": "success",
                             "head_sha": "c8e91c96", "id": 1,
                             "at": "2026-12-19T08:01:00Z",
                             "source": "check-runs", "url": ""}],
                 "checks_error": ""}],
        "branches": [{"repo": "by940528-sudo/muse-pings",
                      "branch": "bai12/4688-evidence-anchor",
                      "head_sha": "c8e91c96",
                      "head_pushed_at": "2026-12-19T08:00:00Z"}],
    },
}


class LocalFactsApiTest(unittest.TestCase):
    def setUp(self):
        self.lf = localfacts.LocalFacts(doc=DOC)

    def test_gh_pr_review_facts_local(self):
        pr = gh.pr_review_facts(self.lf.api, "pings#264", [])
        self.assertEqual(pr["head_sha"][:7], "c8e91c9")
        self.assertEqual(pr["author"], "bai12")
        self.assertEqual(pr["head_pusher"], "bai12")
        self.assertTrue(pr["machine_line_valid"])
        self.assertEqual(pr["changed_files"], ["team", "teamlib.py"])
        self.assertEqual([(v["value"], v["by"]) for v in pr["verdicts"]],
                         [("approve", "bai6")])
        self.assertEqual([e["by"] for e in pr["rework_done"]], ["bai12"])

    def test_gh_readiness_checks_local(self):
        pr = gh.pr_readiness_facts(self.lf.api, "pings#264", [])
        self.assertEqual(pr["checks"][0]["name"], "mech-gates")
        self.assertEqual(pr["mergeable_state"], "clean")

    def test_ref_status_local(self):
        # branch_pushed_at 已随 reap 迁出 gh.entity（ops#655），
        # 本件只钉 ref_status 本地读
        st = gh.ref_status(self.lf.api, "ops#651")
        self.assertEqual(st["state"], "open")
        self.assertFalse(st["is_pr"])

    def test_closed_at_transmitted_issue_and_pr_only(self):
        # 板行 5118：world facts closed_at 经 localfacts 到
        # ref_status 不丢失；PR 在册而 issue 不在时以
        # merged_at 补关闭时刻。
        doc = {"generated_at": NOW - 60, "facts": {
            "issues": [{"repo": "by940528-sudo/muse-ops",
                        "number": 499, "state": "closed",
                        "title": "老关单", "body": "",
                        "author": "",
                        "created_at": "2026-12-15T04:17:32Z",
                        "updated_at": "2026-12-15T08:11:15Z",
                        "closed_at": "2026-12-15T08:11:15Z",
                        "url": "https://example/499"}],
            "prs": [{"repo": "by940528-sudo/muse-pings",
                     "number": 257, "state": "closed",
                     "title": "已合入", "body": "", "author": "",
                     "base_ref": "main", "head_branch": "work/x",
                     "head_sha": "a" * 40, "head_pushed_at": "",
                     "head_pusher": "", "mergeable": "unknown",
                     "merged_at": "2026-12-19T06:58:14Z",
                     "created_at": "2026-12-19T00:00:00Z",
                     "updated_at": "2026-12-19T06:58:14Z",
                     "url": "https://example/257",
                     "verdicts": [], "rework_done": [],
                     "changed_files": [], "checks": [],
                     "checks_error": ""}],
            "branches": []}}
        lf = localfacts.LocalFacts(doc=doc)
        st = gh.ref_status(lf.api, "ops#499")
        self.assertEqual(st["closed_at"],
                         "2026-12-15T08:11:15Z")
        st = gh.ref_status(lf.api, "pings#257")
        self.assertTrue(st["merged"])
        self.assertEqual(st["closed_at"],
                         "2026-12-19T06:58:14Z")

    def test_missing_entity_404_not_pr(self):
        # ops#683：实体两面皆不在 facts 不是「已证非 PR」，是
        # 事实缺失——detail 版 (None, 带 generated_at 的原因)，
        # claim 据此 fail-closed；issue 在册的普通单仍 not_pr。
        pr, err = gh.pr_review_facts_detail(
            self.lf.api, "pings#999", [])
        self.assertIsNone(pr)
        self.assertIn("不在 world facts", err)
        self.assertIn(f"generated_at={NOW - 60}", err)
        pr, err = gh.pr_review_facts_detail(
            self.lf.api, "ops#651", [])
        self.assertTrue(pr["not_pr"])
        self.assertEqual(err, "")

    def test_write_rejected(self):
        with self.assertRaises(localfacts.LocalFactsError):
            self.lf.api("PUT", "by940528-sudo/muse-pings",
                        "pulls/264/merge", {})

    def test_unpublished_endpoint_rejected(self):
        with self.assertRaises(localfacts.LocalFactsError):
            self.lf.api("GET", "by940528-sudo/muse-ops",
                        "contents/spec/BRIEF.md?ref=main")


class PaginationTest(unittest.TestCase):
    """分页同 GitHub 语义（板行 4774，EXP-0011 钉行为）：
    列表端点按 page/per_page 切片，消费方 len<per_page
    退出循环收敛；≥100 条不重复不挂死。"""

    def _doc(self, prs=(), issues=()):
        return {"generated_at": NOW - 60,
                "facts": {"issues": list(issues), "prs": list(prs),
                          "branches": []}}

    def _pr(self, num, **kw):
        pr = {"repo": "by940528-sudo/muse-pings", "number": num,
              "state": "open", "title": f"pr{num}",
              "body": "Agent: bai12\n审查者：pool\n",
              "author": "bai12", "base_ref": "main",
              "head_branch": "work/x", "head_sha": "a" * 40,
              "head_pushed_at": "2026-12-19T08:00:00Z",
              "head_pusher": "bai12", "mergeable": "clean",
              "merged_at": "", "created_at": "2026-12-19T07:00:00Z",
              "updated_at": "2026-12-19T08:00:00Z",
              "url": f"https://example/{num}", "verdicts": [],
              "rework_done": [], "changed_files": [],
              "checks": [], "checks_error": ""}
        pr.update(kw)
        return pr

    def test_open_prs_over_100_pagination_converges(self):
        lf = localfacts.LocalFacts(doc=self._doc(
            prs=[self._pr(n) for n in range(1, 251)]))
        got, page = [], 1
        while True:  # 同 team _open_pr_facts 循环形态
            status, data = lf.api(
                "GET", "by940528-sudo/muse-pings",
                f"pulls?state=open&per_page=100&page={page}")
            self.assertEqual(status, 200)
            got += [d["number"] for d in data]
            if len(data) < 100:
                break
            page += 1
            self.assertLessEqual(page, 3)
        self.assertEqual(got, list(range(1, 251)))

    def test_changed_files_over_100_via_gh(self):
        files = [f"f{i}.py" for i in range(150)]
        lf = localfacts.LocalFacts(doc=self._doc(
            prs=[self._pr(264, changed_files=files)]))
        pr = gh.pr_review_facts(lf.api, "pings#264", [])
        self.assertEqual(pr["changed_files"], files)

    def test_comments_and_check_runs_paginate(self):
        verdicts = [{"value": "approve", "head_sha": "a" * 8,
                     "at": f"2026-12-19T08:{i % 60:02d}:00Z",
                     "by": "bai6", "url": ""} for i in range(120)]
        checks = [{"name": f"c{i}", "status": "completed",
                   "conclusion": "success"} for i in range(120)]
        lf = localfacts.LocalFacts(doc=self._doc(
            prs=[self._pr(264, verdicts=verdicts, checks=checks)]))
        st, page2 = lf.api("GET", "by940528-sudo/muse-pings",
                           "issues/264/comments?per_page=100&page=2")
        self.assertEqual((st, len(page2)), (200, 20))
        st, data = lf.api("GET", "by940528-sudo/muse-pings",
                          f"commits/{'a' * 40}/check-runs"
                          "?per_page=100&page=2")
        self.assertEqual(data["total_count"], 120)
        self.assertEqual(len(data["check_runs"]), 20)

    def test_issues_default_per_page_and_invalid_param(self):
        issues = [{"repo": "by940528-sudo/muse-ops", "number": n,
                   "state": "open", "title": "t", "body": "",
                   "author": "bai0",
                   "created_at": "2026-12-19T00:00:00Z",
                   "updated_at": "2026-12-19T01:00:00Z",
                   "url": ""} for n in range(1, 41)]
        lf = localfacts.LocalFacts(doc=self._doc(issues=issues))
        st, data = lf.api("GET", "by940528-sudo/muse-ops",
                          "issues?state=open")
        self.assertEqual(len(data), 30)  # GitHub 缺省 per_page
        st, data = lf.api("GET", "by940528-sudo/muse-ops",
                          "issues?state=open&page=2")
        self.assertEqual(len(data), 10)
        with self.assertRaises(localfacts.LocalFactsError):
            lf.api("GET", "by940528-sudo/muse-ops",
                   "issues?state=open&per_page=abc")


class ClaimFactsErrorReasonTest(unittest.TestCase):
    """ops#683 验收：world 过期 / PR 不在 facts / 端点未发布
    三类夹具，claim 拒绝文案分别可区分且含关键字段，
    fail-closed 不变（拒绝不落行由 dissolving 既有夹具钉）。"""

    def _claim_block(self, api):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader(
            "team_mod_localfacts", os.path.join(ROOT, "team"))
        spec = importlib.util.spec_from_loader(
            "team_mod_localfacts", loader)
        team = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(team)
        orig_api, orig_rows = team.localfacts.api, team._identity_rows
        team.localfacts.api = api
        team._identity_rows = lambda rows: []
        team._CLAIM_FRESH_CACHE.clear()
        try:
            return team._claim_fresh_block(
                "bai11", "pings#287",
                {"kind": "review", "id": "x", "subtype": "review"},
                [])
        finally:
            team.localfacts.api, team._identity_rows = \
                orig_api, orig_rows
            team._CLAIM_FRESH_CACHE.clear()

    def test_stale_world_reason(self):
        import json
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            def git(*args):
                subprocess.run(["git", "-C", d] + list(args),
                               check=True, capture_output=True,
                               env={**os.environ,
                                    "GIT_AUTHOR_NAME": "t",
                                    "GIT_AUTHOR_EMAIL": "t@t",
                                    "GIT_COMMITTER_NAME": "t",
                                    "GIT_COMMITTER_EMAIL": "t@t"})
            git("init", "-q")
            with open(os.path.join(d, "world.json"), "w") as f:
                json.dump({"generated_at": NOW - 9999,
                           "facts": {}}, f)
            git("add", "world.json")
            git("commit", "-qm", "world")
            git("update-ref", "refs/remotes/origin/world", "HEAD")
            localfacts.clear_cache()
            real_api = localfacts.api  # patch 前捕获，防自递归
            try:
                msg = self._claim_block(
                    lambda m, r, p, **k: real_api(
                        m, r, p, root=d))
            finally:
                localfacts.clear_cache()
        self.assertIn("事实现查失败", msg)
        self.assertIn("world 快照过期", msg)
        self.assertIn(f"generated_at={NOW - 9999}", msg)
        self.assertIn("年龄", msg)
        self.assertIn("不凭缺失放行", msg)

    def test_pr_not_in_facts_reason(self):
        lf = localfacts.LocalFacts(doc={
            "generated_at": NOW - 60,
            "facts": {"issues": [], "prs": [], "branches": []}})
        msg = self._claim_block(lf.api)
        self.assertIn("不在 world facts", msg)
        self.assertIn(f"generated_at={NOW - 60}", msg)
        self.assertIn("pings#287", msg)
        self.assertNotIn("快照过期", msg)

    def test_unpublished_endpoint_reason(self):
        lf = localfacts.LocalFacts(doc=DOC)
        def api(method, repo, path, **kw):
            # 真实未发布端点错误（localfacts 原文），经 pulls
            # 现查面抛出，验 claim 文案原样带出可区分。
            return lf.api("GET", repo,
                          "contents/spec/BRIEF.md?ref=main")
        msg = self._claim_block(api)
        self.assertIn("未发布端点", msg)
        self.assertIn("contents/spec/BRIEF.md", msg)
        self.assertNotIn("不在 world facts", msg)


class LoadWorldFailClosedTest(unittest.TestCase):
    def test_stale_world_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(localfacts.LocalFactsError):
                localfacts.load_world(root=d, now=NOW, fetch=False)


class SnapshotRootTest(unittest.TestCase):
    """快照子进程根目录（ops#682，EXP-0011 钉行为）：
    模块在非克隆（快照）目录时，TEAM_EXEC_ORIGIN/TEAM_CLONE
    指向克隆即可读 world；无原目录信息或 world 过期仍
    fail-closed，不凭缺失放行。"""

    def setUp(self):
        localfacts.clear_cache()
        self.addCleanup(localfacts.clear_cache)

    def _clone_with_world(self, doc):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CONFIG_SYSTEM": os.devnull}
        def git(*args):
            subprocess.run(["git", "-C", d, "-c", "user.name=t",
                            "-c", "user.email=t@example"] + list(args),
                           check=True, capture_output=True, env=env)
        git("init", "-q")
        with open(os.path.join(d, "world.json"), "w",
                  encoding="utf-8") as f:
            json.dump(doc, f)
        git("add", "world.json")
        git("commit", "-qm", "world")
        git("update-ref", "refs/remotes/origin/world", "HEAD")
        return d

    def _snapshot_env(self, **env):
        # 模块不在克隆内（快照目录）＋克隆指向 env 显式给定；
        # 未给的指向一律清除，隔离运行环境残留。
        snap = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, snap, True)
        full = {k: v for k, v in os.environ.items()
                if k not in ("TEAM_CLONE", "TEAM_EXEC_ORIGIN")}
        full.update(env)
        return (mock.patch.dict(os.environ, full, clear=True),
                mock.patch.object(
                    localfacts, "__file__",
                    os.path.join(snap, "localfacts.py")))

    def test_exec_origin_reads_world_from_snapshot(self):
        clone = self._clone_with_world(DOC)
        env_patch, file_patch = self._snapshot_env(
            TEAM_EXEC_ORIGIN=clone)
        with env_patch, file_patch:
            doc = localfacts.load_world(now=NOW, fetch=False)
        self.assertEqual(doc["generated_at"], DOC["generated_at"])
        self.assertEqual(
            [p["number"] for p in doc["facts"]["prs"]], [264])

    def test_team_clone_reads_world_from_snapshot(self):
        clone = self._clone_with_world(DOC)
        env_patch, file_patch = self._snapshot_env(
            TEAM_CLONE=clone, TEAM_EXEC_ORIGIN="/nonexistent")
        with env_patch, file_patch:
            doc = localfacts.load_world(now=NOW, fetch=False)
        self.assertEqual(doc["generated_at"], DOC["generated_at"])

    def test_no_origin_info_fail_closed(self):
        self._clone_with_world(DOC)  # 克隆存在但无指向信息
        env_patch, file_patch = self._snapshot_env()
        with env_patch, file_patch:
            with self.assertRaisesRegex(
                    localfacts.LocalFactsError, "根目录非 git 仓"):
                localfacts.load_world(now=NOW, fetch=False)

    def test_repo_without_world_distinguished(self):
        # 仓是真仓但无 origin/world：与根目录非仓分开报（4980）。
        clone = self._clone_with_world(DOC)
        subprocess.run(["git", "-C", clone, "update-ref", "-d",
                        "refs/remotes/origin/world"],
                       check=True, capture_output=True)
        with self.assertRaisesRegex(
                localfacts.LocalFactsError, "origin/world 未 fetch"):
            localfacts.load_world(root=clone, now=NOW, fetch=False)

    def test_stale_world_via_exec_origin_rejected(self):
        stale = {**DOC, "generated_at": NOW - 100000}
        clone = self._clone_with_world(stale)
        env_patch, file_patch = self._snapshot_env(
            TEAM_EXEC_ORIGIN=clone)
        with env_patch, file_patch:
            with self.assertRaisesRegex(
                    localfacts.LocalFactsError, "world 快照过期"):
                localfacts.load_world(now=NOW, fetch=False)


class MemberRestReadGrepGateTest(unittest.TestCase):
    """成员侧散读入口零命中：team/doorbell/inbox 不得直调
    transport GET；登记豁免两处——brief_info（ops#650 world
    带 brief 合入后改本地）与 doctor 仓权限探针（本义测 REST
    读权限，ops#641）。豁免集合只许变小（EXP-0014）。"""

    ALLOW = {"team": ["contents/{BRIEF_PATH}", "doctor_repo_probe"],
             "doorbell.py": [], "inbox.py": []}

    def test_no_member_rest_reads(self):
        for fname, allow in self.ALLOW.items():
            with open(os.path.join(ROOT, fname), encoding="utf-8") as f:
                lines = f.read().splitlines()
            for i, line in enumerate(lines, 1):
                if re.search(r'transport\.call_(api|root)\(\s*"GET"', line) \
                        or re.search(r'call\("GET"', line):
                    ctx = "\n".join(lines[max(0, i - 12):i + 2])
                    self.assertTrue(
                        any(a in ctx for a in allow),
                        f"{fname}:{i} 成员侧 REST 读未清零：{line.strip()}")


if __name__ == "__main__":
    unittest.main()
