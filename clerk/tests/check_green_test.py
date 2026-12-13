#!/usr/bin/env python3
"""check_green 谓词全量夹具（by940528-sudo/muse-ops#312，设计
§2.2/§4.3.4/§9 Phase 5 任务 1，板行 1499）。

覆盖：谓词真/假/unknown 全形态（绿/红/在跑/未出现/事实未取到/
头不符/同名重跑取最新/参数解析）；derive CI 红义务与合并门挂起；
worldio check-runs 精确读数、403 降级、world-ci 写回三形态合并；
worldbuild ci/<检查名>.json 写回文件集与受管命名空间。
用法：python3 clerk/tests/check_green_test.py [-v]"""
import base64
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import derive as D  # noqa: E402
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


class PredicateTest(unittest.TestCase):
    def ev(self, pred, facts):
        return D.eval_predicate(pred, facts, NOW)

    def test_green_red_pending(self):
        f = {"prs": [pr(checks=[check()])]}
        self.assertIs(self.ev(f"check_green(lint, {REPO}#1)", f)["value"],
                      True)
        f = {"prs": [pr(checks=[check(conclusion="failure")])]}
        got = self.ev(f"check_green(lint, {REPO}#1)", f)
        self.assertIs(got["value"], False)
        self.assertIn("红", got["reason"])
        f = {"prs": [pr(checks=[check(status="in_progress",
                                      conclusion="")])]}
        self.assertIsNone(self.ev(f"check_green(lint, {REPO}#1)", f)
                          ["value"])  # 在跑 unknown，不误判红/绿
        for concl in ("neutral", "skipped"):
            f = {"prs": [pr(checks=[check(conclusion=concl)])]}
            self.assertIs(self.ev(f"check_green(lint, {REPO}#1)", f)
                          ["value"], True, concl)

    def test_unknown_forms(self):
        # 未出现（写回前）
        f = {"prs": [pr(checks=[check(name="other")])]}
        got = self.ev(f"check_green(lint, {REPO}#1)", f)
        self.assertIsNone(got["value"])
        self.assertIn("未在当前头出现", got["reason"])
        # 事实未取到（403 无 Checks 权限）：不拿 mergeable clean 冒充
        f = {"prs": [pr(checks=None, checks_error="403",
                        mergeable="clean")]}
        got = self.ev(f"check_green(lint, {REPO}#1)", f)
        self.assertIsNone(got["value"])
        self.assertIn("403", got["reason"])
        # 读数头与当前头不符（旧头绿不算当前头绿）
        f = {"prs": [pr(checks=[check(head="9999999")])]}
        self.assertIsNone(self.ev(f"check_green(lint, {REPO}#1)", f)
                          ["value"])
        # PR 事实未取到 / 缺检查名
        self.assertIsNone(self.ev(f"check_green(lint, {REPO}#9)",
                                  {"prs": []})["value"])
        self.assertIsNone(self.ev(f"check_green({REPO}#1)",
                                  {"prs": [pr(checks=[check()])]})
                          ["value"])

    def test_rerun_latest_wins_and_kwargs_name(self):
        f = {"prs": [pr(checks=[
            check(conclusion="failure", at=OLD),
            check(conclusion="success", at=OLD + 600)])]}
        self.assertIs(self.ev(f"check_green(lint, {REPO}#1)", f)["value"],
                      True)
        f = {"prs": [pr(checks=[check(name="cross-repo-ci-lint")])]}
        self.assertIs(self.ev(
            f"check_green(name=cross-repo-ci-lint, {REPO}#1)", f)
            ["value"], True)
        self.assertIn("check_green", D.PREDICATES)
        self.assertIsNotNone(D.parse_predicate(
            f"check_green(lint, {REPO}#1)"))


