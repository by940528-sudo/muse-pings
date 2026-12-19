#!/usr/bin/env python3
"""thin_shell 薄壳装载器夹具（by940528-sudo/muse-ops#692
板行 5253，裁定见该单板行 5248 回帖）。

用法：python3 clerk/tests/thin_shell_test.py [-v]
覆盖：仓内正文装载＋缓存刷新＋状态落盘、装载失败走上一版
缓存兜底且 alert 非空、无缓存走内嵌最小兜底不静默、损坏
正文不进缓存、旧版回退留痕、薄壳只含身份参数与装载逻辑、
门铃版本戳状态新鲜度判读。IO 全在临时目录，不碰网络/git
远端（fetch 关闭、克隆目录为临时目录）。
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import doorbell  # noqa: E402
import thin_shell  # noqa: E402

NOW = 1_800_000_000
BODY = ("模板版本: team-next-template-v9\n身份：我是 <代号>。\n"
        + "正文填充。\n" * 120
        + "python3 ./doorbell.py --as <代号> --root <克隆路径>\n"
        + "python3 ./team next --as <代号>\n")


class ThinShellTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "clone")
        self.state = os.path.join(self.tmp.name, "state")
        os.makedirs(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def write_body(self, text=BODY):
        with open(os.path.join(self.root, "team-next-body.md"),
                  "w", encoding="utf-8") as f:
            f.write(text)

    def load(self, **kw):
        kw.setdefault("fetch", False)
        kw.setdefault("now", NOW)
        return thin_shell.load_body("bai6", self.root, self.state, **kw)

    def test_load_local_body_caches_and_stamps_state(self):
        self.write_body()
        text, state = self.load()
        self.assertEqual(text, BODY)
        self.assertEqual(state["template_ver"],
                         "team-next-template-v9")
        # 临时目录非 git 克隆：远端读失败降级 local 且 alert 记因
        self.assertEqual(state["template_src"], "local")
        self.assertIn("origin/main", state["alert"])
        with open(thin_shell.cache_path(self.state, "bai6"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), BODY)
        with open(thin_shell.state_path(self.state, "bai6"),
                  encoding="utf-8") as f:
            self.assertEqual(json.load(f)["template_ver"],
                             "team-next-template-v9")
        rendered = thin_shell.render(text, "bai6", self.root)
        self.assertIn("我是 bai6", rendered)
        self.assertNotIn("<代号>", rendered)

    def test_drill_fallback_uses_cache_with_alert(self):
        self.write_body()
        self.load()
        text, state = self.load(drill=True)
        self.assertEqual(text, BODY)
        self.assertEqual(state["template_src"], "cache")
        self.assertIn("drill", state["alert"])

    def test_no_cache_falls_back_to_embedded_minimal(self):
        text, state = self.load(drill=True)
        self.assertEqual(state["template_src"], "fallback")
        self.assertEqual(state["template_ver"],
                         "team-next-template-fallback")
        self.assertIn("doorbell.py", text)
        self.assertIn("team next", text)
        self.assertTrue(state["alert"])

    def test_corrupt_body_not_cached(self):
        self.write_body("模板版本: team-next-template-v9\n太短\n")
        _text, state = self.load()
        self.assertEqual(state["template_src"], "fallback")
        self.assertFalse(os.path.exists(
            thin_shell.cache_path(self.state, "bai6")))

    def test_legacy_rollback_body(self):
        with open(os.path.join(self.root, "team-next-task.md"),
                  "w", encoding="utf-8") as f:
            f.write("# 安装说明\n\n模板版本: team-next-template-v2\n"
                    "身份：我是 <代号>，克隆 <本机 muse-pings 克隆路径>\n")
        text = thin_shell.legacy_body(self.root)
        self.assertTrue(text.startswith("模板版本:"))
        rendered = thin_shell.render(text, "bai6", self.root)
        self.assertIn("bai6", rendered)
        self.assertIn(self.root, rendered)

    def test_shell_only_identity_and_loader(self):
        shell = thin_shell.shell_text("bai6", self.root)
        self.assertIn("薄壳版本: team-next-shell-v1", shell)
        self.assertIn("thin_shell.py load --as bai6", shell)
        self.assertIn("team-next-bai6", shell)
        # 壳不内嵌模板正文段落（正文升级不改壳）
        self.assertNotIn("批量读写严禁逐文件", shell)
        self.assertNotIn("审核拦截升级路径", shell)
        # 装载器失败时壳内最小兜底：直跑门铃＋team next 不停摆
        self.assertIn("doorbell.py", shell)
        self.assertIn("team next", shell)

    def test_doorbell_template_state_freshness(self):
        self.write_body()
        self.load()
        st = doorbell.template_state(self.state, "bai6", NOW + 60)
        self.assertEqual(st["template_ver"],
                         "team-next-template-v9")
        self.assertEqual(st["template_src"], "local")
        # 过期状态不冒充本轮装载；他人状态不串用；无状态 none
        self.assertEqual(
            doorbell.template_state(self.state, "bai6",
                                    NOW + 3 * 3600)["template_ver"],
            "none")
        self.assertEqual(
            doorbell.template_state(self.state, "bai7",
                                    NOW + 60)["template_ver"],
            "none")
        self.assertEqual(
            doorbell.template_state(self.tmp.name, "bai6",
                                    NOW)["template_src"], "none")


if __name__ == "__main__":
    unittest.main()
