#!/usr/bin/env python3
"""PR 防膨胀明门行为断言（板行 4556，ops#642，终稿第 33/31 条）。

钉行为不钉文案形状（EXP-0011）：夹具 diff 含新增 fallback 分支
且正文无说明段 -> 报红；含说明段 -> 通过；净行数登记缺失/
不一致/净增无理由 -> 报红。

用法：python3 clerk/tests/pr_antibloat_check_test.py [-v]
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "..", ".github", "scripts",
                      "pr_antibloat_check.py")
spec = importlib.util.spec_from_file_location("pr_antibloat_check", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

FALLBACK_DIFF = """diff --git a/teamlib.py b/teamlib.py
--- a/teamlib.py
+++ b/teamlib.py
@@ -1,2 +1,4 @@
 import os
+def load_fallback():
+    return degraded_value()
 x = 1
"""
CLEAN_DIFF = """diff --git a/teamlib.py b/teamlib.py
--- a/teamlib.py
+++ b/teamlib.py
@@ -1,2 +1,3 @@
 import os
+VALUE = 2
 x = 1
"""
BODY_NET = "## 净行数登记\n\n- 新增 {add} 行，删除 {dele} 行\n- 净增理由：{reason}\n"


class AntibloatGateTest(unittest.TestCase):
    def test_fallback_without_explanation_is_red(self):
        body = BODY_NET.format(add=2, dele=0, reason="新分支")
        errors = gate.check(FALLBACK_DIFF, body)
        self.assertTrue(any("兜底" in e for e in errors), errors)

    def test_fallback_with_explanation_passes(self):
        body = (BODY_NET.format(add=2, dele=0, reason="新分支")
                + "\n### 为什么不能直接红灯\n\n上游格式未定版，红灯会断全队轮询。\n")
        self.assertEqual(gate.check(FALLBACK_DIFF, body), [])

    def test_explanation_placeholder_or_none_is_red(self):
        for filler in ("<填写>", "无"):
            body = (BODY_NET.format(add=2, dele=0, reason="新分支")
                    + f"\n### 为什么不能直接红灯\n\n{filler}\n")
            self.assertTrue(gate.check(FALLBACK_DIFF, body), filler)

    def test_deleted_fallback_and_board_and_docs_do_not_trigger(self):
        diff = ("diff --git a/teamlib.py b/teamlib.py\n"
                "--- a/teamlib.py\n+++ b/teamlib.py\n@@ -1,2 +1,1 @@\n"
                "-def load_fallback():\n x = 1\n"
                "diff --git a/board/1.tsv b/board/1.tsv\n"
                "--- a/board/1.tsv\n+++ b/board/1.tsv\n@@ -1 +1 @@\n"
                "+fallback\n"
                "diff --git a/docs/x.md b/docs/x.md\n"
                "--- a/docs/x.md\n+++ b/docs/x.md\n@@ -1 +1,2 @@\n"
                " text\n+fallback 一词\n")
        body = BODY_NET.format(add=1, dele=1, reason="无净增")
        self.assertEqual(gate.check(diff, body), [])

    def test_comment_mentioning_fallback_does_not_trigger(self):
        diff = CLEAN_DIFF.replace("+VALUE = 2", "+# 不加 fallback 分支")
        body = BODY_NET.format(add=1, dele=0, reason="注释")
        self.assertEqual(gate.check(diff, body), [])

    def test_missing_net_registration_is_red(self):
        self.assertTrue(gate.check(CLEAN_DIFF, "## 做了什么\n\n小改。\n"))

    def test_net_mismatch_is_red(self):
        body = BODY_NET.format(add=9, dele=0, reason="理由")
        errors = gate.check(CLEAN_DIFF, body)
        self.assertTrue(any("不一致" in e for e in errors), errors)

    def test_net_growth_without_reason_is_red(self):
        body = BODY_NET.format(add=1, dele=0, reason="<填写>")
        errors = gate.check(CLEAN_DIFF, body)
        self.assertTrue(any("净增理由" in e for e in errors), errors)

    def test_clean_diff_with_registration_passes(self):
        body = BODY_NET.format(add=1, dele=0, reason="新增常量")
        self.assertEqual(gate.check(CLEAN_DIFF, body), [])

    def test_deleted_whole_file_counts(self):
        # 整文件删除：+++ /dev/null，删除行须计数（净删 PR 登记
        # 真实删除数应通过，而不是登记 0/0 才过）。
        diff = ("diff --git a/old.py b/old.py\n"
                "deleted file mode 100644\n"
                "--- a/old.py\n+++ /dev/null\n"
                "@@ -1,2 +0,0 @@\n-a = 1\n-b = 2\n")
        self.assertEqual(gate.parse_diff(diff)[:2], (0, 2))
        body = BODY_NET.format(add=0, dele=2, reason="无净增")
        self.assertEqual(gate.check(diff, body), [])

    def test_deleted_file_after_board_file_counts(self):
        # 删文件排在 board 文件之后：删除行不被 board 排除吞掉；
        # 删 board 文件本身仍排除。
        diff = ("diff --git a/board/1.tsv b/board/1.tsv\n"
                "--- a/board/1.tsv\n+++ b/board/1.tsv\n"
                "@@ -1 +1 @@\n-old\n+new\n"
                "diff --git a/board/2.tsv b/board/2.tsv\n"
                "deleted file mode 100644\n"
                "--- a/board/2.tsv\n+++ /dev/null\n"
                "@@ -1 +0,0 @@\n-gone\n"
                "diff --git a/old.py b/old.py\n"
                "deleted file mode 100644\n"
                "--- a/old.py\n+++ /dev/null\n"
                "@@ -1,2 +0,0 @@\n-a = 1\n-b = 2\n")
        self.assertEqual(gate.parse_diff(diff)[:2], (0, 2))

    def test_new_whole_file_counts(self):
        diff = ("diff --git a/new.py b/new.py\n"
                "new file mode 100644\n"
                "--- /dev/null\n+++ b/new.py\n"
                "@@ -0,0 +1,2 @@\n+a = 1\n+b = 2\n")
        self.assertEqual(gate.parse_diff(diff)[:2], (2, 0))

    def test_registration_not_hijacked_by_earlier_prose(self):
        # 「做了什么」里的行数表述不劫持登记段的登记数。
        body = ("## 做了什么\n\n新增 5 行配置，删除 3 行旧码。\n\n"
                + BODY_NET.format(add=1, dele=0, reason="新增常量"))
        self.assertEqual(gate.check(CLEAN_DIFF, body), [])
        # 反之登记段写错、前文写对，仍按登记段报不一致。
        body = ("## 做了什么\n\n新增 1 行，删除 0 行。\n\n"
                + BODY_NET.format(add=5, dele=3, reason="理由"))
        errors = gate.check(CLEAN_DIFF, body)
        self.assertTrue(any("不一致" in e for e in errors), errors)
        # 行数只出现在登记段之外（无登记段）算未登记。
        body = "## 做了什么\n\n新增 1 行，删除 0 行。\n"
        errors = gate.check(CLEAN_DIFF, body)
        self.assertTrue(any("未登记" in e for e in errors), errors)

    def test_placeholder_reason_variants_are_red(self):
        for filler in ("无", "无。", "暂无", "暂无。", "没有理由"):
            body = BODY_NET.format(add=1, dele=0, reason=filler)
            errors = gate.check(CLEAN_DIFF, body)
            self.assertTrue(any("净增理由" in e for e in errors),
                            (filler, errors))
        # 以「无」开头的实文理由不误伤。
        body = BODY_NET.format(add=1, dele=0, reason="无存量可删，新门本身")
        self.assertEqual(gate.check(CLEAN_DIFF, body), [])

    def test_placeholder_explanation_variants_are_red(self):
        for filler in ("无。", "暂无", "暂无。"):
            body = (BODY_NET.format(add=2, dele=0, reason="新分支")
                    + f"\n### 为什么不能直接红灯\n\n{filler}\n")
            errors = gate.check(FALLBACK_DIFF, body)
            self.assertTrue(any("兜底" in e for e in errors),
                            (filler, errors))


if __name__ == "__main__":
    unittest.main()
