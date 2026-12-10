#!/usr/bin/env python3
"""teamlib 共享库单测（ops #27 外部评审第五节）：ref 统一、板行新列
向后兼容、meta 编解码、戳统一形状、eligible/load 口径。
用法：python3 clerk/tests/teamlib_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamlib  # noqa: E402

NOW = 1796837700


def stamp(epoch, used=None, reset=None):
    d = {"epoch": epoch, "used_pct": used, "reset_at": reset,
         "quota_rem": None, "team_ver": None, "brief_ver": None,
         "round_gap": None, "raw": {}}
    return d


class T1Test(unittest.TestCase):
    def test_t1_one_hour(self):
        # 白 2026-12-10 亲示：戳龄 1 小时过期（配合 45m/15m 自适应周期）
        self.assertEqual(teamlib.T1_SEC, 60 * 60)
        self.assertTrue(teamlib.stamp_fresh({"bai5": stamp(NOW - 3599)}, "bai5", NOW))
        self.assertFalse(teamlib.stamp_fresh({"bai5": stamp(NOW - 3601)}, "bai5", NOW))


class RefTest(unittest.TestCase):
    def test_make_ref(self):
        self.assertEqual(teamlib.make_ref("muse-ops", 27), "ops#27")
        self.assertEqual(teamlib.make_ref("TRPG-muse", 101), "trpg#101")
        self.assertEqual(teamlib.make_ref("muse-pings", 3), "pings#3")
        self.assertEqual(teamlib.make_ref("ops", 27), "ops#27")

    def test_parse_ref_legacy_normalized(self):
        self.assertEqual(teamlib.parse_ref("pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("issue-89"), ("trpg", 89))
        self.assertEqual(teamlib.parse_ref("muse-pings-pr-204"), ("pings", 204))
        self.assertEqual(teamlib.parse_ref("ops-issue-27"), ("ops", 27))
        self.assertEqual(teamlib.parse_ref("TRPG-muse-pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("pings#3"), ("pings", 3))
        self.assertIsNone(teamlib.parse_ref("随便写写"))
        self.assertIsNone(teamlib.parse_ref(""))

    def test_normalize_ref(self):
        self.assertEqual(teamlib.normalize_ref("muse-pings-issue-3"), "pings#3")
        self.assertEqual(teamlib.normalize_ref("trpg#9"), "trpg#9")
        self.assertEqual(teamlib.normalize_ref("自由文本"), "自由文本")


class BoardTest(unittest.TestCase):
    def test_legacy_row_defaults(self):
        rows = teamlib.parse_board(
            "id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle\tupdated\n"
            "5\tbai4\tdoing\t#9\t\t2\tissue-89\t旧行\t123\n")
        r = rows[0]
        self.assertEqual(r["ref"], "trpg#89")  # 读入即规范化
        self.assertEqual((r["kind"], r["src"], r["due"], r["holder"], r["meta"]),
                         ("", "", 0, "", ""))
        self.assertEqual(r["blocked_by"], ["#9"])
        self.assertEqual(r["gen"], 2)

    def test_new_columns_roundtrip(self):
        text = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle"
                "\tupdated\tkind\tsrc\tdue\tholder\tmeta\n"
                "6\tbai4\tready\t\t\t1\tpings#3\t新行\t124\treview\tbai2"
                "\t1796900000\tbai4/ab12cd34\tchain=2\n")
        r = teamlib.parse_board(text)[0]
        self.assertEqual(r["kind"], "review")
        self.assertEqual(r["src"], "bai2")
        self.assertEqual(r["due"], 1796900000)
        self.assertEqual(r["holder"], "bai4/ab12cd34")
        self.assertEqual(teamlib.dump_row(r), text)

    def test_bad_line_collected_not_fatal(self):
        rows, bad = teamlib.parse_board_checked(
            "id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle\tupdated\n"
            "x\t坏行\n7\tbai1\tready\t\t\t1\tops#1\t好行\t1\n")
        self.assertEqual([r["id"] for r in rows], [7])
        self.assertEqual(len(bad), 1)

    def test_meta_codec(self):
        d = {"default": "若无异议；则行=动", "chain": "2"}
        s = teamlib.fmt_meta(d)
        self.assertEqual(teamlib.parse_meta(s), d)
        self.assertEqual(teamlib.fmt_meta({}), "")
        self.assertEqual(teamlib.parse_meta(""), {})

    def test_clean_field(self):
        self.assertEqual(teamlib.clean_field("a\tb\nc\rd"), "a b c d")


class StampTest(unittest.TestCase):
    def test_parse_stamp_unified(self):
        st = teamlib.parse_stamp(
            "1796837700\nused_pct: 54\nquota_rem: 4497\n"
            "reset_at: 2026-12-13 20:06 JST\nteam_ver: v8\nbrief_ver: 1\n"
            "round_gap: 900\n")
        self.assertEqual(st["epoch"], 1796837700)
        self.assertEqual(st["used_pct"], 54)
        self.assertEqual(st["reset_at"], 1797159960)
        self.assertEqual(st["team_ver"], "v8")
        self.assertEqual(st["raw"]["used_pct"], "54")

    def test_parse_stamp_old_and_bad(self):
        st = teamlib.parse_stamp("1796837700\n")
        self.assertIsNone(st["used_pct"])
        self.assertIsNone(teamlib.parse_stamp("not-a-stamp\n"))
        self.assertIsNone(teamlib.parse_stamp(""))


class AssignTest(unittest.TestCase):
    def test_load_counts_ready_and_doing(self):
        rows = [{"owner": "bai2", "state": "ready"},
                {"owner": "bai2", "state": "doing"},
                {"owner": "bai2", "state": "done"},
                {"owner": "bai3", "state": "ready"}]
        self.assertEqual(teamlib.load_count(rows, "bai2"), 2)

    def test_eligible_three_states(self):
        stamps = {"bai2": stamp(NOW - 60, 30, NOW + 400000),
                  "bai3": stamp(NOW - 60, None, None),
                  "bai5": stamp(NOW - 99999, 30, NOW + 400000),
                  "bai0": stamp(NOW - 60, 30, NOW + 400000)}
        self.assertEqual(teamlib.eligible("bai2", "bai4", "bai1", stamps, NOW), "ok")
        self.assertEqual(teamlib.eligible("bai3", "bai4", "bai1", stamps, NOW), "once")
        self.assertEqual(teamlib.eligible("bai5", "bai4", "bai1", stamps, NOW), "no")
        self.assertEqual(teamlib.eligible("bai0", "bai4", "bai1", stamps, NOW), "no")
        self.assertEqual(teamlib.eligible("bai4", "bai4", "bai1", stamps, NOW), "no")

    def test_pick_prefers_ok_over_once(self):
        rows = []
        stamps = {"bai3": stamp(NOW - 60, None, None),
                  "bai2": stamp(NOW - 60, 30, NOW + 400000)}
        name, status = teamlib.pick_assignee(rows, stamps, "bai4", "bai1", NOW)
        self.assertEqual((name, status), ("bai2", "ok"))
        name2, status2 = teamlib.pick_assignee(
            rows, {"bai3": stamps["bai3"]}, "bai4", "bai1", NOW)
        self.assertEqual((name2, status2), ("bai3", "once"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