class ObligationTest(unittest.TestCase):
    def run_derive(self, facts):
        return D.derive(facts, [], [], {}, NOW)

    def test_ci_red_rework_to_author(self):
        out = self.run_derive({"prs": [pr(
            checks=[check(conclusion="failure")],
            mergeable="unstable")]})
        red = [o for o in out["obligations"]
               if o["subtype"] == "ci-red"]
        self.assertEqual(len(red), 1)
        self.assertEqual(red[0]["kind"], "rework")
        self.assertEqual(red[0]["assignee"], "bai1")
        self.assertIn("lint", red[0]["evidence"])

    def test_mergeable_fallback_grace(self):
        # 精确读数缺失：unstable 且头龄过 20 分钟判红；未过不判。
        out = self.run_derive({"prs": [pr(
            checks=None, checks_error="403", mergeable="unstable",
            head_pushed_at=NOW - 3600)]})
        self.assertTrue(any(o["subtype"] == "ci-red"
                            for o in out["obligations"]))
        out = self.run_derive({"prs": [pr(
            checks=None, checks_error="403", mergeable="unstable",
            head_pushed_at=NOW - 60)]})
        self.assertFalse(any(o["subtype"] == "ci-red"
                             for o in out["obligations"]))

    def test_merge_ready_gate(self):
        approve = [{"value": "approve", "by": "bai3",
                    "head_sha": "abc1234", "at": OLD}]
        # approve + 全绿 -> merge-ready 不挂起
        out = self.run_derive({"prs": [pr(verdicts=approve,
                                          checks=[check()])]})
        mr = [o for o in out["obligations"]
              if o["subtype"] == "merge-ready"]
        self.assertEqual(len(mr), 1)
        self.assertFalse(mr[0]["suspended"])
        # approve + 红 -> merge-ready 挂起 + ci-red 返工并存
        out = self.run_derive({"prs": [pr(
            verdicts=approve,
            checks=[check(conclusion="failure")],
            mergeable="unstable")]})
        mr = [o for o in out["obligations"] + out["suspended"]
              if o["subtype"] == "merge-ready"]
        self.assertTrue(mr and all(o["suspended"] for o in mr))
        self.assertTrue(any(o["subtype"] == "ci-red"
                            for o in out["obligations"]))
        # approve + 在跑 -> 挂起等全绿
        out = self.run_derive({"prs": [pr(
            verdicts=approve,
            checks=[check(status="queued", conclusion="")])]})
        mr = [o for o in out["obligations"] + out["suspended"]
              if o["subtype"] == "merge-ready"]
        self.assertTrue(mr and all(o["suspended"] for o in mr))
        # 旧快照无 checks 面 -> 不挂起（既有行为不回归）
        legacy = pr(verdicts=approve)
        del legacy["checks"]
        out = self.run_derive({"prs": [legacy]})
        mr = [o for o in out["obligations"]
              if o["subtype"] == "merge-ready"]
        self.assertEqual(len(mr), 1)
        self.assertFalse(mr[0]["suspended"])


class CiStateHeadBindingTest(unittest.TestCase):
    """聚合面头绑定（返工三打回点）：旧头/无头写回与不可判读结论
    不落 green，合并门挂起、不误派 ci-red。"""

    def state(self, p):
        return D.ci_state(p, NOW)[0]

    def test_old_head_writeback_unknown(self):
        # 旧头 success：不判 green；旧头 failure：不判 green 也不
        # 误判 red（红是旧头的，不是当前头的）。
        self.assertEqual(self.state(pr(checks=[check(head="9999999")])),
                         "unknown")
        self.assertEqual(self.state(pr(checks=[
            check(head="9999999", conclusion="failure")])), "unknown")

    def test_headless_writeback_unknown(self):
        p = pr(checks=[check(head="")])
        self.assertEqual(self.state(p), "unknown")
        got = D.eval_predicate(f"check_green(lint, {REPO}#1)",
                               {"prs": [p]}, NOW)
        self.assertIsNone(got["value"])
        self.assertIn("未带 head_sha", got["reason"])

    def test_unreadable_conclusion_unknown(self):
        for concl in ("stale", "", "mystery"):
            self.assertEqual(
                self.state(pr(checks=[check(conclusion=concl)])),
                "unknown", concl)

    def test_mixed_current_green_plus_unbound_other_unknown(self):
        # 一名当前头绿、另一名只有旧头读数：聚合不落 green。
        self.assertEqual(self.state(pr(checks=[
            check(), check(name="shadow", head="9999999")])), "unknown")
        # 同名旧+当前头并存：认当前头最新跑，照常判绿/红。
        self.assertEqual(self.state(pr(checks=[
            check(head="9999999", conclusion="failure", at=OLD),
            check(at=OLD + 60)])), "green")

    def test_empty_checks_still_green(self):
        # checks=[] 精确读数判 green 沿文员既有口径，不改。
        self.assertEqual(self.state(pr(checks=[])), "green")

    def test_approve_old_head_success_suspends_merge_ready(self):
        approve = [{"value": "approve", "by": "bai3",
                    "head_sha": "abc1234", "at": OLD}]
        for checks in ([check(head="9999999")],          # 旧头绿
                       [check(head="")],                  # 无头绿
                       [check(conclusion="stale")],       # 不可判读
                       [check(conclusion="")]):
            out = D.derive({"prs": [pr(verdicts=approve,
                                       checks=checks)]}, [], [], {}, NOW)
            mr = [o for o in out["obligations"] + out["suspended"]
                  if o["subtype"] == "merge-ready"]
            self.assertTrue(mr and all(o["suspended"] for o in mr),
                            checks)
            self.assertFalse(any(o["subtype"] == "ci-red"
                                 for o in out["obligations"]), checks)


