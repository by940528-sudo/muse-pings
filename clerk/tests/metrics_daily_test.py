#!/usr/bin/env python3
"""metrics_daily 单测（by940528-sudo/muse-ops#493 板行 3296）：
五项口径纯函数——空轮分人、义务延迟按种类与 censored、最老
未处理三类、补丁率计数（假 api/git 注入）、渲染 unknown 不
估算、缺页判定（已有页不重算）、worldbuild 新页不被去重挡。
用法：python3 clerk/tests/metrics_daily_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import metrics_daily as md  # noqa: E402
import worldbuild  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）

DAY = "2026-12-14"
START, END = md.day_bounds(DAY)


def row(owner="bai1", state="ready", blocked_by=(), **kw):
    r = {"id": 7, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "kind": "",
         "ref": "ops#1", "title": "活"}
    r.update(kw)
    return r


def ver(epoch, r, rid=7):
    return {"epoch": epoch, "row": r, "path": f"board/{rid}.tsv",
            "migration": False, "sha": "x", "subject": ""}


class EmptyRoundsTest(unittest.TestCase):
    def test_per_member_state_criterion(self):
        versions = {7: [ver(START - 100, row(owner="pool"))]}
        stamps = {"bai1": [{"epoch": START + 10},
                           {"epoch": START + 20}],
                  "bai0": [{"epoch": START + 30}]}
        out = md.empty_rounds(versions, stamps, START, END)
        # 名下无行 -> 空轮；池有可认领行 -> pool_nonempty 分层
        self.assertEqual(out["bai1"], {"stamps": 2, "empty": 2,
                                       "empty_pool_nonempty": 2})
        self.assertEqual(out["bai0"]["empty"], 1)

    def test_doing_row_not_empty(self):
        versions = {7: [ver(START - 100,
                            row(owner="bai1", state="doing"))]}
        stamps = {"bai1": [{"epoch": START + 10}]}
        out = md.empty_rounds(versions, stamps, START, END)
        self.assertEqual(out["bai1"]["empty"], 0)


class LatencyTest(unittest.TestCase):
    def test_by_kind_and_censored(self):
        versions = {
            1: [ver(START - 3600, row(kind="review"), 1),
                ver(START + 3600, row(kind="review",
                                      state="doing"), 1)],
            2: [ver(START - 100, row(kind="check"), 2)],
            3: [ver(START - 100, row(), 3),
                ver(START + 60, row(state="done"), 3)],
        }
        out = md.obligation_latency(versions, START, END)
        self.assertEqual(out["review"]["values"], [7200])
        self.assertEqual(out["check"]["censored"], 1)
        # ready 直接 done（未 doing）不计样本不计 censored
        self.assertNotIn("未标", out)

    def test_deleted_row_not_censored(self):
        gone = {"epoch": START + 10, "row": None,
                "path": "board/9.tsv", "migration": False,
                "sha": "x", "subject": ""}
        versions = {9: [ver(START - 100, row(kind="check"), 9),
                        gone]}
        out = md.obligation_latency(versions, START, END)
        self.assertEqual(out, {})

    def test_summary_rules(self):
        self.assertIn("原始值", md.latency_summary([60, 120]))
        s = md.latency_summary([3600 * i for i in range(1, 11)])
        self.assertIn("P50", s)
        self.assertIn("P90", s)
        self.assertEqual(md.latency_summary([]), "n=0")


class OldestTest(unittest.TestCase):
    def test_three_categories(self):
        versions = {
            1: [ver(START - 86400, row(owner="pool"), 1)],
            2: [ver(START - 2 * 86400,
                    row(owner="pool", blocked_by=(1,)), 2)],
            3: [ver(START - 3600, row(state="doing"), 3)],
            4: [ver(START - 9 * 86400, row(state="done"), 4)],
        }
        out = md.oldest_open(versions, END)
        self.assertEqual(out["ready_free"]["id"], 1)
        self.assertEqual(out["ready_blocked"]["id"], 2)
        self.assertEqual(out["doing"]["id"], 3)
        self.assertEqual(out["ready_free"]["age_sec"], 2 * 86400)


class PatchRateTest(unittest.TestCase):
    def test_commit_count_pagination_and_failure(self):
        def api(method, repo, path):
            if path.endswith("&page=1") or "&page=1&" in path \
                    or "page=1" == path.rsplit("&", 1)[-1]:
                return 200, [{}] * 100
            return 200, [{}] * 3
        self.assertEqual(
            md.commit_count(api, "muse-ops", START, END), 103)
        self.assertIsNone(md.commit_count(
            lambda *a: (403, {}), "muse-ops", START, END))
        self.assertIsNone(md.commit_count(None, "muse-ops",
                                          START, END))

    def test_patch_rate_unknown_when_api_down(self):
        pr = md.patch_rate(ROOT, lambda *a: (500, {}), END)
        self.assertIsNone(pr["brief_commits"])
        self.assertIsNone(pr["business_total"])


class RenderTest(unittest.TestCase):
    def test_unknown_not_estimated(self):
        data = {
            "empty_rounds": {"bai1": {"stamps": 4, "empty": 1,
                                      "empty_pool_nonempty": 0}},
            "latency": {"review": {"values": [7200],
                                   "censored": 2}},
            "oldest": {"ready_free": None, "ready_blocked": None,
                       "doing": None},
            "patch_rate": {"window_start": END - 7 * 86400,
                           "window_end": END, "brief_commits": None,
                           "tool": None,
                           "business": {"muse-trpg": None},
                           "business_total": None},
        }
        page = md.render_page(DAY, data, END + 60)
        for needle in ("# 每日五个数 2026-12-14", "25.0%",
                       "空轮词元 unknown", "bai0 词元构成",
                       "unknown——无分项词元数据源",
                       "BRIEF 版/周", "unknown", "基线"):
            self.assertIn(needle, page)


class MissingPagesTest(unittest.TestCase):
    def test_no_missing_no_recompute(self):
        now = END + 3600
        existing = set(md.complete_days(now))
        self.assertEqual(
            md.missing_pages("/nonexistent", None, now, existing),
            {})

    def test_first_run_only_yesterday_no_backfill(self):
        now = END + 3600
        self.assertEqual(md.want_days(now, set()), [DAY])
        # 有既有页：只回补首个既有页之后的缺页
        existing = {md.complete_days(now)[-3]}
        want = md.want_days(now, existing)
        self.assertEqual(want, md.complete_days(now)[-2:])

    def test_complete_days_excludes_today(self):
        days = md.complete_days(END + 3600, backfill=3)
        self.assertEqual(days[-1], DAY)
        self.assertEqual(len(days), 3)


class DailyPageReadFailureTest(unittest.TestCase):
    """pings#160 复核须修：读失败不冒充首跑覆盖既有页。"""

    def test_existing_daily_pages_raises_on_read_failure(self):
        with self.assertRaises(RuntimeError):
            md.existing_daily_pages(
                ROOT, "no-such-branch-3296")

    def test_fetch_failure_skips_generation_degraded(self):
        pages, msg = md.daily_pages_guarded(
            "/nonexistent", "world", None, END + 3600, fetch_rc=1)
        self.assertEqual(pages, {})
        self.assertIn("fetch 失败", msg)
        self.assertIn("跳过每日五个数生成", msg)


class WorldbuildDailyPageTest(unittest.TestCase):
    def test_daily_pages_in_fileset_not_managed(self):
        snap = {"version": 1, "generated_at": END,
                "content_hash": "abc", "watermarks": {},
                "degraded": [], "rest": {},
                "facts": {"prs": [], "issues": [], "branches": []},
                "board": [], "heartbeats": {}}
        files, _result, _digest = inbox.build_shadow(
            snap, END, daily_pages={f"metrics/{DAY}.md": "# 页\n"})
        self.assertEqual(files[f"metrics/{DAY}.md"], "# 页\n")
        # 非受管：次轮文件集无此页时发布保留不删
        self.assertFalse(
            worldbuild._is_managed(f"metrics/{DAY}.md"))
        self.assertTrue(
            worldbuild._DAILY_PAGE_RE.match(f"metrics/{DAY}.md"))


if __name__ == "__main__":
    unittest.main()
