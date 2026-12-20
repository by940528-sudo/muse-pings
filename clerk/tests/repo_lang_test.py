#!/usr/bin/env python3
"""sword-world-2-5（短名 sw）注册接入＋语言规矩列表化：
注册项/派生面（world 快照仓清单）、sw#N ref 解析、REPO_LANG
条目列表（三层圈选并集：所有者整圈/项目/单仓，仓库 ID 与
所有者 ID 主键、改名兼容）、repo_lang 单点读取、merge 模板
ja 日语/非 ja 不变、快照构建遇不可读仓优雅跳过留痕。
用法：python3 clerk/tests/repo_lang_test.py [-v]"""
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
import langrules  # noqa: E402
import schema  # noqa: E402
import teamlib  # noqa: E402
import gh  # noqa: E402


class SwRegistryTest(unittest.TestCase):
    def test_sw_registered(self):
        # 板行 5935：注册表仓名/base 与实际仓对齐（旧名 sw-2.5.1
        # 已改名 sword-world-2-5，同仓；无 main 分支，PR 目标
        # sw25-convert-v1）。旧名只作别名判读，不进注册表。
        self.assertIn(("sword-world-2-5", "sw", "sw25-convert-v1"),
                      schema.REPO_REGISTRY)
        self.assertEqual(schema.REPO_SHORT["sword-world-2-5"], "sw")
        self.assertEqual(schema.REPO_FULL["sw"], "sword-world-2-5")
        self.assertEqual(schema.REPO_BASE["sword-world-2-5"],
                         "sw25-convert-v1")
        self.assertNotIn("sw-2.5.1", schema.REPO_NAMES)

    def test_world_snapshot_repo_list_includes_sw(self):
        # world 快照仓清单派生自注册表（gh.repo_fulls /
        # XREPO_REPOS），注册即含 sw，不必等 world 实际刷新。
        self.assertIn("by940528-sudo/sword-world-2-5", gh.repo_fulls())
        self.assertIn("sword-world-2-5", gh.XREPO_REPOS)
        self.assertNotIn("by940528-sudo/sw-2.5.1", gh.repo_fulls())

    def test_sw_ref_forms(self):
        # 板行 5935 钉死：sw#N 解析落实际仓 sword-world-2-5
        # （decider 核查按此查仓，不再 404）；全名/owner 全称/
        # URL 新旧仓名均归一短名，旧名别名判读不误伤存量写法。
        self.assertEqual(schema.parse_ref("sw#1"), ("sw", 1))
        self.assertEqual(schema.normalize_ref("sw#1"), "sw#1")
        self.assertEqual(schema.parse_ref("sword-world-2-5#1"),
                         ("sw", 1))
        self.assertEqual(
            schema.parse_ref("by940528-sudo/sword-world-2-5#1"),
            ("sw", 1))
        self.assertEqual(schema.make_ref("sword-world-2-5", 1), "sw#1")
        self.assertEqual(schema.make_ref("sw-2.5.1", 1), "sw#1")
        self.assertEqual(schema.make_ref("sw", 1), "sw#1")
        self.assertEqual(schema.repo_full_name("sw-2.5.1"),
                         "sword-world-2-5")
        self.assertEqual(teamlib.ref_target("sw#1"),
                         ("by940528-sudo/sword-world-2-5", 1))
        # 旧全名带点号 ref 形态仍不认（不改 _CANON_RE，短名绕开）
        self.assertIsNone(schema.parse_ref("sw-2.5.1#1"))
        # URL 形态仓段认现名与旧名别名，归一短名；短名不猜
        self.assertEqual(schema.parse_ref(
            "https://github.com/by940528-sudo/sword-world-2-5/pull/1"),
            ("sw", 1))
        self.assertEqual(schema.parse_ref(
            "https://github.com/by940528-sudo/sw-2.5.1/pull/1"),
            ("sw", 1))
        self.assertIsNone(schema.parse_ref(
            "https://github.com/by940528-sudo/sw/pull/1"))

    def test_existing_repos_unchanged(self):
        for name, short, _base in schema.REPO_REGISTRY:
            if name == "sword-world-2-5":
                continue
            self.assertEqual(schema.parse_ref(f"{name}#7"), (short, 7))
            self.assertEqual(schema.parse_ref(f"{short}#7"), (short, 7))
            self.assertIsNone(schema.repo_lang(name))


