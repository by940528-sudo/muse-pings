#!/usr/bin/env python3
"""模块名遮蔽守卫：函数内给顶层导入名赋值会使该名在整个函数内变局部，
同函数内对模块的引用在赋值前执行即 UnboundLocalError（板行 5018：
cmd_stuck 局部字典 gh 遮蔽模块 gh，stuck --json 崩、巡查 JSON 解析失败）。
本测试 AST 扫描 team 与 clerk/*.py：任一函数（含嵌套）不得对所在文件
顶层导入名做赋值（含推导式目标、for/with/except 目标）；参数同名不在
此列（调用方显式注入）。用法：python3 clerk/tests/shadow_test.py [-v]"""
import ast
import glob
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def imported_names(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name != "*":
                    names.add(a.asname or a.name)
    return names


def shadow_violations(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    imports = imported_names(tree)
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(node):
            if (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
                    and n.id in imports):
                bad.append(f"{path}:{n.lineno} {node.name} 给导入名 {n.id} 赋值")
    return bad


class ShadowTest(unittest.TestCase):
    def test_no_import_shadowing(self):
        files = [os.path.join(ROOT, "team")]
        files += sorted(glob.glob(os.path.join(ROOT, "clerk", "*.py")))
        bad = []
        for path in files:
            bad += shadow_violations(path)
        self.assertEqual(bad, [], "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
