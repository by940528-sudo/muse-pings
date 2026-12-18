#!/usr/bin/env python3
"""CI 下架后判读夹具（by940528-sudo/muse-ops#473/#489，板行 3256）。

覆盖：derive 不再派 rework(ci-red)、merge-ready 不因 CI 状态
挂起、check_green 存量合同恒真（时间门仍在）、verdict 打回与
冲突义务保留；worldio/worldbuild CI 事实面（采集层未动）原夹具
保留。用法：python3 clerk/tests/check_green_test.py [-v]"""
import base64
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import worldbuild  # noqa: E402
import worldio  # noqa: E402

NOW = 1_800_000_000
OLD = NOW - 7200
REPO = "by940528-sudo/muse-ops"


def pr(num=1, **kw):
    base = {"repo": REPO, "number": num, "state": "open",
            "merged_at": None, "base_ref": "main",
            "head_sha": "abc1234def", "author": "bai1",
            "created_at": OLD, "head_pushed_at": OLD,
            "mergeable": "clean", "verdicts": [],
            "checks": [], "checks_error": ""}
    base.update(kw)
    return base


def check(name="lint", conclusion="success", status="completed",
          head="abc1234def", at=OLD, rid=None):
    c = {"name": name, "status": status, "conclusion": conclusion,
         "head_sha": head, "at": at, "source": "check-runs"}
    if rid is not None:
        c["id"] = rid
    return c


class CiOfflineTest(unittest.TestCase):
    """行为断言（EXP-0011：钉行为不钉形状）：CI 红/pending/
    unknown/事实缺失任一形态，都不产生 ci-red 义务、不挂起
    merge-ready；与 CI 无关的 rework/conflict 照常派生。"""

    RED = [{"name": "lint", "status": "completed",
            "conclusion": "failure", "head_sha": "abc1234def",
            "at": OLD, "source": "check-runs"}]

    def all_obs(self, p):
        # derive 返回结构以 derive_test 为准：义务在 inbox/pool
        r = D.derive({"prs": [p]}, [], [], {}, NOW, None)
        out = list(r.get("pool") or [])
        for v in (r.get("inbox") or {}).values():
            out += v
        return out

    def test_no_ci_red_any_form(self):
        forms = [
            pr(checks=self.RED),                       # 精确读数红
            pr(checks=None, checks_error="403",
               mergeable="unstable"),                  # 退路判红形态
            pr(checks=None, mergeable="blocked"),
            pr(checks=[{"name": "lint", "status": "in_progress",
                        "conclusion": "", "head_sha": "abc1234def"}]),
            pr(),                                      # 无 checks 面
        ]
        for p in forms:
            obs = self.all_obs(p)
            self.assertFalse(
                any(o.get("subtype") == "ci-red" for o in obs), p)
            self.assertFalse(
                any("CI 未过" in (o.get("evidence") or "")
                    for o in obs), p)

    def test_merge_ready_not_suspended_by_ci(self):
        v = [{"value": "approve", "by": "bai3",
              "head_sha": "abc1234", "at": OLD}]
        for p in (pr(checks=self.RED, verdicts=v),
                  pr(checks=None, mergeable="unstable", verdicts=v),
                  pr(checks=None, checks_error="403", verdicts=v)):
            obs = [o for o in self.all_obs(p)
                   if o.get("subtype") == "merge-ready"]
            self.assertEqual(len(obs), 1, p)
            self.assertFalse(obs[0].get("suspended"), p)
            self.assertNotIn("CI", obs[0].get("command") or "")

    def test_verdict_rework_and_conflict_kept(self):
        v = [{"value": "changes", "by": "bai3",
              "head_sha": "abc1234", "at": OLD}]
        obs = self.all_obs(pr(checks=self.RED, verdicts=v))
        self.assertTrue(any(o["kind"] == "rework" for o in obs))
        p = pr(checks=self.RED, mergeable="dirty",
               mergeable_since=NOW)
        r1 = D.derive({"prs": [p]}, [], [], {}, NOW, None)
        r2 = D.derive({"prs": [p]}, [], [], {}, NOW, r1["state"])
        self.assertTrue(any(o["kind"] == "conflict"
                            for o in r2["obligations"]))

    def test_check_green_compat_always_true(self):
        for p in (pr(checks=self.RED), pr(checks=None),
                  pr(checks=[])):
            got = D.eval_predicate(
                f"check_green(lint, {REPO}#1)", {"prs": [p]}, NOW)
            self.assertIs(got["value"], True, p)
        self.assertIn("check_green", D.PREDICATES)

    def test_check_green_time_gate_kept(self):
        # close_when 时间门（ops#467）：PR 不晚于单创建不采信，
        # 恒真不绕门。
        facts = {"prs": [pr(checks=self.RED, created_at=OLD)],
                 "issues": [{"repo": REPO, "number": 9,
                             "state": "open", "created_at": OLD + 60,
                             "author": "bai0"}]}
        got = D.eval_predicate(f"check_green(lint, {REPO}#1)", facts,
                               NOW, ctx=f"{REPO}#9",
                               gate_pr_evidence=True)
        self.assertIs(got["value"], False)


