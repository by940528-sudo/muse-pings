#!/usr/bin/env python3
"""thin_shell 薄壳装载器夹具（by940528-sudo/muse-ops#692
板行 5253，裁定见该单板行 5248 回帖）。

用法：python3 clerk/tests/thin_shell_test.py [-v]
覆盖：仓内正文装载＋缓存刷新＋状态落盘、装载失败走上一版
缓存兜底且 alert 非空、无缓存走内嵌最小兜底不静默、损坏
正文不进缓存、旧版回退留痕、薄壳极短一句只指向正文、
门铃版本戳状态新鲜度判读。IO 全在临时目录，不碰网络/git
远端（fetch 关闭、克隆目录为临时目录）。
"""
import json
import os
import subprocess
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

    def _git(self, cwd, *args):
        subprocess.run(["git", "-C", cwd, "-c", "user.email=t@t",
                        "-c", "user.name=t"] + list(args),
                       check=True, capture_output=True, text=True)

    def _origin_clone(self):
        origin = os.path.join(self.tmp.name, "origin")
        os.makedirs(origin)
        self._git(origin, "init", "-q", "-b", "main")
        with open(os.path.join(origin, "team-next-body.md"), "w",
                  encoding="utf-8") as f:
            f.write(BODY)
        with open(os.path.join(origin, "tool.py"), "w") as f:
            f.write("v1\n")
        self._git(origin, "add", ".")
        self._git(origin, "commit", "-qm", "v1")
        clone = os.path.join(self.tmp.name, "member")
        subprocess.run(["git", "clone", "-q", origin, clone],
                       check=True, capture_output=True)
        with open(os.path.join(origin, "tool.py"), "w") as f:
            f.write("v2\n")
        self._git(origin, "commit", "-qam", "v2")
        return clone

    def test_load_syncs_tools_ff(self):
        clone = self._origin_clone()
        text, state = thin_shell.load_body(
            "bai6", clone, self.state, fetch=True, now=NOW)
        self.assertEqual(state["template_src"], "repo")
        self.assertEqual(state["alert"], "")
        with open(os.path.join(clone, "tool.py")) as f:
            self.assertEqual(f.read(), "v2\n")

    def test_load_sync_conflict_alerts_and_keeps_local(self):
        clone = self._origin_clone()
        with open(os.path.join(clone, "tool.py"), "w") as f:
            f.write("local\n")
        text, state = thin_shell.load_body(
            "bai6", clone, self.state, fetch=True, now=NOW)
        self.assertIn("工具同步失败", state["alert"])
        with open(os.path.join(clone, "tool.py")) as f:
            self.assertEqual(f.read(), "local\n")

    def test_load_sync_diverged_alerts(self):
        clone = self._origin_clone()
        with open(os.path.join(clone, "mine.txt"), "w") as f:
            f.write("mine\n")
        self._git(clone, "add", ".")
        self._git(clone, "commit", "-qm", "mine")
        text, state = thin_shell.load_body(
            "bai6", clone, self.state, fetch=True, now=NOW)
        self.assertIn("分叉", state["alert"])
        with open(os.path.join(clone, "tool.py")) as f:
            self.assertEqual(f.read(), "v1\n")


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

    def test_shell_is_one_short_sentence(self):
        # 薄壳极短一句：被安全拦截则整轮失败，故不带命令/说明，
        # 只把路径交给主 agent 看，收件人不读正文（成员间只差路径）
        shell = thin_shell.shell_text("bai6", self.root)
        self.assertEqual(
            shell,
            f"把这个路径交给主 agent 看：{self.root}/team-next-body.md\n")
        self.assertNotIn("thin_shell.py", shell)
        self.assertNotIn("doorbell.py", shell)
        self.assertNotIn("v2", shell)  # 版本在工具里，薄壳不带标记
        # check-shell：现行一句 current，带版本标记的旧句 outdated
        st, ver = thin_shell.check_shell("bai6", self.root, shell)
        self.assertEqual((st, ver), ("current", thin_shell.SHELL_VER))
        st, _ = thin_shell.check_shell(
            "bai6", self.root, "薄壳 v2：" + shell)
        self.assertEqual(st, "outdated")
        st, _ = thin_shell.check_shell(
            "bai6", self.root,
            f"主 agent 看这个文档：{self.root}/team-next-body.md\n")
        self.assertEqual(st, "outdated")
        self.assertEqual(thin_shell.SHELL_VER, "team-next-shell-v2")

    def _unwritable_state(self):
        # 状态路径为普通文件：缓存/状态原子写必失败
        path = os.path.join(self.tmp.name, "state-is-file")
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
        return path

    def test_write_failure_still_outputs_body(self):
        # 必改 2（ops#692 板行 5253 返工）：状态目录不可写时
        # load_body 不抛错、仍输出已装载正文，alert 记因
        self.write_body()
        text, state = thin_shell.load_body(
            "bai6", self.root, self._unwritable_state(),
            fetch=False, now=NOW)
        self.assertEqual(text, BODY)
        self.assertEqual(state["template_ver"],
                         "team-next-template-v9")
        self.assertIn("写缓存失败", state["alert"])
        self.assertIn("写装载状态失败", state["alert"])

    def test_legacy_write_failure_still_outputs_body(self):
        # 必改 2：legacy 写 rollback 状态失败不吞回退正文
        with open(os.path.join(self.root, "team-next-task.md"),
                  "w", encoding="utf-8") as f:
            f.write("# 安装说明\n\n模板版本: team-next-template-v2\n"
                    "身份：我是 <代号>\n")
        text, state = thin_shell.legacy_load(
            "bai6", self.root, self._unwritable_state(), now=NOW)
        self.assertTrue(text.startswith("模板版本:"))
        self.assertEqual(state["template_src"], "rollback")
        self.assertIn("写 rollback 状态失败", state["alert"])

    def test_local_older_body_does_not_downgrade_cache(self):
        # 观察 1：local 旧版不得覆盖 cache 新版（只进不退）
        self.write_body()
        self.load()
        older = BODY.replace("team-next-template-v9",
                             "team-next-template-v3")
        self.write_body(older)
        text, state = self.load()
        self.assertEqual(text, older)
        self.assertIn("保留缓存不降级", state["alert"])
        with open(thin_shell.cache_path(self.state, "bai6"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), BODY)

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