ORG_REPO_ID = 1504564110
ORG_FULL = "TSSL-ISI/sword-world-2-5-1"
ORG_NAME = "sword-world-2-5-1"
PERSONAL_REPO_ID = 1504342118
PERSONAL_FULL = "by940528-sudo/sword-world-2-5"
OWNER_ID = 371498927


class RepoLangTest(unittest.TestCase):
    def test_lang_rules_are_entry_list(self):
        # 条目列表三层：所有者整圈条目＋SW2.5 项目条目（两仓）
        self.assertIsInstance(schema.REPO_LANG, (list, tuple))
        self.assertIs(schema.REPO_LANG, langrules.REPO_LANG)
        self.assertIs(schema.repo_lang, langrules.repo_lang)
        self.assertEqual([e["kind"] for e in schema.REPO_LANG],
                         ["owner", "project"])
        owner_entry, project = schema.REPO_LANG
        self.assertEqual(owner_entry["lang"], "ja")
        self.assertEqual(owner_entry["owner"]["id"], OWNER_ID)
        self.assertEqual(owner_entry["owner"]["login"], "TSSL-ISI")
        self.assertEqual(project["project"], "SW2.5")
        self.assertEqual(project["lang"], "ja")
        self.assertEqual([r["id"] for r in project["repos"]],
                         [ORG_REPO_ID, PERSONAL_REPO_ID])
        # 原 sw-2.5.1 的 ja 条目已删除：旧仓各种入参均无规矩
        for token in ("sw-2.5.1", "sw", "SW",
                      "by940528-sudo/sw-2.5.1"):
            self.assertIsNone(schema.repo_lang(token), token)

    def test_personal_repo_all_input_forms_ja(self):
        # 项目第二仓：ID/全名/短名均 ja
        for token in (PERSONAL_REPO_ID, str(PERSONAL_REPO_ID),
                      PERSONAL_FULL, "sword-world-2-5",
                      {"id": PERSONAL_REPO_ID,
                       "full_name": PERSONAL_FULL},
                      {"full_name": PERSONAL_FULL},
                      {"name": "sword-world-2-5"}):
            self.assertEqual(schema.repo_lang(token), "ja", token)
        # 未登记 owner 的同名仓不靠名字误认
        self.assertIsNone(
            schema.repo_lang("someone-else/sword-world-2-5"))

    def test_owner_entry_whole_circle(self):
        # 所有者层整圈：所有者 ID 命中未登记新仓；改名 login 命中
        for token in (
                {"owner": {"id": OWNER_ID, "login": "TSSL-ISI"},
                 "name": "brand-new-repo"},
                {"owner_id": OWNER_ID, "name": "brand-new-repo"},
                {"owner": {"id": OWNER_ID},
                 "full_name": "TSSL-ISI/brand-new-repo"},
                "TSSL-ISI/brand-new-repo",
                "TSSR-ISI/brand-new-repo",
                {"owner": {"login": "TSSR-ISI"},
                 "name": "brand-new-repo"}):
            self.assertEqual(schema.repo_lang(token), "ja", token)
        # 并集交互：带未登记仓 ID 但所有者 ID 命中 -> ja；
        # 带仓 ID 时不回退 login（只有 login、无所有者 ID -> None）
        self.assertEqual(schema.repo_lang(
            {"id": 999999999,
             "owner": {"id": OWNER_ID, "login": "TSSL-ISI"},
             "name": "brand-new-repo"}), "ja")
        self.assertIsNone(schema.repo_lang(
            {"id": 999999999,
             "owner": {"login": "TSSL-ISI"},
             "name": "brand-new-repo"}))
        # 未登记所有者同名仓仍 None（ID/login 两形态）
        self.assertIsNone(schema.repo_lang(
            {"owner": {"id": 123456789, "login": "someone-else"},
             "name": ORG_NAME}))
        self.assertIsNone(schema.repo_lang(
            {"owner": {"id": 123456789}, "name": ORG_NAME}))
        # 带未登记 owner_id（无仓 ID）不得回退 login/全名命中：
        # 改名后旧 login 若被他人注册，他人仓带真实 owner_id
        # 不得被误圈（ID 主键口径）
        self.assertIsNone(schema.repo_lang(
            {"owner": {"id": 123456789, "login": "TSSL-ISI"},
             "name": "brand-new"}))
        self.assertIsNone(schema.repo_lang(
            {"owner_id": 123456789, "full_name": ORG_FULL}))
        # 仓 ID 命中时 owner_id 不符仍 ja（转移后 ID 主键，勿误伤）
        self.assertEqual(schema.repo_lang(
            {"id": ORG_REPO_ID, "owner_id": 123456789}), "ja")

    def test_org_repo_all_input_forms_ja(self):
        # 验收：现名全名、短名（裸仓名）、ID 三种入参均 ja
        for token in (ORG_FULL, ORG_FULL.lower(), ORG_NAME,
                      ORG_REPO_ID, str(ORG_REPO_ID),
                      {"id": ORG_REPO_ID, "full_name": ORG_FULL},
                      {"full_name": ORG_FULL}, {"name": ORG_NAME}):
            self.assertEqual(schema.repo_lang(token), "ja", token)

    def test_org_rename_compatible(self):
        # 验收：模拟组织改名 TSSL-ISI -> TSSR-ISI 后全名仍 ja；
        # ID 主键与 owner 无关，改名/转移后 ID 入参恒 ja
        self.assertEqual(
            schema.repo_lang("TSSR-ISI/sword-world-2-5-1"), "ja")
        self.assertEqual(schema.repo_lang(
            {"id": ORG_REPO_ID,
             "full_name": "TSSR-ISI/sword-world-2-5-1"}), "ja")
        # 未登记 owner 的同名仓不靠名字误认（ID 优先口径的另一面）
        self.assertIsNone(
            schema.repo_lang("someone-else/sword-world-2-5-1"))
        # 带未登记 ID 时不回退名字（同名异仓防误认）
        self.assertIsNone(schema.repo_lang(
            {"id": 999999999, "full_name": ORG_FULL}))

    def test_other_repos_none_unchanged(self):
        # 验收回归：其他仓返回 None 行为零变化
        for token in ("muse-ops", "ops", "muse-pings", "pings",
                      "by940528-sudo/muse-pings",
                      "by940528-sudo/muse-ops", "unknown-repo",
                      "other/sw-2.5.1", "", None, 0, 123456789):
            self.assertIsNone(schema.repo_lang(token), token)
        # teamlib 转出同一单点
        self.assertIs(teamlib.repo_lang, schema.repo_lang)
        self.assertIs(teamlib.merge_commit_text,
                      schema.merge_commit_text)

    def test_single_repo_entry_form(self):
        # 单仓条目形态（kind=repo）与项目条目同一匹配单点
        old = langrules.REPO_LANG
        try:
            langrules.REPO_LANG = (
                {"kind": "repo", "lang": "ja",
                 "repo": {"id": 424242, "full_name": "acme/solo",
                          "name": "solo",
                          "owner_aliases": ("acme", "acme-new")}},
            )
            self.assertEqual(schema.repo_lang(424242), "ja")
            self.assertEqual(schema.repo_lang("acme/solo"), "ja")
            self.assertEqual(schema.repo_lang("acme-new/solo"), "ja")
            self.assertEqual(schema.repo_lang("solo"), "ja")
            self.assertIsNone(schema.repo_lang(ORG_REPO_ID))
        finally:
            langrules.REPO_LANG = old