class WorldioChecksTest(unittest.TestCase):
    def test_fetch_checks_precise_and_403(self):
        def api_ok(method, repo, path):
            return 200, {"total_count": 1, "check_runs": [{
                "id": 42, "name": "lint", "status": "completed",
                "conclusion": "failure",
                "completed_at": "2026-12-13T01:05:00Z",
                "html_url": "https://example.invalid/c"}]}
        p = pr()
        worldio._fetch_checks(worldio.RestMeter(api_ok), p)
        self.assertEqual(p["checks"][0]["conclusion"], "failure")
        # id 保留供同名多跑判先后（板行 2063/2094）
        self.assertEqual(p["checks"][0]["id"], 42)
        self.assertEqual(p["checks"][0]["source"], "check-runs")
        self.assertEqual(p["checks_head_sha"], "abc1234def")

        def api_403(method, repo, path):
            return 403, {"message": "no checks permission"}
        p = pr()
        worldio._fetch_checks(worldio.RestMeter(api_403), p)
        self.assertIsNone(p["checks"])
        self.assertEqual(p["checks_error"], "403")

    def test_writeback_three_forms_merge(self):
        entries = []
        entries += worldio._writeback_entries(
            REPO, "world/ci/lint.json",
            {"check": "lint", "entries": [
                {"pr": 1, "head_sha": "abc1234def", "ok": True,
                 "at": "2026-12-13T01:00:00Z"}]})
        entries += worldio._writeback_entries(
            REPO, "world/ci/spec-consistency.json",
            {"ok": False, "checked_at": "2026-12-13T02:00:00Z",
             "source": {"sha": "abc1234def", "ref": "refs/heads/main"}})
        entries += worldio._writeback_entries(
            REPO, "world/ci/other.json",
            {"pr": 2, "head_sha": "zzz", "conclusion": "success"})
        prs = {(REPO, 1): pr(checks=None, checks_error="403"),
               (REPO, 2): pr(2, head_sha="yyy", checks=[])}
        worldio._merge_writeback(prs, entries)
        names = {c["name"]: c["conclusion"]
                 for c in prs[(REPO, 1)]["checks"]}
        self.assertEqual(names, {"lint": "success",
                                 "spec-consistency": "failure"})
        self.assertTrue(all(c["source"] == "writeback"
                            for c in prs[(REPO, 1)]["checks"]))
        # 按 pr 号对齐但头不符：事实面照挂；判读面 CI 已下架，
        # check_green 存量兼容恒真、不读此事实
        self.assertEqual(len(prs[(REPO, 2)]["checks"]), 1)
        self.assertIs(D.eval_predicate(
            f"check_green(other, {REPO}#2)",
            {"prs": [prs[(REPO, 2)]]}, NOW)["value"], True)
        # 精确读数同名优先，写回不覆盖
        prs[(REPO, 1)]["checks"] = [check(conclusion="failure")]
        worldio._merge_writeback(prs, entries)
        lint = [c for c in prs[(REPO, 1)]["checks"]
                if c["name"] == "lint"]
        self.assertEqual(len(lint), 1)
        self.assertEqual(lint[0]["conclusion"], "failure")

    def test_writeback_headless_not_current_head(self):
        # 无头写回按 pr 号挂载只作证据（事实面）；判读面 CI
        # 已下架，不再据此挂合并门。
        entries = worldio._writeback_entries(
            REPO, "world/ci/lint.json",
            {"check": "lint", "entries": [
                {"pr": 1, "ok": True, "at": "2026-12-13T01:00:00Z"}]})
        self.assertEqual(entries[0]["head_sha"], "")
        prs = {(REPO, 1): pr(checks=None, checks_error="403",
                              mergeable="clean")}
        worldio._merge_writeback(prs, entries)
        p = prs[(REPO, 1)]
        self.assertEqual(p["checks"][0]["head_sha"], "")
        self.assertIs(D.eval_predicate(
            f"check_green(lint, {REPO}#1)", {"prs": [p]}, NOW)["value"],
            True)

    def test_fetch_writeback_404_and_files(self):
        def api_404(method, repo, path):
            return 404, {"message": "not found"}
        deg = []
        self.assertEqual(worldio._fetch_writeback(
            worldio.RestMeter(api_404), REPO, deg), [])
        self.assertEqual(deg, [])  # 未写回不出声

        doc = {"check": "lint", "entries": [
            {"pr": 1, "head_sha": "abc", "conclusion": "success"}]}

        def api_files(method, repo, path):
            if path.startswith("contents/world/ci?"):
                return 200, [{"type": "file",
                              "path": "world/ci/lint.json"}]
            return 200, {"content": base64.b64encode(
                json.dumps(doc).encode()).decode()}
        got = worldio._fetch_writeback(
            worldio.RestMeter(api_files), REPO, deg)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["check"], "lint")
        self.assertEqual(deg, [])


