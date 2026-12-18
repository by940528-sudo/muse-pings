#!/usr/bin/env python3
"""clerk.py 拆三块结构测试（by940528-sudo/muse-ops#313，设计 §9
Phase 5 任务 2：事件路由/谓词库/动作执行，判读残留清零）。

钉的是本单交付契约本身：clerk.py 只作入口转发、无判读/动作定义；
每个顶层定义只住三块之一（无重复定义）；clerk 转发面与三块同一
对象（旧调用面不分叉）；依赖方向谓词库 <- 动作执行 <- 事件路由
（谓词库不 import 另两块、动作执行不 import 路由，防环）。
行为回归由既有 replay/slashcmd/close_when 等测试承重，本文件不
复述行为断言。

用法：python3 clerk/tests/clerk_split_test.py [-v]
"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CLERK_DIR = os.path.join(HERE, "..")
sys.path.insert(0, CLERK_DIR)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import clerk as clerk_mod  # noqa: E402
import clerk_actions  # noqa: E402
import clerk_predicates  # noqa: E402
import clerk_routing  # noqa: E402
import facts  # noqa: E402

BLOCKS = {
    "clerk_predicates": clerk_predicates,
    "clerk_actions": clerk_actions,
    "clerk_routing": clerk_routing,
}


def top_level_defs(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
    return names


def imported_modules(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


class ClerkSplitTest(unittest.TestCase):
    def test_clerk_py_has_no_definitions(self):
        # 判读残留清零：入口文件零函数定义，只转发三块。
        self.assertEqual(
            top_level_defs(os.path.join(CLERK_DIR, "clerk.py")), [])

    def test_each_definition_lives_in_exactly_one_block(self):
        seen = {}
        for mod_name in BLOCKS:
            for name in top_level_defs(
                    os.path.join(CLERK_DIR, mod_name + ".py")):
                self.assertNotIn(
                    name, seen,
                    f"{name} 同时定义于 {seen.get(name)} 与 {mod_name}")
                seen[name] = mod_name
        # 三块合计定义量级防搬移整段丢失：原 168，CI 下架后 163；
        # R4 文本解析 13 定义下沉 facts、判读归位新增 5、别名删 7，
        # 现 148（精确行为由既有回归测试承重）。
        self.assertGreaterEqual(len(seen), 148)

    def test_clerk_facade_is_same_objects(self):
        for mod_name, mod in BLOCKS.items():
            for name in top_level_defs(
                    os.path.join(CLERK_DIR, mod_name + ".py")):
                self.assertIs(getattr(clerk_mod, name),
                              getattr(mod, name),
                              f"clerk.{name} 与 {mod_name}.{name} 分叉")

    def test_dependency_direction_no_cycles(self):
        pred_imports = imported_modules(
            os.path.join(CLERK_DIR, "clerk_predicates.py"))
        self.assertNotIn("clerk_actions", pred_imports)
        self.assertNotIn("clerk_routing", pred_imports)
        action_imports = imported_modules(
            os.path.join(CLERK_DIR, "clerk_actions.py"))
        self.assertNotIn("clerk_routing", action_imports)

    def test_routing_entry_points(self):
        self.assertIs(clerk_mod.main, clerk_routing.main)
        self.assertIs(clerk_mod.plan, clerk_routing.plan)
        self.assertIs(clerk_mod.normalize_event,
                      clerk_routing.normalize_event)
        # 文本解析单点 facts（R4）：转发面与 facts 同一对象，
        # 不经 predicates 二转。
        self.assertIs(clerk_mod.parse_verdict, facts.parse_verdict)
        self.assertIs(clerk_mod.parse_machine_line,
                      facts.parse_machine_line)
        self.assertIs(clerk_mod.emit, clerk_actions.emit)


if __name__ == "__main__":
    unittest.main()
