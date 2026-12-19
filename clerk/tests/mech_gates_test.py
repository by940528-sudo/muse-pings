#!/usr/bin/env python3
"""机械门禁行为断言：board schema lint 三种坏文件报红、合规
通过；体量灰名单变长红/变短过/名单外新超标红；注释出处门
新增单号注释红、灰名单只缩不增。断言钉行为（EXP-0011），
基线集合比对（EXP-0014）。"""
import hashlib
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gates"))
import schema  # noqa: E402
import mech_gates as gates  # noqa: E402


def board_text(**over):
    row = {"id": "4557", "owner": "bai12", "state": "doing",
           "blocked_by": "", "lease_until": "1797659139", "gen": "2",
           "ref": "ops#643", "title": "机械门禁", "updated": "1797655539",
           "kind": "work", "src": "", "due": "", "holder": "bai12/s1",
           "meta": "", "branch": "", "next": "", "wo": ""}
    row.update(over)
    return schema.BOARD_HDR + "\n" + "\t".join(
        row[c] for c in schema.BOARD_HDR.split("\t")) + "\n"


class BoardLintTest(unittest.TestCase):
    def test_compliant_passes(self):
        self.assertEqual(gates.lint_board_text("4557.tsv", board_text()), [])
        self.assertEqual(gates.lint_board_text(
            "1.tsv", board_text(id="1", owner="pool", state="ready",
                                kind="")), [])

    def test_wrong_column_count_red(self):
        text = board_text().rstrip("\n").rsplit("\t", 1)[0] + "\n"
        errs = gates.lint_board_text("4557.tsv", text)
        self.assertTrue(any("列数" in e for e in errs), errs)

    def test_bad_enum_red(self):
        for over in ({"state": "blocked"}, {"owner": "nobody"},
                     {"kind": "misc"}):
            errs = gates.lint_board_text("4557.tsv", board_text(**over))
            self.assertTrue(any("枚举非法" in e for e in errs),
                            (over, errs))

    def test_filename_id_mismatch_red(self):
        errs = gates.lint_board_text("9999.tsv", board_text())
        self.assertTrue(any("文件名 id" in e for e in errs), errs)
        self.assertTrue(gates.lint_board_text("row.tsv", board_text()))

    def test_current_board_green(self):
        self.assertEqual(gates.lint_board(ROOT), [])


def measured(files=None, funcs=None):
    return {"files": files or {}, "functions": funcs or {}}


class SizeGateTest(unittest.TestCase):
    BASE = measured({"big.py": 1500}, {"big.py:f": 200})

    def test_graylist_unchanged_passes(self):
        self.assertEqual(gates.check_sizes(self.BASE, self.BASE), [])

    def test_graylist_growth_red(self):
        cur = measured({"big.py": 1500}, {"big.py:f": 201})
        errs = gates.check_sizes(cur, self.BASE)
        self.assertTrue(any("变长" in e for e in errs), errs)
        cur = measured({"big.py": 1501}, {"big.py:f": 200})
        self.assertTrue(gates.check_sizes(cur, self.BASE))

    def test_graylist_shrink_passes_with_baseline_lowered(self):
        cur = measured({"big.py": 1400}, {"big.py:f": 150})
        self.assertEqual(gates.check_sizes(cur, cur, self.BASE), [])
        # 变短但未同批降基线：棘轮报红，提示降基线
        errs = gates.check_sizes(cur, self.BASE)
        self.assertTrue(any("降到实测值" in e for e in errs), errs)

    def test_new_over_limit_outside_graylist_red(self):
        cur = measured({"big.py": 1500, "new.py": 1001},
                       {"big.py:f": 200, "new.py:g": 121})
        errs = gates.check_sizes(cur, self.BASE)
        self.assertEqual(len([e for e in errs if "不在灰名单" in e]), 2)

    def test_stale_baseline_entry_red(self):
        errs = gates.check_sizes(measured(), self.BASE)
        self.assertEqual(len([e for e in errs if "删行" in e]), 2)

    def test_baseline_raise_or_new_entry_vs_base_red(self):
        raised = measured({"big.py": 1600}, {"big.py:f": 200})
        errs = gates.check_sizes(raised, raised, self.BASE)
        self.assertTrue(any("基线被抬高" in e for e in errs), errs)
        added = measured({"big.py": 1500, "x.py": 1001},
                         {"big.py:f": 200})
        errs = gates.check_sizes(added, added, self.BASE)
        self.assertTrue(any("新增条目" in e for e in errs), errs)

    def test_baseline_rename_move_not_new_entry(self):
        # 搬家/改名登记后 base 比对不误报新增，数值抬高仍红（ops#653）
        old = measured({}, {"clerk/clerk_routing.py:main": 300})
        cur = measured({}, {"reconciler/entry.py:main": 279})
        self.assertEqual(gates.check_sizes(cur, cur, old), [])
        raised = measured({}, {"reconciler/entry.py:main": 301})
        errs = gates.check_sizes(raised, raised, old)
        self.assertTrue(any("基线被抬高" in e for e in errs), errs)

    def test_baseline_merge_entry_within_predecessor_sum(self):
        # 合并登记（schema.py＝facts+boardsnap+boardhist）：上限为
        # 前身之和 1026+76+388，合并后总量只许缩、超上限仍红
        old = measured({"facts.py": 1026}, {})
        cur = measured({"schema.py": 1470}, {})
        self.assertEqual(gates.check_sizes(cur, cur, old), [])
        raised = measured({"schema.py": 1491}, {})
        errs = gates.check_sizes(raised, raised, old)
        self.assertTrue(any("合并上限" in e for e in errs), errs)

    def test_baseline_merge_entry_ratchets_after_landing(self):
        # 合并已落 base（schema.py 条目已在 base 基线、前身
        # 条目已消失）后按新条目本身棘轮：不增即绿，抬高
        # 仍红——不许再按前身之和把存量误判为抬高。
        old = measured({"schema.py": 1466}, {})
        cur = measured({"schema.py": 1466}, {})
        self.assertEqual(gates.check_sizes(cur, cur, old), [])
        raised = measured({"schema.py": 1467}, {})
        errs = gates.check_sizes(raised, raised, old)
        self.assertTrue(any("合并上限" in e for e in errs), errs)

    def test_current_tree_green(self):
        baseline = gates.load_baseline(
            os.path.join(ROOT, gates.BASELINE_NAME))
        self.assertEqual(
            gates.check_sizes(gates.measure_sizes(ROOT), baseline), [])