class WorldbuildCiTest(unittest.TestCase):
    def test_ci_files_and_managed(self):
        facts = {"prs": [pr(checks=[check(),
                                    check(name="a/b c")]),
                         pr(2, state="closed", checks=[check()]),
                         pr(3, checks=None)]}
        files = inbox.ci_files(facts, NOW)
        self.assertIn("ci/lint.json", files)
        doc = json.loads(files["ci/lint.json"])
        self.assertEqual(doc["check"], "lint")
        self.assertEqual(len(doc["entries"]), 1)  # 已关 PR 不收
        self.assertEqual(doc["entries"][0]["pr"], 1)
        self.assertTrue(any(p.startswith("ci/a-b-c")
                            for p in files))
        self.assertTrue(worldbuild._is_managed("ci/lint.json"))
        self.assertFalse(worldbuild._is_managed("ci/sub/lint.json"))

    def test_ci_files_no_head_stamp(self):
        # 无头条目不替填 PR 当前头；旧头条目保留旧头；同 PR 同名
        # 多跑全部保留（板行 2128，不折叠）：当前头 success 与
        # at 更新的旧头 failure 并存，读回方按头绑定判读。
        facts = {"prs": [
            pr(checks=[check(head="")]),
            pr(2, checks=[check(head="9999999")]),
            pr(3, checks=[check(at=OLD),
                          check(head="9999999", at=OLD + 9999,
                                conclusion="failure")])]}
        doc = json.loads(inbox.ci_files(facts, NOW)["ci/lint.json"])
        by_pr = {}
        for e in doc["entries"]:
            by_pr.setdefault(e["pr"], []).append(e)
        self.assertEqual(by_pr[1][0]["head_sha"], "")
        self.assertEqual(by_pr[2][0]["head_sha"], "9999999")
        self.assertEqual(
            {(e["head_sha"], e["conclusion"]) for e in by_pr[3]},
            {("abc1234def", "success"), ("9999999", "failure")})
        self.assertTrue(all("_pr_head" not in e
                            for e in doc["entries"]))

    def test_build_shadow_includes_ci_and_hash_moves(self):
        snap = {"version": 1, "generated_at": NOW,
                "content_hash": "abc", "watermarks": {},
                "degraded": [], "rest": {},
                "facts": {"prs": [pr(checks=[check()])],
                          "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _result, digest = inbox.build_shadow(snap, NOW)
        self.assertIn("ci/lint.json", files)
        snap2 = json.loads(json.dumps(snap))
        snap2["facts"]["prs"][0]["checks"][0]["conclusion"] = "failure"
        _f2, _r2, digest2 = inbox.build_shadow(snap2, NOW)
        self.assertNotEqual(digest, digest2)  # 结论变哈希必变


if __name__ == "__main__":
    unittest.main()
