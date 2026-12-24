#!/usr/bin/env python3
"""规则注册表覆盖与字段断言（工具重构二轮终稿第 30 条）。

验收口径：①注册表覆盖全部规则且每条字段齐全——覆盖按
rules.registry 头部口径机械复算：判据单点清单、生产模块顶层
阈值常量、义务路由表三类集合与注册表逐项对齐，漏登记、
多登记、参数与实测值不一致即红；②注释出处灰名单夹具在
mech_gates_test；③既有测试绿。断言钉行为契约（EXP-0011），
灰名单基线集合只缩不增（EXP-0014）。
"""
import ast
import glob
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))

import teamlib  # noqa: E402
from rules.registry import REGISTRY  # noqa: E402

THRESHOLD_RE = re.compile(
    r"([A-Z][A-Z0-9_]*(_SEC|_DAYS|_MIN|_HOURS|_TTL|_LIMIT|_CAP|_PCT"
    r"|_THRESHOLD|_AFTER|_AGE|_STREAK|_REMAINING|_SAMPLE)"
    r"|THRESHOLD)$")
SCAN_GLOBS = ("*.py", "clerk/*.py", "rules/*.py", "reconciler/*.py",
              "gh/*.py", "gates/*.py")


def _single_points():
    path = os.path.join(ROOT, "clerk", "tests",
                        "criteria_single_test.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and \
                getattr(node.targets[0], "id", "") == "SINGLE_POINTS":
            return ast.literal_eval(node.value)
    raise AssertionError("SINGLE_POINTS 未找到")


def _threshold_constants():
    """{(相对路径, 常量名): 求值}，口径同 rules.registry 头。"""
    consts = {}
    for pat in SCAN_GLOBS:
        for path in sorted(glob.glob(os.path.join(ROOT, pat))):
            rel = os.path.relpath(path, ROOT)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), rel)
            for node in tree.body:
                if isinstance(node, ast.Assign) \
                        and len(node.targets) == 1 \
                        and isinstance(node.targets[0], ast.Name) \
                        and THRESHOLD_RE.match(node.targets[0].id):
                    consts[(rel, node.targets[0].id)] = node.value

    def evaluate(expr, rel, depth=0):
        if depth > 5:
            raise AssertionError(f"阈值表达式过深 {rel}")
        if isinstance(expr, ast.Constant):
            return expr.value
        if isinstance(expr, ast.BinOp):
            a = evaluate(expr.left, rel, depth + 1)
            b = evaluate(expr.right, rel, depth + 1)
            return {"Add": a + b, "Sub": a - b,
                    "Mult": a * b, "Div": a / b}[
                        type(expr.op).__name__]
        if isinstance(expr, ast.UnaryOp):
            return -evaluate(expr.operand, rel, depth + 1)
        if isinstance(expr, ast.Name):
            return evaluate(consts[(rel, expr.id)], rel, depth + 1)
        if isinstance(expr, ast.Attribute) \
                and isinstance(expr.value, ast.Name):
            for (f, n), e in consts.items():
                if n == expr.attr and \
                        f.rsplit("/", 1)[-1] == expr.value.id + ".py":
                    return evaluate(e, f, depth + 1)
        raise AssertionError(
            f"阈值表达式不可求值 {rel}: {ast.unparse(expr)}")

    return {key: evaluate(expr, key[0])
            for key, expr in consts.items()}


class RegistryShapeTest(unittest.TestCase):
    def test_fields_complete_and_ids_unique(self):
        ids = [e["id"] for e in REGISTRY]
        self.assertEqual(len(ids), len(set(ids)), "id 须唯一")
        for e in REGISTRY:
            self.assertEqual(
                set(e), {"id", "kind", "params", "since", "note",
                         "impl"}, e)
            self.assertIn(e["kind"],
                          ("criterion", "threshold", "route"), e)
            self.assertIsInstance(e["params"], dict, e)
            self.assertTrue(
                re.fullmatch(r"ops#\d+", e["since"])
                or e["since"] == "未考",
                f"since 须为来源单号或明示未考，不得猜填: {e}")
            self.assertTrue(e["note"].strip(), e)
            path, _, symbol = e["impl"].partition(":")
            self.assertTrue(symbol, e)
            self.assertTrue(
                os.path.isfile(os.path.join(ROOT, path)),
                f"impl 文件不存在: {e}")


# since 未考条目数棘轮：只许随溯源变小，不许新增未考登记
# （新规则登记时 since 必须写真实来源单号）。
UNKNOWN_SINCE_MAX = 68


class RegistryCoverageTest(unittest.TestCase):
    def test_unknown_since_only_shrinks(self):
        unknown = [e["id"] for e in REGISTRY if e["since"] == "未考"]
        self.assertLessEqual(
            len(unknown), UNKNOWN_SINCE_MAX,
            f"未考条目 {len(unknown)} 超棘轮 {UNKNOWN_SINCE_MAX}："
            "新登记须写真实来源单号，存量溯源后同步降棘轮")

    def test_criteria_cover_single_points(self):
        want = {f"criterion:{name}": f"{path}:{name}"
                for name, path in _single_points().items()}
        got = {e["id"]: e["impl"] for e in REGISTRY
               if e["kind"] == "criterion"}
        self.assertEqual(got, want)

    def test_thresholds_cover_constants_with_values(self):
        want = {f"threshold:{rel}:{name}": {name: value}
                for (rel, name), value
                in _threshold_constants().items()}
        got = {e["id"]: e["params"] for e in REGISTRY
               if e["kind"] == "threshold"}
        self.assertEqual(got, want)

    def test_routes_cover_obligation_routes(self):
        want = {}
        for kind, route in teamlib.OBLIGATION_ROUTES.items():
            want[f"route:{kind}"] = {
                "rank": route["rank"],
                "pool_targets": list(route["pool_targets"]),
                "inbox": route["inbox"],
                "board_carrier": route["board_carrier"],
                "machine": route["machine"]}
        got = {e["id"]: e["params"] for e in REGISTRY
               if e["kind"] == "route"}
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main(verbosity=2)
