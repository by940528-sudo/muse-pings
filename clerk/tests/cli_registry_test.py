#!/usr/bin/env python3
"""team 命令注册表验收（终稿第 10 条，by940528-sudo/muse-ops#656）。

行为断言：①帮助由注册表生成（长度/内容）；②每命令 guard 三态
（身份不符、超额度、参数非法）经注册表统一路径；③命令实现内
无散落写板逻辑（写走 store 单点）；④既有测试绿（同批跑
team_test 等）。离线断言，不碰网络、不落真板。
"""
import ast
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import cli  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1796837700
OVER = {"used_pct": "95", "quota_rem": "100",
        "reset_at": "2026-12-16 20:06 JST"}
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2026-12-16 20:06 JST"}


class RegistryShapeTest(unittest.TestCase):
    def test_every_command_declares_guard_surface_and_mutator(self):
        for name in team.COMMANDS.names():
            spec = team.COMMANDS[name]
            self.assertTrue(callable(spec.mutator), name)
            self.assertIn(spec.identity, ("required", "optional"), name)
            self.assertIsInstance(spec.positional, str, name)
            if not spec.internal:
                self.assertTrue(spec.usage.startswith("team " + name),
                                name)

    def test_registry_rejects_duplicate_and_missing_mutator(self):
        cmd = cli.Command("x", usage="team x", mutator=lambda ctx: 0)
        with self.assertRaises(ValueError):
            cli.Registry([cmd, cmd])
        with self.assertRaises(ValueError):
            cli.Registry([cli.Command("y", usage="team y")])

    def test_help_generated_from_registry_length_and_content(self):
        text = team.COMMANDS.help_text()
        # 长度断言沿用：注册表化前后帮助面同宽（merge usage 补
        # 自合段后实测 3130 字节级，界随登记面更新不放宽内容断言）
        self.assertLess(len(text.encode("utf-8")), 3200)
        lines = text.splitlines()
        self.assertEqual(len(lines),
                         3 + len(team.COMMANDS.public_names()))
        for name in team.COMMANDS.public_names():
            self.assertIn("  " + team.COMMANDS[name].usage, lines)
        for name in team.COMMANDS.public_names():
            one = team.COMMANDS.help_text(name)
            self.assertTrue(
                one.startswith("usage: " + team.COMMANDS[name].usage),
                name)
            if team.COMMANDS[name].example:
                self.assertIn("示例: " + team.COMMANDS[name].example,
                              one)


class GuardThreeStatesTest(unittest.TestCase):
    """每命令 guard 三态经注册表统一路径：身份不符、参数非法
    逐命令断言；超额度只约束声明 quota_guard 的 claim。"""

    def test_identity_mismatch_every_command(self):
        for name in team.COMMANDS.names():
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    team.COMMANDS.identity_gate(
                        "not-a-member", name, teamlib.MEMBER_SHAPE),
                    2, name)
                rc = team.COMMANDS.identity_gate(
                    "", name, teamlib.MEMBER_SHAPE)
                if team.COMMANDS[name].identity == "optional":
                    self.assertIsNone(rc, name)
                else:
                    self.assertEqual(rc, 2, name)
                self.assertIsNone(
                    team.COMMANDS.identity_gate(
                        "bai2", name, teamlib.MEMBER_SHAPE), name)

    def test_illegal_param_every_command(self):
        for name in team.COMMANDS.names():
            with contextlib.redirect_stderr(io.StringIO()):
                rc, _a, _g = team.COMMANDS.cli_guard(
                    [name, "--bogus-flag", "--as", "bai2"])
            self.assertEqual(rc, 2, name)
        # 位置参数非法：dispatch 的 positional guard 在 mutator
        # 前拒收（行号非数字零副作用）
        for name in team.COMMANDS.names():
            if team.COMMANDS[name].positional.startswith("row"):
                with contextlib.redirect_stderr(io.StringIO()):
                    rc = team.COMMANDS.dispatch(
                        "bai2", [name, "not-a-row"])
                self.assertEqual(rc, 2, name)

    def test_quota_gate_only_on_claim_via_registry(self):
        self.assertIs(team.COMMANDS["claim"].quota_guard,
                      team.claim_quota_gate)
        for name in team.COMMANDS.names():
            if name != "claim":
                self.assertIsNone(team.COMMANDS[name].quota_guard,
                                  name)
        orig = team.BEGIN_INFO.get("report")
        try:
            team.BEGIN_INFO["report"] = dict(OVER)
            verdict, msg = team.COMMANDS.quota_check("claim", "bai2", T)
            self.assertEqual(verdict, "block")
            self.assertIn("额度门拒绝", msg)
            team.BEGIN_INFO["report"] = dict(UNDER)
            verdict, _msg = team.COMMANDS.quota_check(
                "claim", "bai2", T)
            self.assertEqual(verdict, "pass")
            # 未声明额度门的命令统一路径恒放行
            self.assertEqual(
                team.COMMANDS.quota_check("done", "bai2", T),
                ("pass", None))
        finally:
            team.BEGIN_INFO["report"] = orig

    def test_unknown_command_refused_by_dispatch(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(
                team.COMMANDS.dispatch("bai2", ["no-such-cmd"]), 2)


class WriteViaStoreTest(unittest.TestCase):
    def test_no_scattered_board_writes_in_command_impls(self):
        with open(os.path.join(ROOT, "team"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        store_writers = set()
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Attribute)
                        and sub.attr == "transact"
                        and isinstance(sub.value, ast.Name)
                        and sub.value.id == "STORE"):
                    store_writers.add(node.name)
                # 命令实现不直调传输层写接口
                if node.name.startswith(("cmd_", "_run_")):
                    self.assertNotIn(
                        getattr(sub, "attr", ""),
                        ("put_contents", "api_write", "api_cas_write"),
                        node.name)
        # 写板单点：行事务＋批次台账预留/释放，无其他散落写点
        self.assertEqual(
            store_writers,
            {"transact_rows", "reserve_batch_claim",
             "release_batch_reservation"})

    def test_guard_mutator_split_add_and_claim_ref(self):
        # guard 非法参数当场拒、未落行（不经 begin/transact）
        with self.assertRaises(team.BusinessError):
            team.guard_add("bai2", "not-an-owner", "标题", "ops#656")
        with self.assertRaises(team.BusinessError):
            team.guard_claim_ref("bai2", "not-a-ref")
        got = team.guard_add("bai2", "pool", "[全队] 标题", "ops#656")
        self.assertTrue(got["broadcast"])


if __name__ == "__main__":
    unittest.main()