class SnapshotUnreadableRepoTest(unittest.TestCase):
    def test_unreadable_org_repo_skipped_with_trace(self):
        # 验收：快照构建在组织仓不可读时不失败、留痕可查；
        # 同批可读仓事实照常入快照（不拖垮全量）。
        def api(method, repo, path):
            if repo == ORG_FULL:
                return 404, {"message": "Not Found"}
            if path.startswith("issues?"):
                return 200, []
            return 404, {"message": "no writeback"}
        got = gh.fetch_facts(
            api, repos=[ORG_FULL, "by940528-sudo/muse-pings"],
            now=1797800000)
        self.assertEqual(got["unknown_repos"], [ORG_FULL])
        self.assertTrue(any(ORG_FULL in d for d in got["degraded"]),
                        got["degraded"])
        self.assertIn("by940528-sudo/muse-pings", got["watermarks"])
        self.assertNotIn(ORG_FULL, got["watermarks"])


class MergeTemplateTest(unittest.TestCase):
    def test_ja_repo_japanese_template(self):
        title, note = schema.merge_commit_text(
            ORG_FULL, "sw#3", "main", "bai12")
        self.assertEqual(title, "sw#3 を main にマージ")
        self.assertEqual(
            note, "[bai12] team merge による正規マージ"
                  "（verdict チェーン機械確認済み、板行 3555）")
        title, note = schema.merge_commit_text(
            ORG_NAME, "sw#3", None, "bai12", exempt=True)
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


if __name__ == "__main__":
    unittest.main()
