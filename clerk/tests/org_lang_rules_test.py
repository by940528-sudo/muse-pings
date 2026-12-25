#!/usr/bin/env python3
"""组织仓语言规矩单测（by940528-sudo/muse-ops#863，板行 7611）。

钉两层落点：呈现层（行/单指向组织仓才附规矩块，个人仓不误喂）
与写出层（组织仓连接器中文散文本地拦截零请求、日语放行、显式
豁免留痕、个人仓零影响），及 doctor 双垫片自动维持。
用法：python3 clerk/tests/org_lang_rules_test.py [-v]"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import connector_gh  # noqa: E402
import langrules  # noqa: E402
import render  # noqa: E402
import schema  # noqa: E402
from gh import transport  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_orglang", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_orglang", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

ZH = ("结论是这个改动还不能合入，因为证据不足，检查结果也没有"
      "核实清楚，请补充说明之后再重新提交审查，我们再确认。")
JA = ("結論：この変更はまだ取り込めません。根拠の証拠が不足して"
      "おり、確認できていない項目があります。不足分を補ってから"
      "再確認をお願いします。")


class WriteCheckTest(unittest.TestCase):
    def test_chinese_prose_blocked_japanese_passes(self):
        self.assertTrue(langrules.lang_write_check(ZH)["blocked"])
        self.assertFalse(langrules.lang_write_check(JA)["blocked"])

    def test_mixed_title_ja_body_zh_blocked(self):
        # ops#863 实证形态：机读行日语、散文段落中文
        text = "/verdict changes\n結論です。\n" + ZH
        self.assertTrue(langrules.lang_write_check(text)["blocked"])

    def test_code_quote_url_not_counted(self):
        text = JA + "\n```\n" + ZH + "\n```\n> " + ZH + \
            "\nhttps://example.com/" + ZH
        self.assertFalse(langrules.lang_write_check(text)["blocked"])

    def test_short_han_only_not_blocked(self):
        self.assertFalse(
            langrules.lang_write_check("確認済")["blocked"])

    def test_block_message_readable(self):
        msg = langrules.lang_block_message(
            langrules.lang_write_check(ZH))
        self.assertIn("ops#863", msg)
        self.assertIn("--allow-non-ja", msg)


class TargetingTest(unittest.TestCase):
    def test_row_targets(self):
        self.assertTrue(schema.row_targets_org_repo(
            {"ref": "tssl#12", "title": "审查"}))
        self.assertTrue(schema.row_targets_org_repo(
            {"ref": "ops#863",
             "title": "审查 TSSL-ISI/sword-world-2-5-1#12"}))
        # 只提组织仓字样（工具单）不算指向，不误喂
        self.assertFalse(schema.row_targets_org_repo(
            {"ref": "ops#863", "title": "组织仓语言规矩落进工具"}))
        self.assertFalse(schema.row_targets_org_repo(
            {"ref": "pings#1", "title": "个人仓活"}))

    def test_setting_is_single_source_readback(self):
        # 唯一正本 REPO_LANG：组织仓读回 ja；项目条目个人仓
        # 同为 ja，但不在组织仓作业面内，不扩大附块/拦截。
        self.assertEqual(
            langrules.org_repo_lang("TSSL-ISI/sword-world-2-5-1"),
            "ja")
        self.assertEqual(
            langrules.repo_lang("by940528-sudo/sword-world-2-5"),
            "ja")
        self.assertIsNone(langrules.org_repo_lang(
            "by940528-sudo/sword-world-2-5"))
        self.assertFalse(schema.row_targets_org_repo(
            {"ref": "sw#1", "title": "个人仓活"}))

    def test_setting_change_follows_targeting(self):
        row = {"ref": "tssl#12", "title": "审查"}
        self.assertTrue(schema.row_targets_org_repo(row))
        with mock.patch.object(langrules, "REPO_LANG", ()):
            self.assertIsNone(langrules.org_repo_lang(
                "TSSL-ISI/sword-world-2-5-1"))
            self.assertFalse(schema.row_targets_org_repo(row))
            self.assertFalse(schema.obligation_targets_org_repo(
                {"target": {"ref": "tssl#3"}}))
        zh = ({"kind": "owner", "lang": "zh-CN",
               "owner": {"id": 371498927, "login": "TSSL-ISI",
                         "login_aliases": ("TSSL-ISI",)}},)
        with mock.patch.object(langrules, "REPO_LANG", zh):
            self.assertEqual(langrules.org_repo_lang(
                "TSSL-ISI/sword-world-2-5-1"), "zh-CN")
            self.assertFalse(schema.row_targets_org_repo(row))

    def test_obligation_targets(self):
        self.assertTrue(schema.obligation_targets_org_repo(
            {"target": {"ref": "tssl#3"}}))
        self.assertFalse(schema.obligation_targets_org_repo(
            {"target": {"ref": "ops#863"}, "evidence": "组织仓"}))


def _row(ref, title="活"):
    return {"id": 1, "owner": "bai15", "state": "doing",
            "title": title, "ref": ref, "meta": ""}


class PresentationTest(unittest.TestCase):
    def test_wake_brief_org_row_carries_block(self):
        lines = render.render_wake_brief("bai15", rows=[_row("tssl#12")])
        self.assertIn(langrules.ORG_RULE_BLOCK[0], lines)

    def test_wake_brief_personal_row_no_block(self):
        lines = render.render_wake_brief("bai15", rows=[_row("ops#863")])
        self.assertNotIn(langrules.ORG_RULE_BLOCK[0], lines)

    def test_show_org_vs_personal(self):
        def res(ref):
            row = dict(_row(ref), gen=1, kind="", lease_left_sec=None,
                       dispatched_ts=0, branch="", next="", wo="",
                       blocked=[], archived=False)
            return {"row": row,
                    "chain": {"fwd_depth": 0, "fwd_open": 0,
                              "fwd_total": 0, "back_depth": 0,
                              "back_open": 0, "back_total": 0,
                              "in_cycle": False, "dangling": []},
                    "disclosures": {}}
        self.assertIn(langrules.ORG_RULE_BLOCK[0],
                      render.fmt_show(res("tssl#12")))
        self.assertNotIn(langrules.ORG_RULE_BLOCK[0],
                         render.fmt_show(res("ops#863")))


    def test_presentation_follows_setting_change(self):
        lines = render.render_wake_brief(
            "bai15", rows=[_row("tssl#12")])
        self.assertIn(langrules.ORG_RULE_BLOCK[0], lines)
        with mock.patch.object(langrules, "REPO_LANG", ()):
            lines = render.render_wake_brief(
                "bai15", rows=[_row("tssl#12")])
            self.assertNotIn(langrules.ORG_RULE_BLOCK[0], lines)


class LangGateTest(unittest.TestCase):
    """写出门：拦截零请求（传输层不被调用），放行/豁免真发。"""

    def _call(self, method, path, body, env=None):
        calls = []

        def fake_raw(m, p, b, headers=None, auth=None,
                     auth_label=None, redirect=None):
            calls.append((m, p, auth, auth_label))
            return 201, {}, b'{"ok": true}'

        with mock.patch.object(transport, "request_raw", fake_raw), \
                mock.patch.object(transport, "ensure_ledger_file",
                                  lambda: None), \
                mock.patch.dict(os.environ, env or {}, clear=False):
            if env is None:
                os.environ.pop("TEAM_LANG_EXEMPT", None)
                os.environ.pop("TEAM_GH_CONNECTOR", None)
            result = connector_gh.request(method, path, body)
        return result, calls

    def test_org_chinese_blocked_zero_request(self):
        (status, headers, payload), calls = self._call(
            "POST",
            "/repos/TSSL-ISI/sword-world-2-5-1/issues/1/comments",
            {"body": ZH})
        self.assertEqual(status, 422)
        self.assertEqual(headers.get("X-Connector-LangGate"), "blocked")
        self.assertIn("ops#863",
                      json.loads(payload)["message"])
        self.assertEqual(calls, [])  # 零请求

    def test_org_japanese_passes(self):
        (status, _h, _p), calls = self._call(
            "POST",
            "/repos/TSSL-ISI/sword-world-2-5-1/issues/1/comments",
            {"body": JA},
            env={"TEAM_GH_CONNECTOR": "custom.github-tssl"})
        self.assertEqual(status, 201)
        self.assertEqual(calls[0][2], "surrogate:custom.github-tssl")
        self.assertEqual(calls[0][3], "tssl-org")

    def test_personal_repo_chinese_untouched(self):
        (status, _h, _p), calls = self._call(
            "POST", "/repos/by940528-sudo/muse-ops/issues/863/comments",
            {"body": ZH})
        self.assertEqual(status, 201)
        self.assertEqual(len(calls), 1)

    def test_exempt_passes_and_traces(self):
        err = io.StringIO()
        with redirect_stderr(err):
            (status, _h, _p), calls = self._call(
                "POST",
                "/repos/TSSL-ISI/sword-world-2-5-1/pulls",
                {"title": "題", "body": ZH},
                env={"TEAM_LANG_EXEMPT": "1"})
        self.assertEqual(status, 201)
        self.assertEqual(len(calls), 1)
        self.assertIn("豁免已使用", err.getvalue())

    def test_gate_follows_setting_change(self):
        path = "/repos/TSSL-ISI/sword-world-2-5-1/issues/1/comments"
        (status, _h, _p), calls = self._call(
            "POST", path, {"body": ZH})
        self.assertEqual((status, calls), (422, []))
        with mock.patch.object(langrules, "REPO_LANG", ()):
            (status, _h, _p), calls = self._call(
                "POST", path, {"body": ZH})
            self.assertEqual(status, 201)
            self.assertEqual(len(calls), 1)
        zh = ({"kind": "owner", "lang": "zh-CN",
               "owner": {"id": 371498927, "login": "TSSL-ISI",
                         "login_aliases": ("TSSL-ISI",)}},)
        with mock.patch.object(langrules, "REPO_LANG", zh):
            (status, _h, _p), calls = self._call(
                "POST", path, {"body": ZH})
            self.assertEqual(status, 201)
            self.assertEqual(len(calls), 1)

    def test_org_read_not_gated(self):
        (status, _h, _p), calls = self._call(
            "GET", "/repos/TSSL-ISI/sword-world-2-5-1/issues/1", None)
        self.assertEqual(status, 201)
        self.assertEqual(len(calls), 1)


class DoctorTsslShimTest(unittest.TestCase):
    def test_doctor_maintains_both_shims(self):
        with tempfile.TemporaryDirectory() as tmp:
            personal = os.path.join(tmp, "gh.py")
            tssl = os.path.join(tmp, "tssl", "bin", "gh.py")
            os.makedirs(os.path.dirname(tssl))
            with open(tssl, "w") as f:
                f.write("# old tssl helper\n")
            status, detail = team.doctor_connector_check(
                gh_path=personal, clone=ROOT, me="bai15",
                tssl_path=tssl)
            self.assertEqual(status, "PASS")
            self.assertIn("已自动安装", detail)
            with open(tssl) as f:
                text = f.read()
            self.assertIn("custom.github-tssl", text)
            self.assertIn(connector_gh.SHIM_MARKER, text)
            with open(tssl + ".pre-connector-gh") as f:
                self.assertEqual(f.read(), "# old tssl helper\n")
            # 已装重跑零动作、说明不含自动安装字样（next 静默）
            status, detail = team.doctor_connector_check(
                gh_path=personal, clone=ROOT, me="bai15",
                tssl_path=tssl)
            self.assertEqual(status, "PASS")
            self.assertNotIn("已自动安装", detail)
            self.assertFalse(
                os.path.exists(tssl + ".pre-connector-gh.2"))


class OrgPermissionScopeTest(unittest.TestCase):
    def test_block_scopes_permission_to_issue_and_mention(self):
        block = "".join(langrules.ORG_RULE_BLOCK)
        self.assertIn("组织仓 issue 与 @ 真人须用户逐次许可", block)
        self.assertIn("PR（开 PR、PR 内评论／verdict、合入）"
                      "不须逐次许可", block)
        self.assertNotIn("发帖", block)


class PitfallsPointerTest(unittest.TestCase):
    """设计文档指针注入：组织仓活简报带检查清单节与相关
    类别、画面文字指针；增量恒三行，非组织仓不误喂。"""

    def test_category_mapping(self):
        cases = [
            ("Supabase 迁移编号撞号", "F 环境部署＋G2 迁移编号"),
            ("画面の文案修正 ui-text", "E 画面"),
            ("イベントと既存データ互換", "C 存量兼容"),
            ("权限 grant と RLS 確認", "D 权限秘密"),
            ("同時書き込み競合 upsert", "B 写入并发"),
            ("データ読み取り 1000行切り捨て", "A 数据读取"),
            ("解冲突回退他人变更", "G Git 分担"),
            ("lint 常红清零", "H 测试确认"),
        ]
        for text, cat in cases:
            self.assertIn(cat, langrules.pitfall_categories(text),
                          text)
        self.assertEqual(langrules.pitfall_categories("build 失敗"),
                         [])

    def test_brief_carries_pointers_and_categories(self):
        rows = [_row("tssl#12", title="画面の文案修正"),
                _row("ops#1", title="Supabase 迁移工具单")]
        lines = render.render_wake_brief("bai15", rows=rows)
        text = "\n".join(lines)
        self.assertIn("docs/design/11-pitfalls.md §1", text)
        self.assertIn("E 画面", text)
        self.assertIn("docs/design/12-ui-text.md", text)
        # 非组织仓行的改动面不参与类别并集
        self.assertNotIn("G2 迁移编号", text)

    def test_brief_union_dedup_bounded(self):
        rows = [_row("tssl#12", title="Supabase 迁移"),
                _row("tssl#13", title="migration と画面表示")]
        block = langrules.org_block_for_brief(rows)
        pointer = [ln for ln in block
                   if "11-pitfalls" in ln or "12-ui-text" in ln
                   or "设计文档指针" in ln]
        self.assertEqual(len(pointer), 3)
        self.assertEqual(
            block[block.index(pointer[1])].count("G2 迁移编号"), 1)
        self.assertIn("E 画面", pointer[1])

    def test_no_hit_says_pick_from_directory(self):
        block = langrules.org_block_for_row(
            _row("tssl#12", title="通常の修正"))
        self.assertTrue(any("§1" in ln and "自选" in ln
                            for ln in block))

    def test_personal_row_no_pointer(self):
        lines = render.render_wake_brief(
            "bai15", rows=[_row("ops#1", title="画面迁移")])
        self.assertNotIn("11-pitfalls", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