class CancelledSupersededTest(unittest.TestCase):
    """同名 cancelled 被 success 覆盖不判红（板行 2094 同步文员
    板行 2063 _ci_name_state 口径到 derive ci_state/check_green）：
    cancelled+success 两先后皆绿、cancelled 独存仍红、success 后
    failure 仍红、cancelled+同名在跑 pending。"""

    def ev(self, checks):
        p = pr(checks=checks)
        return (D.ci_state(p, NOW)[0],
                D.eval_predicate(f"check_green(lint, {REPO}#1)",
                                 {"prs": [p]}, NOW)["value"])

    def test_cancelled_and_success_both_orders_green(self):
        # cancelled 先、success 后（重跑回绿）
        self.assertEqual(self.ev([
            check(conclusion="cancelled", at=OLD),
            check(conclusion="success", at=OLD + 600)]),
            ("green", True))
        # success 先、cancelled 后（concurrency 取消重复跑，
        # 活例 by940528-sudo/muse-pings#99）：不判红
        self.assertEqual(self.ev([
            check(conclusion="success", at=OLD),
            check(conclusion="cancelled", at=OLD + 600)]),
            ("green", True))
        # 先后不明（同时刻无 id）：优先级兜底 success 覆盖
        self.assertEqual(self.ev([
            check(conclusion="cancelled", at=OLD),
            check(conclusion="success", at=OLD)]),
            ("green", True))

    def test_cancelled_alone_still_red(self):
        self.assertEqual(self.ev([check(conclusion="cancelled")]),
                         ("red", False))
        # cancelled + 另一名绿：聚合仍红、红项只报 cancelled 名
        p = pr(checks=[check(conclusion="cancelled"),
                       check(name="shadow")])
        self.assertEqual(D.ci_state(p, NOW), ("red", ["lint"]))

    def test_failure_after_success_still_red(self):
        self.assertEqual(self.ev([
            check(conclusion="success", at=OLD),
            check(conclusion="failure", at=OLD + 600)]),
            ("red", False))
        # success 后 failure 再 cancelled：硬失败在 success 后，
        # cancelled 不掩盖，仍红
        self.assertEqual(self.ev([
            check(conclusion="success", at=OLD),
            check(conclusion="failure", at=OLD + 300),
            check(conclusion="cancelled", at=OLD + 600)]),
            ("red", False))

    def test_cancelled_plus_running_pending(self):
        self.assertEqual(self.ev([
            check(conclusion="cancelled", at=OLD),
            check(status="in_progress", conclusion="",
                  at=OLD + 600)]),
            ("pending", None))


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
        # 按 pr 号对齐但头不符：挂上但谓词判 unknown（旧头绿不算）
        self.assertEqual(len(prs[(REPO, 2)]["checks"]), 1)
        self.assertIsNone(D.eval_predicate(
            f"check_green(other, {REPO}#2)",
            {"prs": [prs[(REPO, 2)]]}, NOW)["value"])
        # 精确读数同名优先，写回不覆盖
        prs[(REPO, 1)]["checks"] = [check(conclusion="failure")]
        worldio._merge_writeback(prs, entries)
        lint = [c for c in prs[(REPO, 1)]["checks"]
                if c["name"] == "lint"]
        self.assertEqual(len(lint), 1)
        self.assertEqual(lint[0]["conclusion"], "failure")

    def test_writeback_headless_not_current_head(self):
        # 无头写回按 pr 号挂载只作证据：谓词与聚合均 unknown，
        # 不退 mergeable_state=clean 落 green 绕合并门。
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
        self.assertIsNone(D.eval_predicate(
            f"check_green(lint, {REPO}#1)", {"prs": [p]}, NOW)["value"])
        self.assertEqual(D.ci_state(p, NOW)[0], "unknown")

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


