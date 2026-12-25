#!/usr/bin/env python3
"""解冲突自合通道测试（ops#1086，板行 9964）：等价通过/
不等价拒绝/无旧 approve 拒绝/痕迹往返/抽查判据。"""
import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _ROOT)
import derive  # noqa: E402
import cli  # noqa: E402

OLD = "a" * 40
NEW = "b" * 40


def pr(verdicts, **kw):
    d = {"author": "bai1", "head_sha": NEW,
         "changed_files": ["README.md"], "verdicts": verdicts,
         "machine_line_valid": True}
    d.update(kw)
    return d


def approve(by="bai2", head=OLD):
    return {"value": "approve", "by": by, "head_sha": head,
            "at": "2026-12-25T10:00:00Z"}


class OldHeadChain(unittest.TestCase):
    def test_ok(self):
        c = derive.old_head_chain(pr([approve()]), OLD, "bai1")
        self.assertTrue(c["ok"], c["missing"])
        self.assertEqual(c["approvers"], ["bai2"])

    def test_no_approve_rejected(self):
        c = derive.old_head_chain(pr([]), OLD, "bai1")
        self.assertFalse(c["ok"])

    def test_author_approve_not_counted(self):
        c = derive.old_head_chain(
            pr([approve(by="bai1")]), OLD, "bai3")
        self.assertFalse(c["ok"])

    def test_changes_after_approve_rejected(self):
        v = [approve(), {"value": "changes", "by": "bai3",
                         "head_sha": OLD,
                         "at": "2026-12-25T11:00:00Z"}]
        self.assertFalse(
            derive.old_head_chain(pr(v), OLD, "bai1")["ok"])

    def test_big_needs_two(self):
        c = derive.old_head_chain(
            pr([approve()], changed_files=["spec/x.md"]),
            OLD, "bai1")
        self.assertFalse(c["ok"])
        c2 = derive.old_head_chain(
            pr([approve(), approve(by="bai3")],
               changed_files=["spec/x.md"]), OLD, "bai1")
        self.assertTrue(c2["ok"], c2["missing"])


class DiffEquiv(unittest.TestCase):
    @staticmethod
    def F(name, patch):
        return {"filename": name, "patch": patch}

    def test_equiv_pass(self):
        old = [self.F("a.md", "@@ -1 +1 @@\n-x\n+y")]
        new = [self.F("a.md", "@@ -5 +5 @@\n-x\n+y")]
        self.assertTrue(derive.diff_equiv(old, new)["ok"])

    def test_unequiv_rejected(self):
        old = [self.F("a.md", "@@ -1 +1 @@\n-x\n+y")]
        new = [self.F("a.md", "@@ -1 +1 @@\n-x\n+z")]
        eq = derive.diff_equiv(old, new)
        self.assertFalse(eq["ok"])
        self.assertEqual(eq["deviations"], ["a.md"])

    def test_whitelist_doc_deviation_pass(self):
        old = [self.F("README.md", "@@\n-a\n+b")]
        new = [self.F("README.md", "@@\n-a\n+b\n+c")]
        eq = derive.diff_equiv(old, new, ["README.md"])
        self.assertTrue(eq["ok"], eq)
        self.assertEqual(eq["whitelisted"], ["README.md"])

    def test_whitelist_code_deviation_rejected(self):
        old = [self.F("x.py", "@@\n-a\n+b")]
        new = [self.F("x.py", "@@\n-a\n+c")]
        self.assertFalse(
            derive.diff_equiv(old, new, ["x.py"])["ok"])

    def test_missing_patch_fail_closed(self):
        old = [{"filename": "a.bin", "patch": None}]
        new = [{"filename": "a.bin", "patch": None}]
        self.assertFalse(derive.diff_equiv(old, new)["ok"])


class Trace(unittest.TestCase):
    def test_roundtrip(self):
        line = derive.merge_trace_line(
            {"head_sha": NEW}, "bai1",
            {"approvers": ["bai2"], "big": False},
            self_merge_old_head=OLD, equiv="pass")
        t = derive.parse_merge_trace(line)
        self.assertEqual(t["self_merge"], "conflict-resolution")
        self.assertEqual(t["old_head"], OLD)
        self.assertEqual(t["equiv"], "pass")
        valid, gap = derive.self_merge_trace_valid(t)
        self.assertTrue(valid, gap)

    def test_equiv_not_pass_invalid(self):
        t = {"self_merge": "conflict-resolution",
             "old_head": OLD, "equiv": "unknown"}
        self.assertFalse(derive.self_merge_trace_valid(t)[0])

    def test_sampled_deterministic(self):
        self.assertEqual(
            derive.self_merge_sampled("muse-pings", 1),
            derive.self_merge_sampled("muse-pings", 1))
        self.assertTrue(
            derive.self_merge_sampled("x", 1, ["README.md"]))


class CliParse(unittest.TestCase):
    def test_parse(self):
        rest, _e, _b, _s, sm = cli.parse_merge_args(
            ["merge", "ops#1", "--self-merge-conflict",
             "--old-head", OLD, "--whitelist-file", "README.md",
             "--dry-run"])
        self.assertEqual(rest, ["ops#1"])
        self.assertTrue(sm["on"])
        self.assertEqual(sm["old_head"], OLD)
        self.assertEqual(sm["whitelist"], ["README.md"])


if __name__ == "__main__":
    unittest.main()