class CommentRefGateTest(unittest.TestCase):
    def test_new_ref_comment_red(self):
        # 夹具：新增注释单号/板行号使 lint 报红（终稿第 30 条）
        measured = {"a.py": {}}
        for line in gates.comment_ref_lines("# 见 ops#999 裁定\nX = 1\n"):
            key = hashlib.sha1(line.encode()).hexdigest()[:12]
            measured["a.py"][key] = 1
        errs = gates.check_comment_refs(measured, {})
        self.assertTrue(any("新增单号" in e for e in errs), errs)
        self.assertTrue(gates.comment_ref_lines(
            '"""板行 999 裁定。"""\nX = 1\n'))
        # 字符串字面量（用户可见文案）不在门内
        self.assertEqual(gates.comment_ref_lines('X = "ops#999"\n'), [])
        self.assertEqual(
            gates.comment_ref_lines("# 无出处注释\nX = 1\n"), [])

    def test_graylist_only_shrinks(self):
        base = {"a.py": {"k1": 2, "k2": 1}}
        self.assertEqual(gates.check_comment_refs(base, base), [])
        shrunk = {"a.py": {"k1": 1}}
        self.assertEqual(
            gates.check_comment_refs(shrunk, shrunk, base), [])
        # 已清理未删基线：棘轮红
        self.assertTrue(gates.check_comment_refs(shrunk, base))
        # 相对 base 新增条目/抬高计数红（同批改基线放行不成立）
        grown = {"a.py": {"k1": 2, "k2": 1, "k3": 1}}
        errs = gates.check_comment_refs(grown, grown, base)
        self.assertTrue(any("新增条目" in e for e in errs), errs)
        raised = {"a.py": {"k1": 3, "k2": 1}}
        errs = gates.check_comment_refs(raised, raised, base)
        self.assertTrue(any("基线被抬高" in e for e in errs), errs)

    def test_merged_file_entries_translate_from_predecessors(self):
        # 合并新文件承接前身存量条目不算新增（计数只许缩）；
        # 前身没有的条目、或计数超前身之和，仍红。
        base = {"facts.py": {"k1": 1}, "boardhist.py": {"k2": 2}}
        moved = {"schema.py": {"k1": 1, "k2": 1}}
        self.assertEqual(
            gates.check_comment_refs(moved, moved, base), [])
        grown = {"schema.py": {"k1": 1, "k3": 1}}
        errs = gates.check_comment_refs(grown, grown, base)
        self.assertTrue(any("新增条目" in e for e in errs), errs)
        raised = {"schema.py": {"k2": 3}}
        errs = gates.check_comment_refs(raised, raised, base)
        self.assertTrue(any("基线被抬高" in e for e in errs), errs)

    def test_current_tree_green(self):
        baseline = gates.load_baseline(
            os.path.join(ROOT, gates.COMMENT_BASELINE_NAME))
        self.assertEqual(
            gates.check_comment_refs(
                gates.measure_comment_refs(ROOT), baseline), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
