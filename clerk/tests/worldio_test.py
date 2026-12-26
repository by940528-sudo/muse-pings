#!/usr/bin/env python3
"""worldio 单测（by940528-sudo/muse-ops#293）：注入假 api 与临时
git 仓——REST 增量水位/边界去重/失败降级、仓清单注册表派生、
git 读板戳、快照哈希去重与 world 分支发布。
用法：python3 clerk/tests/worldio_test.py [-v]"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import schema  # noqa: E402
import teamlib  # noqa: E402
import gh
import worldio  # noqa: E402

REPO = "by940528-sudo/muse-ops"


def issue_item(n, updated, state="open", title="[bai1] 单", body="正文",
               closed_at=None):
    return {"number": n, "state": state, "title": title, "body": body,
            "created_at": "2026-12-12T00:00:00Z", "updated_at": updated,
            "closed_at": closed_at,
            "html_url": f"https://example.invalid/{n}",
            "user": {"login": "by940528-sudo"}}


def pr_item(n, updated, merged_at=None, state="open"):
    it = issue_item(n, updated, state=state, title="[bai2] 改动")
    it["pull_request"] = {"merged_at": merged_at}
    return it


class FakeApi:
    """按 (repo, path 前缀) 路由的假 api，记录全部调用。"""

    def __init__(self):
        self.calls = []
        self.items = []          # issues 列表全集（按 updated 升序）
        self.comments = []
        self.fail_list = False
        self.fail_pulls = False
        self.fail_commits = False
        self.mergeable_state = "clean"
        self.commit_message = ""

    def __call__(self, method, repo, path):
        self.calls.append((repo, path))
        base = path.split("?", 1)[0]
        if base == "issues":
            if self.fail_list:
                return 500, {"message": "boom"}
            since = ""
            for part in path.split("?", 1)[1].split("&"):
                if part.startswith("since="):
                    since = part[len("since="):]
            rows = [it for it in self.items
                    if not since or it["updated_at"] >= since]
            return 200, rows
        if base.startswith("issues/") and not base.endswith("/comments"):
            num = int(base.split("/")[1])
            for it in self.items:
                if it["number"] == num:
                    return 200, it
            return 404, {"message": "not found"}
        if base.endswith("/files"):
            return 200, [{"filename": "team"}]
        if base.startswith("pulls/"):
            if self.fail_pulls:
                return 500, {"message": "boom"}
            return 200, {"state": "open", "merged_at": None,
                         "mergeable_state": self.mergeable_state,
                         "head": {"sha": "abc1234def", "ref": "work/bai2/x"},
                         "base": {"ref": "main"}}
        if base.endswith("/check-runs"):
            return 200, {"total_count": 1, "check_runs": [{
                "name": "lint", "status": "completed",
                "conclusion": "success",
                "completed_at": "2026-12-13T01:05:00Z",
                "html_url": "https://example.invalid/check"}]}
        if base.startswith("contents/"):
            return 404, {"message": "no world-ci writeback"}
        if base.startswith("commits/"):
            if self.fail_commits:
                return 500, {"message": "boom"}
            return 200, {"commit": {"message": self.commit_message,
                                    "committer": {
                "date": "2026-12-13T00:30:00Z"}}}
        if base.endswith("/comments"):
            return 200, self.comments
        return 404, {"message": "not found"}


class FetchFactsTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.api.items = [issue_item(1, "2026-12-13T00:00:00Z"),
                          pr_item(2, "2026-12-13T01:00:00Z")]
        self.api.comments = [
            {"body": "[bai6] /verdict approve@abc1234 ｜ 好",
             "created_at": "2026-12-13T01:10:00Z",
             "user": {"login": "by940528-sudo"}},
            {"body": "普通评论", "created_at": "2026-12-13T01:11:00Z",
             "user": {"login": "by940528-sudo"}},
            {"body": "[bai2] rework 回执：正文已补齐，请复审",
             "created_at": "2026-12-13T01:12:00Z",
             "user": {"login": "by940528-sudo"}},
            {"body": "> [bai2] rework 回执（引用不算）",
             "created_at": "2026-12-13T01:13:00Z",
             "user": {"login": "by940528-sudo"}}]

    def fetch(self, prev=None):
        return gh.fetch_facts(self.api, prev=prev, repos=[REPO],
                                   now=1797100000)

    def test_first_pull_normalizes_and_meters(self):
        got = self.fetch()
        pr = got["facts"]["prs"][0]
        self.assertEqual(pr["repo"], REPO)
        self.assertEqual(pr["author"], "bai2")
        self.assertEqual(pr["head_sha"], "abc1234def")
        self.assertEqual(pr["base_ref"], "main")
        self.assertEqual(pr["mergeable"], "clean")
        self.assertEqual(pr["head_pushed_at"], "2026-12-13T00:30:00Z")
        self.assertEqual(pr["verdicts"], [{
            "value": "approve", "head_sha": "abc1234",
            "at": "2026-12-13T01:10:00Z", "by": "bai6"}])
        # 返工完成信号与 verdict 同批评论补取（ops#600）：
        # 作者回执入事实面，引用里的标记不算。
        self.assertEqual(pr["rework_done"], [{
            "by": "bai2", "at": "2026-12-13T01:12:00Z"}])
        self.assertEqual(got["facts"]["issues"][0]["body"], "正文")
        self.assertEqual(got["facts"]["branches"], [{
            "repo": REPO, "branch": "work/bai2/x",
            "head_sha": "abc1234def",
            "head_pushed_at": "2026-12-13T00:30:00Z"}])
        self.assertEqual(got["watermarks"][REPO], "2026-12-13T01:00:00Z")
        self.assertEqual(got["changed"], {"prs": 1, "issues": 1})
        # 计量：列表 1 + pulls 1 + files 1（大件判据，板行 3555）
        # + commits 1 + 评论 1 + check-runs 1（开放 PR 每轮刷，
        # ops#312）+ 写回目录 1
        self.assertEqual(got["rest"]["total"], 7)
        self.assertEqual(got["rest"]["by_kind"],
                         {"check-runs": 1, "comments": 1, "commits": 1,
                          "contents": 1, "issues": 1, "pulls": 2})
        self.assertEqual(pr["changed_files"], ["team"])
        self.assertEqual(pr["checks"][0]["name"], "lint")
        self.assertEqual(pr["checks"][0]["conclusion"], "success")
        self.assertEqual(got["facts"]["ci_writeback"], [])
        self.assertEqual(got["degraded"], [])

    def test_head_pusher_from_commit_message(self):
        # 板行 3462：头提交署名进事实面 head_pusher（作者
        # bai2、解冲突推头者 bai9 不同人）；无署名留空未知。
        self.api.commit_message = "merge main 解冲突\n\nAgent: bai9\n"
        pr = self.fetch()["facts"]["prs"][0]
        self.assertEqual(pr["author"], "bai2")
        self.assertEqual(pr["head_pusher"], "bai9")
        self.api.commit_message = "无署名提交"
        pr = self.fetch()["facts"]["prs"][0]
        self.assertEqual(pr["head_pusher"], "")

    def test_legacy_missing_head_pusher_force_supplement_once(self):
        # 板行 3470 必改 2：存量快照缺 head_pusher 键、增量列表
        # 不返回该 PR 时强制补取一次，补齐后下轮零补取。
        first = self.fetch()
        legacy = dict(first["facts"]["prs"][0])
        del legacy["head_pusher"]
        prev = {"facts": {"prs": [legacy], "issues": [],
                          "branches": []},
                "watermarks": first["watermarks"]}
        self.api.items = []
        self.api.calls.clear()
        got = self.fetch(prev=prev)
        self.assertIn("head_pusher", got["facts"]["prs"][0])
        prev2 = {"facts": got["facts"],
                 "watermarks": got["watermarks"]}
        self.api.calls.clear()
        self.fetch(prev=prev2)
        self.assertFalse(any(c[1].startswith("pulls/")
                             for c in self.api.calls))

    def test_legacy_missing_closed_at_full_list_backfill_once(self):
        # 板行 5118：存量已关单事实无 closed_at 键、增量水位
        # 已越过其 updated_at——本轮全量列表一次回填，下轮
        # 回增量（since 在场）且 closed_at 保留不丢。
        self.api.items = [
            issue_item(499, "2026-12-15T08:11:15Z", state="closed",
                       closed_at="2026-12-15T08:11:15Z")]
        legacy = {"repo": REPO, "number": 499, "state": "closed",
                  "created_at": "2026-12-15T04:17:32Z",
                  "updated_at": "2026-12-15T08:11:15Z",
                  "author": "", "title": "老关单", "url": "",
                  "body": ""}
        prev = {"facts": {"prs": [], "issues": [legacy],
                          "branches": []},
                "watermarks": {REPO: "2026-12-20T00:00:00Z"}}
        got = self.fetch(prev=prev)
        self.assertNotIn("since=", self.api.calls[0][1])
        fact = got["facts"]["issues"][0]
        self.assertEqual(fact["closed_at"],
                         "2026-12-15T08:11:15Z")
        self.api.calls.clear()
        got2 = self.fetch(prev={"facts": got["facts"],
                                "watermarks": got["watermarks"]})
        self.assertIn("since=", self.api.calls[0][1])
        self.assertEqual(got2["facts"]["issues"][0]["closed_at"],
                         "2026-12-15T08:11:15Z")

    def test_incremental_boundary_dedup_zero_supplement(self):
        first = self.fetch()
        prev = {"facts": first["facts"],
                "watermarks": first["watermarks"]}
        self.api.calls.clear()
        second = self.fetch(prev=prev)
        # since=水位-OVERLAP_SEC 重叠窗重读（world facts 漏收），
        # 但 updated_at 未变且补取已齐：零补取、零变更、事实
        # 恒等；只剩列表 1 + CI 刷新（check-runs 1 + 写回目录
        # 1，CI 完成不 bump updated_at）。
        self.assertEqual(len(self.api.calls), 3)
        self.assertIn("since=2026-12-13T00:45:00Z", self.api.calls[0][1])
        self.assertEqual(second["changed"], {"prs": 0, "issues": 0})
        self.assertEqual(second["facts"], first["facts"])
        self.assertEqual(second["rest"]["total"], 3)

    def test_overlap_window_recovers_list_lag_missed_entity(self):
        # 漏收实证：实体创建时列表短暂不可见、水位被同轮
        # 其他实体越过其 updated_at——纯水位 since 永不重读。
        # 重叠窗内下一轮必须补收（updated 早于水位、prev 无此
        # 实体），且水位不回退。
        first = self.fetch()
        prev = {"facts": first["facts"],
                "watermarks": first["watermarks"]}
        self.api.items.append(pr_item(3, "2026-12-13T00:59:00Z"))
        got = self.fetch(prev=prev)
        self.assertEqual(
            sorted(p["number"] for p in got["facts"]["prs"]), [2, 3])
        self.assertEqual(got["changed"], {"prs": 1, "issues": 0})
        self.assertEqual(got["watermarks"][REPO],
                         "2026-12-13T01:00:00Z")

    def test_wanted_backfills_entity_beyond_overlap(self):
        # 漏收自愈面：漏收已越过重叠窗（水位远在实体
        # updated 之后），板行 ref 差集 wanted 直读回填 PR 与
        # issue；已在 facts 的 wanted 零直读；不存在的 wanted
        # degraded 出声不冒充已补。
        self.api.items = [pr_item(9, "2026-12-13T01:00:00Z"),
                          issue_item(8, "2026-12-13T00:30:00Z")]
        prev = {"facts": {"prs": [], "issues": [], "branches": []},
                "watermarks": {REPO: "2026-12-20T00:00:00Z"}}
        got = gh.fetch_facts(self.api, prev=prev, repos=[REPO],
                             now=1797100000,
                             wanted=[(REPO, 9), (REPO, 8)])
        self.assertEqual([p["number"] for p in got["facts"]["prs"]],
                         [9])
        self.assertEqual(got["facts"]["prs"][0]["head_sha"],
                         "abc1234def")
        self.assertEqual(
            [i["number"] for i in got["facts"]["issues"]], [8])
        self.assertEqual(got["watermarks"][REPO],
                         "2026-12-20T00:00:00Z")
        self.assertEqual(got["degraded"], [])
        self.api.calls.clear()
        again = gh.fetch_facts(
            self.api,
            prev={"facts": got["facts"],
                  "watermarks": got["watermarks"]},
            repos=[REPO], now=1797100000,
            wanted=[(REPO, 9), (REPO, 8), (REPO, 404)])
        self.assertFalse(any(c[1] in ("issues/9", "issues/8")
                             for c in self.api.calls))
        self.assertTrue(any("#404" in d and "回填" in d
                            for d in again["degraded"]))

    def test_changed_entity_only_resupplemented(self):
        first = self.fetch()
        prev = {"facts": first["facts"],
                "watermarks": first["watermarks"]}
        self.api.items.append(issue_item(3, "2026-12-13T02:00:00Z",
                                         state="closed"))
        got = self.fetch(prev=prev)
        self.assertEqual(got["changed"], {"prs": 0, "issues": 1})
        closed = [i for i in got["facts"]["issues"] if i["number"] == 3][0]
        self.assertEqual(closed["body"], "")  # 已关单正文置空
        self.assertEqual(got["watermarks"][REPO], "2026-12-13T02:00:00Z")

    def test_list_failure_keeps_prev_and_watermark(self):
        first = self.fetch()
        prev = {"facts": first["facts"],
                "watermarks": first["watermarks"]}
        self.api.fail_list = True
        got = self.fetch(prev=prev)
        self.assertEqual(got["facts"], first["facts"])
        self.assertEqual(got["watermarks"], first["watermarks"])
        self.assertEqual(len(got["degraded"]), 1)
        self.assertIn("水位不推进", got["degraded"][0])

    def test_supplement_failure_holds_watermark_and_retries(self):
        self.api.fail_pulls = True
        got = self.fetch()
        pr = got["facts"]["prs"][0]
        self.assertEqual(pr["head_sha"], "")
        self.assertEqual(pr["mergeable"], "unknown")
        self.assertTrue(any("PR 详情读取失败" in d
                            for d in got["degraded"]))
        # 水位压到失败 PR 的 updated_at，下轮重读重试
        self.assertEqual(got["watermarks"][REPO], "2026-12-13T01:00:00Z")
        self.api.fail_pulls = False
        prev = {"facts": got["facts"], "watermarks": got["watermarks"]}
        retry = self.fetch(prev=prev)
        self.assertEqual(retry["facts"]["prs"][0]["head_sha"],
                         "abc1234def")
        self.assertEqual(retry["degraded"], [])

    def test_commits_failure_retries_and_recovers(self):
        # bai9 打回（pings#77 评论 7659835676）：头提交时刻补取
        # 失败后 updated_at 未变，旧 _pr_incomplete 不含
        # head_pushed_at，边界去重跳过、永不重试且 degraded 消失。
        self.api.fail_commits = True
        got = self.fetch()
        pr = got["facts"]["prs"][0]
        self.assertEqual(pr["head_sha"], "abc1234def")
        self.assertEqual(pr["head_pushed_at"], "")
        self.assertTrue(any("头提交时刻读取失败" in d
                            for d in got["degraded"]))
        self.assertEqual(got["watermarks"][REPO], "2026-12-13T01:00:00Z")
        self.api.fail_commits = False
        prev = {"facts": got["facts"], "watermarks": got["watermarks"]}
        retry = self.fetch(prev=prev)
        # updated_at 未变也必须重试补取并补齐、degraded 清空
        self.assertEqual(retry["changed"]["prs"], 1)
        self.assertEqual(retry["facts"]["prs"][0]["head_pushed_at"],
                         "2026-12-13T00:30:00Z")
        self.assertEqual(retry["facts"]["branches"][0]["head_pushed_at"],
                         "2026-12-13T00:30:00Z")
        self.assertEqual(retry["degraded"], [])

    def test_mergeable_unknown_open_retries_closed_does_not(self):
        # 开放 PR mergeable unknown＝GitHub 异步未算完：未齐，
        # 压水位+出声，下轮重试；已关 PR 恒 unknown，不算未齐，
        # 否则水位被永久压住。
        self.api.mergeable_state = "unknown"
        got = self.fetch()
        self.assertEqual(got["facts"]["prs"][0]["mergeable"], "unknown")
        self.assertTrue(any("补取未齐" in d and "mergeable" in d
                            for d in got["degraded"]))
        self.assertEqual(got["watermarks"][REPO], "2026-12-13T01:00:00Z")
        self.api.mergeable_state = "clean"
        prev = {"facts": got["facts"], "watermarks": got["watermarks"]}
        retry = self.fetch(prev=prev)
        self.assertEqual(retry["changed"]["prs"], 1)
        self.assertEqual(retry["facts"]["prs"][0]["mergeable"], "clean")
        self.assertEqual(retry["degraded"], [])
        # 已关（已合）PR：mergeable unknown 不重试、不出声
        self.api.items = [pr_item(2, "2026-12-13T01:00:00Z",
                                  merged_at="2026-12-13T01:30:00Z",
                                  state="closed")]
        self.api.mergeable_state = "unknown"
        closed = self.fetch()
        self.assertEqual(closed["facts"]["prs"][0]["mergeable"],
                         "unknown")
        self.assertEqual(closed["degraded"], [])
        self.api.calls.clear()
        prev = {"facts": closed["facts"],
                "watermarks": closed["watermarks"]}
        again = self.fetch(prev=prev)
        # 仅列表 + 写回目录（已关 PR 不刷 check-runs），零补取
        self.assertEqual(len(self.api.calls), 2)
        self.assertEqual(again["changed"], {"prs": 0, "issues": 0})

    def test_pr_incomplete_covers_each_supplemented_field(self):
        # 同类覆盖：成功补取必齐的字段逐个缺失都算未齐，
        # 不只修 head_pushed_at 个例。
        complete = {"state": "open", "head_sha": "abc",
                    "head_branch": "work/bai2/x", "base_ref": "main",
                    "head_pushed_at": "2026-12-13T00:30:00Z",
                    "mergeable": "clean", "verdicts": [],
                    "rework_done": [], "suspended_reviews": [],
                    "changed_files": ["team"],
                    "head_pusher": "bai2"}
        self.assertFalse(gh.sync._pr_incomplete(complete))
        for field, empty in [("head_sha", ""), ("head_branch", ""),
                             ("base_ref", ""), ("head_pushed_at", ""),
                             ("verdicts", None),
                             ("rework_done", None),
                             ("suspended_reviews", None),
                             ("changed_files", None),
                             ("mergeable", "unknown")]:
            pr = dict(complete, **{field: empty})
            self.assertTrue(gh.sync._pr_incomplete(pr), field)
            self.assertIn(field, gh.sync._pr_missing(pr))
        legacy = dict(complete); del legacy["head_pusher"]
        self.assertTrue(gh.sync._pr_incomplete(legacy))
        self.assertIn("head_pusher", gh.sync._pr_missing(legacy))
        # 存量快照缺 rework_done 键同判未齐强制补取（ops#600）
        legacy = dict(complete); del legacy["rework_done"]
        self.assertTrue(gh.sync._pr_incomplete(legacy))
        self.assertIn("rework_done", gh.sync._pr_missing(legacy))
        # 存量快照缺 suspended_reviews 键同判未齐（板行 4767）
        legacy = dict(complete); del legacy["suspended_reviews"]
        self.assertTrue(gh.sync._pr_incomplete(legacy))
        self.assertIn("suspended_reviews",
                      gh.sync._pr_missing(legacy))
        closed = dict(complete, state="closed", mergeable="unknown")
        self.assertFalse(gh.sync._pr_incomplete(closed))

    def test_repo_list_derives_from_registry(self):
        # reporeg import 时把注册表冻成派生 dict，运行期改
        # schema.REPO_REGISTRY 不再生效，故以真实注册表断言
        # 派生等值：注册表增仓而清单写死旧集即在此红。
        self.assertEqual(
            gh.repo_fulls(),
            [f"{schema.ACCOUNT_LOGIN}/{name}"
             for name, _short, _base in schema.REPO_REGISTRY])
        # 现行注册表全仓都在清单内（含 muse-math，ops#271 教训）
        self.assertIn("by940528-sudo/muse-math", gh.repo_fulls())


def git(root, *args):
    subprocess.run(["git", "-C", root] + list(args), check=True,
                   capture_output=True,
                   env={**os.environ,
                        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


class GitReadPublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        git(self.root, "init", "-q", "-b", "main")
        with open(os.path.join(self.root, "README.md"), "w") as f:
            f.write("x\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "main")
        git(self.root, "checkout", "-q", "--orphan", "board")
        git(self.root, "rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(self.root, "board"))
        row = {"id": 7, "owner": "bai1", "state": "doing",
               "blocked_by": [], "lease_until": 1797103600, "gen": 2,
               "ref": "ops#293", "title": "IO 适配层", "updated": 1797100000,
               "kind": "", "src": "", "due": 0, "holder": "", "meta": "",
               "branch": "work/bai1/ops293-worldio", "next": "", "wo": ""}
        with open(os.path.join(self.root, "board", "7.tsv"), "w") as f:
            f.write(teamlib.dump_row(row))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "board")
        git(self.root, "checkout", "-q", "--orphan", "stamps")
        git(self.root, "rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(self.root, "stamps"), exist_ok=True)
        with open(os.path.join(self.root, "stamps", "bai1.txt"), "w") as f:
            f.write("1797100000\nused_pct: 2\nquota_rem: 3683\n"
                    "reset_at: 2026-12-20 01:40 JST\nbrief_ver: 38\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "stamps")
        git(self.root, "checkout", "-q", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_board_and_stamps_via_git(self):
        rows, deg = worldio.read_board_git(self.root, ref="board",
                                           fetch=False)
        self.assertEqual(deg, [])
        self.assertEqual(rows[0]["id"], 7)
        self.assertEqual(rows[0]["branch"], "work/bai1/ops293-worldio")
        beats, deg = worldio.read_stamps_git(self.root, ref="stamps",
                                             fetch=False)
        self.assertEqual(deg, [])
        self.assertEqual(beats["bai1"]["at"], 1797100000)
        self.assertEqual(beats["bai1"]["used_pct"], 2)

    def test_read_board_only_board_branch(self):
        # ops#685 第三步：只读 board 分支，main 残留行不进
        # 活板（不双读、不兜底）。
        git(self.root, "checkout", "-q", "main")
        os.makedirs(os.path.join(self.root, "board"))
        row = {"id": 9, "owner": "bai1", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 9,
               "ref": "ops#685", "title": "main残留",
               "updated": 1797100999, "kind": "", "src": "",
               "due": 0, "holder": "", "meta": "", "branch": "",
               "next": "", "wo": ""}
        with open(os.path.join(self.root, "board", "9.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(row))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "main stray")
        git(self.root, "checkout", "-q", "board")
        with open(os.path.join(self.root, "board", "8.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(dict(
                row, id=8, title="孤儿独有", gen=3,
                state="doing")))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "orphan board")
        git(self.root, "checkout", "-q", "main")
        rows, deg = worldio.read_board_git(self.root, ref="board",
                                           fetch=False)
        self.assertEqual(deg, [])
        got = {r["id"]: r["title"] for r in rows}
        self.assertEqual(got, {7: "IO 适配层", 8: "孤儿独有"})

    def test_read_board_archived_stale_copy_not_resurrected(self):
        # 墓碑回归：board 面旧 ready gen1 副本已归档（gen2
        # done）不得进 world 活板；重开行（gen 高于归档
        # 版）保留。归档版只读候选子集。
        base = {"id": 9, "owner": "bai11", "state": "ready",
                "blocked_by": [], "lease_until": 0, "gen": 1,
                "ref": "ops#685", "title": "board面旧ready副本",
                "updated": 1797100000, "kind": "work", "src": "",
                "due": 0, "holder": "", "meta": "", "branch": "",
                "next": "", "wo": ""}
        git(self.root, "checkout", "-q", "board")
        with open(os.path.join(self.root, "board", "9.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(base))
        with open(os.path.join(self.root, "board", "10.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(dict(
                base, id=10, title="重开行", state="doing",
                gen=3, updated=1797100300)))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "board stale copy")
        git(self.root, "checkout", "-q", "--orphan", "archive")
        git(self.root, "rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(self.root, "board-archive"))
        for rid in (9, 10):
            with open(os.path.join(
                    self.root, "board-archive", f"{rid}.tsv"),
                    "w") as f:
                f.write(teamlib.dump_row(dict(
                    base, id=rid, state="done", gen=2,
                    updated=1797100200)))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "archive")
        git(self.root, "checkout", "-q", "main")
        rows, deg = worldio.read_board_git(self.root, ref="board",
                                           fetch=False)
        self.assertEqual(deg, [])
        got = {r["id"]: r["title"] for r in rows}
        self.assertNotIn(9, got)
        self.assertEqual(got[10], "重开行")

    def test_read_archived_board_subset_by_open_refs(self):
        # 板行 4456：归档子集只带 open 单名下行，供 derive
        # 待关判读；已关/无关单归档行不进快照。
        os.makedirs(os.path.join(self.root, "board-archive"))
        for rid, ref in ((4348, "ops#611"), (4349, "ops#999")):
            row = {"id": rid, "owner": "bai8", "state": "done",
                   "blocked_by": [], "lease_until": 0, "gen": 2,
                   "ref": ref, "title": "归档行",
                   "updated": 1797100000, "kind": "work",
                   "src": "", "due": 0, "holder": "", "meta": "",
                   "branch": "", "next": "", "wo": ""}
            with open(os.path.join(
                    self.root, "board-archive", f"{rid}.tsv"),
                    "w") as f:
                f.write(teamlib.dump_row(row))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "archive")
        rows, deg = worldio.read_archived_board_git(
            self.root, {"ops#611"}, ref="main")
        self.assertEqual(deg, [])
        self.assertEqual([r["id"] for r in rows], [4348])
        # 板行 4682：extra_ids 身份线索行不论 ref 已关都带回。
        rows, deg = worldio.read_archived_board_git(
            self.root, {"ops#611"}, ref="main", extra_ids={4349})
        self.assertEqual([r["id"] for r in rows], [4348, 4349])

    def test_assemble_identity_from_archived_rows(self):
        # 板行 4682（pings#257 形态）：verdict/返工/推头者
        # 线索行全已归档且 ref 为已关单——assemble 以活板＋
        # 归档并集反查补齐 by；真查不到者保留线索下轮重试
        # 并 degraded 明示身份未知。
        os.makedirs(os.path.join(self.root, "board-archive"))
        for rid, owner, kind, ref in (
                (4664, "bai3", "review", "pings#257"),
                (4615, "bai11", "review", "pings#257"),
                (4650, "bai11", "review", "pings#257"),
                (4061, "bai10", "decide", "ops#560")):
            row = {"id": rid, "owner": owner, "state": "done",
                   "blocked_by": [], "lease_until": 0, "gen": 1,
                   "ref": ref, "title": "归档行",
                   "updated": 1797100000, "kind": kind,
                   "src": "", "due": 0, "holder": "", "meta": "",
                   "branch": "", "next": "", "wo": ""}
            with open(os.path.join(
                    self.root, "board-archive", f"{rid}.tsv"),
                    "w") as f:
                f.write(teamlib.dump_row(row))
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "archive")
        git(self.root, "update-ref", "refs/remotes/origin/main",
            "main")
        # 归档住 archive 孤儿分支（ops#658）：夹具同树指过去。
        git(self.root, "update-ref", "refs/remotes/origin/archive",
            "main")
        git(self.root, "update-ref", "refs/remotes/origin/stamps",
            "stamps")
        git(self.root, "update-ref", "refs/remotes/origin/board",
            "board")
        pr = {"repo": "by940528-sudo/muse-pings", "number": 257,
              "state": "closed", "head_sha": "525cdc21",
              "head_pusher": "", "head_pusher_board_row": 4650,
              "verdicts": [{"value": "approve", "by": "",
                            "head_sha": "525cdc21",
                            "at": "2026-12-19T06:57:59Z",
                            "board_row": 4664},
                           {"value": "approve", "by": "",
                            "head_sha": "525cdc21",
                            "at": "2026-12-19T06:58:00Z",
                            "board_candidates": [[999999, True]]},
                           {"value": "approve", "by": "",
                            "head_sha": "525cdc21",
                            "at": "2026-12-19T06:58:30Z",
                            "board_candidates":
                                [[4061, False]]}],
              "rework_done": [{"by": "", "board_row": 4615,
                               "at": "2026-12-19T05:43:16Z"}]}
        prev = {"facts": {"prs": [pr], "issues": [],
                          "branches": []}, "watermarks": {}}
        snap = worldio.assemble_snapshot(
            FakeApi(), repo_root=self.root, prev=prev, repos=[],
            now=1797100000, git_fetch=False)
        got = snap["facts"]["prs"][0]
        self.assertEqual(got["verdicts"][0]["by"], "bai3")
        self.assertNotIn("board_row", got["verdicts"][0])
        self.assertEqual(got["rework_done"][0]["by"], "bai11")
        self.assertEqual(got["head_pusher"], "bai11")
        self.assertEqual(got["verdicts"][1]["by"], "")
        self.assertEqual(got["verdicts"][1]["board_row"], 999999)
        self.assertTrue(any("身份未知" in d and "999999" in d
                            for d in snap["degraded"]))
        # 板行 4725：只有引用行（裁定行 4061 owner bai10）
        # 的 verdict 不误认，身份未知 degraded 后清线索。
        self.assertEqual(got["verdicts"][2]["by"], "")
        self.assertNotIn("board_candidates",
                         got["verdicts"][2])
        self.assertTrue(any("引用" in d
                            for d in snap["degraded"]))
        self.assertTrue({4664, 4615, 4650} <= {
            r["id"] for r in snap["board_archived"]})

    def snapshot(self, title="IO 适配层"):
        rows, _ = worldio.read_board_git(self.root, ref="board",
                                         fetch=False)
        rows[0]["title"] = title
        snap = {"version": 1, "generated_at": 1797100000,
                "watermarks": {}, "facts": {"prs": [], "issues": [],
                                            "branches": []},
                "board": rows, "heartbeats": {}, "degraded": [],
                "rest": {"total": 1}}
        snap["content_hash"] = worldio.content_hash(snap)
        return snap

    def test_hash_ignores_volatile_fields(self):
        a = self.snapshot()
        b = dict(a, generated_at=1797199999, rest={"total": 99})
        self.assertEqual(worldio.content_hash(a),
                         worldio.content_hash(b))
        c = self.snapshot(title="变了")
        self.assertNotEqual(worldio.content_hash(a),
                            worldio.content_hash(c))

    def test_publish_dedup_writer_not_called(self):
        snap = self.snapshot()
        calls = []
        out = worldio.publish(snap, snap["content_hash"],
                              lambda files: calls.append(files))
        self.assertFalse(out["published"])
        self.assertEqual(calls, [])
        out = worldio.publish(snap, "0" * 64,
                              lambda files: calls.append(files))
        self.assertTrue(out["published"])
        self.assertEqual(json.loads(calls[0]["world.json"])
                         ["content_hash"], snap["content_hash"])

class AssembleArchiveFetchDegradedTest(unittest.TestCase):
    def test_archive_fetch_failure_enters_degraded(self):
        # archive fetch 失败不得静默用旧 origin/archive：与活板/
        # 戳 fetch 同口径进 degraded 出声。
        class _Sync:
            def as_dict(self):
                return {"facts": {"issues": [], "prs": []},
                        "watermarks": {}, "degraded": [], "rest": {}}
        orig = gh.Client.sync
        gh.Client.sync = lambda self, **kw: _Sync()
        try:
            with tempfile.TemporaryDirectory() as d:
                snap = worldio.assemble_snapshot(
                    None, repo_root=d, now=1797100000)
        finally:
            gh.Client.sync = orig
        self.assertTrue(
            any("归档 fetch origin archive 失败" in x
                for x in snap["degraded"]),
            snap["degraded"])


if __name__ == "__main__":
    unittest.main()
