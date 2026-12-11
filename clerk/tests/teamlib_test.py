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
        self.assertEqual(teamlib.make_ref("muse-exp", 15), "exp#15")
        self.assertEqual(teamlib.make_ref("muse-btc", 3), "btc#3")
        self.assertEqual(teamlib.make_ref("exp", 15), "exp#15")

    def test_parse_ref_legacy_normalized(self):
        self.assertEqual(teamlib.parse_ref("pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("issue-89"), ("trpg", 89))
        self.assertEqual(teamlib.parse_ref("muse-pings-pr-204"), ("pings", 204))
        self.assertEqual(teamlib.parse_ref("ops-issue-27"), ("ops", 27))
        self.assertEqual(teamlib.parse_ref("TRPG-muse-pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("pings#3"), ("pings", 3))
        self.assertEqual(teamlib.parse_ref("exp#15"), ("exp", 15))
        self.assertEqual(teamlib.parse_ref("btc#3"), ("btc", 3))
        self.assertEqual(teamlib.parse_ref("muse-exp-pr-15"), ("exp", 15))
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


class DutyTrioTest(unittest.TestCase):
    NOW = 1796889600  # 2026-12-10 17:00 JST
    RESET = "2026-12-14 20:44 JST"

    def meta(self, **kw):
        return {k: {"used_pct": str(v), "reset_at": self.RESET}
                for k, v in kw.items()}

    def test_trio_roles_and_order(self):
        m = self.meta(bai1=10, bai2=10, bai3=10, bai4=10, bai5=10, bai6=10)
        d = teamlib.duty_trio([], m, self.NOW)
        self.assertEqual([(r, n) for r, n, _ in d["roster"]],
                         [("值日", "bai3"), ("副值日一", "bai4"),
                          ("副值日二", "bai5")])

    def test_no_quota_skipped_and_deferred(self):
        m = self.meta(bai1=59, bai2=80, bai3=100, bai4=100, bai5=40, bai6=22)
        d = teamlib.duty_trio([], m, self.NOW)
        self.assertEqual([n for _, n, _ in d["roster"]],
                         ["bai5", "bai6", "bai1"])
        self.assertEqual([n for n, _ in d["skipped"]], ["bai3", "bai4"])

    def test_over_soft_line_skipped(self):
        # t≈3/7，√t≈0.65，used 80 超软档
        m = self.meta(bai1=10, bai2=10, bai3=80, bai4=10, bai5=10, bai6=10)
        d = teamlib.duty_trio([], m, self.NOW)
        self.assertEqual(d["roster"][0][1], "bai4")
        self.assertIn("超软档", d["skipped"][0][1])

    def test_unknown_kept_and_labeled(self):
        m = self.meta(bai1=10, bai2=10, bai4=10, bai5=10, bai6=10)
        m["bai3"] = {"used_pct": "unknown", "reset_at": "unknown"}
        d = teamlib.duty_trio([], m, self.NOW)
        self.assertEqual(d["roster"][0][1], "bai3")
        self.assertIn("unknown", d["roster"][0][2])

    def test_all_no_quota(self):
        m = self.meta(bai1=100, bai2=100, bai3=100, bai4=100, bai5=100,
                      bai6=100)
        lines = teamlib.duty_lines([], m, self.NOW)
        self.assertIn("无可用", lines[0])
        self.assertIn("挂 pool", lines[0])

    def test_bai0_and_pool_excluded_members_from_board(self):
        m = self.meta(bai1=10, bai2=10, bai3=10)
        m["bai0"] = {"used_pct": "10", "reset_at": self.RESET}
        rows = [{"owner": "bai4"}, {"owner": "pool"}]
        d = teamlib.duty_trio(rows, m, self.NOW)
        self.assertEqual(d["members"], ["bai1", "bai2", "bai3", "bai4"])

    def test_routing_line(self):
        m = self.meta(bai1=10, bai2=10, bai3=10, bai4=10, bai5=10, bai6=10)
        route = teamlib.duty_lines([], m, self.NOW)[1]
        for kw in ("默认指值日", "涉事", "副值日二", "丢活板池子不指人",
                   "一审制", "作者不自审", "一审通过由审查者合入",
                   "仅 TRPG-muse 与 muse-btc 有 dev→main", "由用户或 bai0 触发", "bai0 直审", "不走池审",
                   "更新游戏空间", "合入目标分支", "TRPG-muse 与 muse-btc 走 dev", "muse-ops、muse-pings、muse-exp 无 dev、PR 一审直合 main", "origin/main"):
            self.assertIn(kw, route)


class PresenceLineTest(unittest.TestCase):
    """ops#84 A：全员戳龄＋他人 ready/blocked 计数一行（纯呈现）。"""
    NOW = 1_800_000_000

    def row(self, owner, state="ready", blocked=None):
        return {"owner": owner, "state": state,
                "blocked_by": blocked or []}

    def test_ages_and_other_counts(self):
        stamps = {"bai0": self.NOW - 12 * 60, "bai1": self.NOW - 2 * 3600,
                  "bai5": self.NOW}
        rows = [self.row("bai1"), self.row("bai1"),
                self.row("bai3", "doing", [9]),
                self.row("bai5"),                     # 本人不计
                self.row("pool"),                     # 池不计
                self.row("bai2", "done", [9]),        # done 不计 blocked
                self.row("bai2", "ready", [9])]       # blocked 不计 ready
        line = teamlib.presence_line(rows, stamps, "bai5", self.NOW)
        self.assertIn("bai0 12m", line)
        self.assertIn("bai1 2.0h", line)
        self.assertIn("bai2 无戳", line)
        self.assertIn("bai5 0m", line)
        self.assertIn("他人 ready 2（bai1×2）", line)
        self.assertIn("blocked 2（bai2×1、bai3×1）", line)

    def test_empty_board(self):
        line = teamlib.presence_line([], {}, "bai5", self.NOW)
        self.assertIn("他人 ready 0／blocked 0", line)
        self.assertEqual(line.count("无戳"), len(teamlib.MEMBERS))


class MembersTest(unittest.TestCase):
    def test_bai7_is_member(self):
        # bai7 在静态回退名单内（边界层用）；成员判定正本是现算。
        self.assertIn("bai7", teamlib.MEMBERS)
        self.assertTrue(teamlib.valid_owner("bai7"))


class DeriveMembersTest(unittest.TestCase):
    """人员集合现算（2026-12-11 用户裁定，取代手工补名单）：名单外
    新代号带戳＋板行即自动入集，无需改任何名单。"""

    def rows(self):
        return [{"id": 1, "owner": "bai1"}, {"id": 2, "owner": "bai8"},
                {"id": 3, "owner": "pool"}, {"id": 4, "owner": "bai8"}]

    def test_newcomer_from_stamp_and_rows(self):
        m = teamlib.derive_members(self.rows(), {"bai1", "bai8"})
        self.assertIn("bai8", m)
        self.assertIn("bai1", m)
        self.assertEqual(m, sorted(set(m)))

    def test_newcomer_from_rows_only_and_stamp_only(self):
        self.assertIn("bai8", teamlib.derive_members(self.rows(), ()))
        self.assertIn("bai8", teamlib.derive_members([], {"bai8"}))

    def test_validators_accept_newcomer_with_derived_set(self):
        m = teamlib.derive_members(self.rows(), {"bai8"})
        self.assertTrue(teamlib.valid_owner("bai8", m))
        self.assertEqual(teamlib.checked_owner("bai8", m), ("bai8", False))
        # 不传现算集合时（边界回退）名单外代号仍判缺失——计划层必须传。
        self.assertEqual(teamlib.checked_owner("bai8"), ("bai0", True))

    def test_duty_members_same_derivation(self):
        meta = {"bai1": {}, "bai8": {}}
        d = teamlib.duty_members(self.rows(), meta)
        self.assertIn("bai8", d)
        self.assertNotIn("bai0", d)
        self.assertNotIn("pool", d)


class ArchiveTest(unittest.TestCase):
    NOW = 1_800_000_000

    def row(self, rid, state="done", age=25 * 3600):
        return {"id": rid, "owner": "bai1", "state": state,
                "blocked_by": [], "updated": self.NOW - age}

    def test_candidates_done_over_24h_only(self):
        rows = [self.row(1), self.row(2, age=3600),
                self.row(3, state="ready"), self.row(4, age=24 * 3600)]
        got = [r["id"] for r in teamlib.archive_candidates(rows, self.NOW)]
        self.assertEqual(got, [1])

    def test_next_id_never_reuses_archived(self):
        self.assertEqual(teamlib.next_row_id([self.row(3)], {9, 7}), 10)
        self.assertEqual(teamlib.next_row_id([], {9}), 10)
        self.assertEqual(teamlib.next_row_id([self.row(3)]), 4)

    def test_blocked_by_archived_is_resolved(self):
        by_id = {5: self.row(5), 6: self.row(6, state="ready")}
        self.assertTrue(teamlib.blocked_resolved([9], by_id, {9}))
        self.assertTrue(teamlib.blocked_resolved([5, 9], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([6], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([42], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved(["bai0"], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([], by_id, {9}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
