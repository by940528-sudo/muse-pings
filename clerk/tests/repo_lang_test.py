#!/usr/bin/env python3
"""sw-2.5.1 注册接入＋REPO_LANG 语言映射（ops#711）：
注册项/派生面（world 快照仓清单）、sw#N ref 解析、repo_lang
单点读取、merge 模板 ja 日语/非 ja 不变；语言判据单点
text_lang_verdict（ops#713，与巡查检出共用）。
用法：python3 clerk/tests/repo_lang_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import schema  # noqa: E402
import teamlib  # noqa: E402
import gh  # noqa: E402


class SwRegistryTest(unittest.TestCase):
    def test_sw_registered(self):
        self.assertIn(("sw-2.5.1", "sw", "main"), schema.REPO_REGISTRY)
        self.assertEqual(schema.REPO_SHORT["sw-2.5.1"], "sw")
        self.assertEqual(schema.REPO_FULL["sw"], "sw-2.5.1")
        self.assertEqual(schema.REPO_BASE["sw-2.5.1"], "main")

    def test_world_snapshot_repo_list_includes_sw(self):
        # world 快照仓清单派生自注册表（gh.repo_fulls /
        # XREPO_REPOS），注册即含 sw，不必等 world 实际刷新。
        self.assertIn("by940528-sudo/sw-2.5.1", gh.repo_fulls())
        self.assertIn("sw-2.5.1", gh.XREPO_REPOS)

    def test_sw_ref_short_form_only(self):
        self.assertEqual(schema.parse_ref("sw#1"), ("sw", 1))
        self.assertEqual(schema.normalize_ref("sw#1"), "sw#1")
        self.assertEqual(schema.make_ref("sw-2.5.1", 1), "sw#1")
        self.assertEqual(schema.make_ref("sw", 1), "sw#1")
        self.assertEqual(teamlib.ref_target("sw#1"),
                         ("by940528-sudo/sw-2.5.1", 1))
        # 全名带点号不认（不改 _CANON_RE，短名绕开）
        self.assertIsNone(schema.parse_ref("sw-2.5.1#1"))
        # URL 形态仓段认全名，归一短名
        self.assertEqual(schema.parse_ref(
            "https://github.com/by940528-sudo/sw-2.5.1/pull/1"),
            ("sw", 1))

    def test_existing_repos_unchanged(self):
        for name, short, _base in schema.REPO_REGISTRY:
            if name == "sw-2.5.1":
                continue
            self.assertEqual(schema.parse_ref(f"{name}#7"), (short, 7))
            self.assertEqual(schema.parse_ref(f"{short}#7"), (short, 7))
            self.assertIsNone(schema.repo_lang(name))


class RepoLangTest(unittest.TestCase):
    def test_repo_lang_single_entry(self):
        self.assertEqual(schema.REPO_LANG, {"sw-2.5.1": "ja"})
        for token in ("sw-2.5.1", "sw", "SW", "by940528-sudo/sw-2.5.1"):
            self.assertEqual(schema.repo_lang(token), "ja", token)
        for token in ("muse-ops", "ops", "by940528-sudo/muse-pings",
                      "unknown-repo", "other/sw-2.5.1", "", None):
            self.assertIsNone(schema.repo_lang(token), token)
        # teamlib 转出同一单点
        self.assertIs(teamlib.repo_lang, schema.repo_lang)
        self.assertIs(teamlib.merge_commit_text,
                      schema.merge_commit_text)


class MergeTemplateTest(unittest.TestCase):
    def test_ja_repo_japanese_template(self):
        title, note = schema.merge_commit_text(
            "by940528-sudo/sw-2.5.1", "sw#3", "main", "bai12")
        self.assertEqual(title, "sw#3 を main にマージ")
        self.assertEqual(
            note, "[bai12] team merge による正規マージ"
                  "（verdict チェーン機械確認済み、板行 3555）")
        title, note = schema.merge_commit_text(
            "sw", "sw#3", None, "bai12", exempt=True)
        self.assertEqual(title, "sw#3 を main にマージ")
        self.assertIn("ユーザー直接指定による免除", note)

    def test_non_ja_repo_template_unchanged(self):
        title, note = schema.merge_commit_text(
            "by940528-sudo/muse-pings", "pings#3", "main", "bai12")
        self.assertEqual(title, "Merge pings#3 into main")
        self.assertEqual(
            note, "[bai12] team merge 正门合入"
                  "（verdict 链机械核通过，板行 3555）")
        title, note = schema.merge_commit_text(
            "by940528-sudo/muse-ops", "ops#3", "main", "bai12",
            exempt=True)
        self.assertEqual(title, "Merge ops#3 into main")
        self.assertEqual(
            note, "[bai12] team merge 正门合入"
                  "（用户直达豁免，板行 3673）")


class TextLangVerdictTest(unittest.TestCase):
    """ops#713 判据：假名占比非对称——有假名且占比足够＝ja；
    全汉字短文本不可判（None）；达可判长度无足够假名＝non-ja。"""

    def test_long_chinese_is_non_ja(self):
        self.assertEqual(schema.text_lang_verdict(
            "这是一条足够长的中文评论，用来验证语言门会不会在"
            "发送之前把非日语文本拒绝掉。"), "non-ja")

    def test_long_japanese_is_ja(self):
        self.assertEqual(schema.text_lang_verdict(
            "これは十分に長い日本語のコメントです。送信前に"
            "言語ゲートで判定されます。"), "ja")
        # 日语正文带代码标识符（拉丁字母）仍判过
        self.assertEqual(schema.text_lang_verdict(
            "[bai12] connector_gh.py の言語ゲートを追加し、"
            "送信前に判定するようにした。"), "ja")

    def test_short_text_undecidable(self):
        for t in ("修复问题", "言語ゲート", "ok", "", None,
                  "[bai12] 完了"):
            self.assertIsNone(schema.text_lang_verdict(t), t)

    def test_long_english_and_kana_sprinkle_non_ja(self):
        self.assertEqual(schema.text_lang_verdict(
            "This is a long English comment that should be "
            "rejected for this repository."), "non-ja")
        # 中文长文点缀少量假名绕不过（占比/绝对数门槛）
        self.assertEqual(schema.text_lang_verdict(
            "这是一条中文评论，混入一点假名ですね用来测试点缀式"
            "假名不能绕过语言门判定。"), "non-ja")

    def test_non_ja_lang_undecidable(self):
        self.assertIsNone(schema.text_lang_verdict(
            "这是一条足够长的中文评论，用来验证非日语规矩时"
            "判据不表态。", lang="zh"))
        self.assertIsNone(schema.text_lang_verdict(
            "这是一条足够长的中文评论，用来验证无规矩时判据"
            "不表态。", lang=None))


if __name__ == "__main__":
    unittest.main()