class CiWritebackRoundTripTest(unittest.TestCase):
    """往返夹具（板行 2128，verdict 帖 7669362064 打回点 2）：
    同名多跑经 ci_files 写回 -> _writeback_entries/_merge_writeback
    读回后，ci_state 与 check_green 判读须与 derive 直读精确
    读数一致——写回面不许折叠丢有效结论。"""

    def roundtrip(self, checks):
        direct = pr(checks=checks)
        files = worldbuild.ci_files({"prs": [direct]}, NOW)
        entries = []
        for path, text in sorted(files.items()):
            entries += worldio._writeback_entries(
                REPO, "world/" + path, json.loads(text))
        back = pr(checks=None, checks_error="403")
        worldio._merge_writeback({(REPO, 1): back}, entries)
        return direct, back

    def assert_same(self, checks, state, value):
        direct, back = self.roundtrip(checks)
        for p in (direct, back):
            self.assertEqual(D.ci_state(p, NOW)[0], state)
            self.assertIs(D.eval_predicate(
                f"check_green(lint, {REPO}#1)",
                {"prs": [p]}, NOW)["value"], value)
        # 多跑条目一条不丢（精确重复除外，本组无重复）
        self.assertEqual(len(back["checks"]), len(checks))

    def test_success_cancelled_both_orders_green(self):
        # concurrency 活例形态：success 先、cancelled 后（旧折叠
        # 只剩 cancelled 写回判红），及反序，往返皆绿。
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="cancelled", rid=2, at=OLD + 60)],
            "green", True)
        self.assert_same(
            [check(conclusion="cancelled", rid=1, at=OLD),
             check(rid=2, at=OLD + 60)],
            "green", True)
        # 同时刻靠 id 判先后：id 须随写回往返保留
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="cancelled", rid=2, at=OLD)],
            "green", True)

    def test_cancelled_alone_and_hard_failure_red(self):
        self.assert_same(
            [check(conclusion="cancelled", rid=1)], "red", False)
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="failure", rid=2, at=OLD + 60)],
            "red", False)
        # success 后 failure 再 cancelled：硬失败不被取消掩盖
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="failure", rid=2, at=OLD + 60),
             check(conclusion="cancelled", rid=3, at=OLD + 120)],
            "red", False)
        # 同时刻 failure id 更大：往返靠 id 判红，不退兜底误判
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="failure", rid=2, at=OLD)],
            "red", False)

    def test_pending_and_unknown_roundtrip(self):
        # cancelled + 同名在跑 pending；success 后更新一跑在飞
        # pending，不抢先判绿（写回须保留在跑条目）
        self.assert_same(
            [check(conclusion="cancelled", rid=1, at=OLD),
             check(status="in_progress", conclusion="", rid=2,
                   at=OLD + 60)],
            "pending", None)
        self.assert_same(
            [check(rid=1, at=OLD),
             check(status="in_progress", conclusion="", rid=2,
                   at=OLD + 60)],
            "pending", None)
        # 不可判读结论不被旧绿掩盖，往返仍 unknown
        self.assert_same(
            [check(rid=1, at=OLD),
             check(conclusion="stale", rid=2, at=OLD + 60)],
            "unknown", None)

    def test_old_head_runs_do_not_pollute_current(self):
        # 旧头 failure at 更新与当前头 success 并存：全部保留后
        # 按头绑定仍判绿；只有旧头读数往返仍 unknown 不落 green
        self.assert_same(
            [check(rid=1, at=OLD),
             check(head="9999999", conclusion="failure", rid=2,
                   at=OLD + 9999)],
            "green", True)
        self.assert_same(
            [check(head="9999999", rid=1)], "unknown", None)
        self.assert_same(
            [check(head="", rid=1)], "unknown", None)


class WorldbuildCiTest(unittest.TestCase):
    def test_ci_files_and_managed(self):
        facts = {"prs": [pr(checks=[check(),
                                    check(name="a/b c")]),
                         pr(2, state="closed", checks=[check()]),
                         pr(3, checks=None)]}
        files = worldbuild.ci_files(facts, NOW)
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
        doc = json.loads(worldbuild.ci_files(facts, NOW)["ci/lint.json"])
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
        files, _result, digest = worldbuild.build_shadow(snap, NOW)
        self.assertIn("ci/lint.json", files)
        snap2 = json.loads(json.dumps(snap))
        snap2["facts"]["prs"][0]["checks"][0]["conclusion"] = "failure"
        _f2, _r2, digest2 = worldbuild.build_shadow(snap2, NOW)
        self.assertNotEqual(digest, digest2)  # 结论变哈希必变


if __name__ == "__main__":
    unittest.main()
