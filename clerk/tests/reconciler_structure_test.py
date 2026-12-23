#!/usr/bin/env python3
"""reconciler 结构测试（by940528-sudo/muse-ops#653 derive 单引擎与
文员拆解切换，终稿第 2/3 条）。

钉交付契约：clerk.py 转发壳与旧三块（clerk_actions/clerk_routing/
clerk_predicates/iolive）删除；判据住 rules.predicates、动作按类住
reconciler 包、每个顶层定义只住一处；依赖方向判据 <- 动作 <- 入口
（判据不 import reconciler、动作类不 import entry，防环）；生产代码
逐事件 plan_* 与 shadow 模式零命中；落行去重：手工行与自动行同
义务并发只落一行。行为回归由 replay/derive 回放等既有测试承重。

用法：python3 clerk/tests/reconciler_structure_test.py [-v]
"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, ROOT)
import schema  # noqa: E402
import reconciler  # noqa: E402
import store  # noqa: E402
from reconciler import apply as apply_mod  # noqa: E402
from reconciler import entry  # noqa: E402

BLOCK_FILES = [
    "rules/predicates.py", "rules/scans.py", "rules/command.py",
    "reconciler/common.py", "reconciler/review.py", "reconciler/close.py",
    "reconciler/hygiene.py", "reconciler/commands.py",
    "reconciler/misc.py", "reconciler/xrepo.py",
    "reconciler/mergeaudit.py",
    "reconciler/apply.py", "reconciler/entry.py",
]


def top_level_defs(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id) if target.id != "_ROOT" else None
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


class ReconcilerStructureTest(unittest.TestCase):
    def test_old_shell_and_blocks_deleted(self):
        for rel in ("clerk/clerk.py", "clerk/clerk_actions.py",
                    "clerk/clerk_routing.py", "clerk/clerk_predicates.py",
                    "clerk/iolive.py", "metrics_phase0.py"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, rel)), rel)

    def test_each_definition_lives_in_exactly_one_block(self):
        seen = {}
        for rel in BLOCK_FILES:
            for name in top_level_defs(os.path.join(ROOT, rel)):
                self.assertNotIn(
                    name, seen,
                    f"{name} 同时定义于 {seen.get(name)} 与 {rel}")
                seen[name] = rel
        self.assertGreaterEqual(len(seen), 148)

    def test_dependency_direction_no_cycles(self):
        pred_imports = imported_modules(
            os.path.join(ROOT, "rules/predicates.py"))
        self.assertNotIn("reconciler", pred_imports)
        for rel in BLOCK_FILES[1:-1]:
            self.assertNotIn(
                "entry", imported_modules(os.path.join(ROOT, rel)), rel)

    def test_entry_points_same_objects(self):
        self.assertIs(reconciler.main, entry.main)
        self.assertIs(reconciler.reconcile, entry.reconcile)
        self.assertIs(reconciler.normalize_event, entry.normalize_event)
        self.assertIs(reconciler.parse_verdict, schema.parse_verdict)
        self.assertIs(reconciler.parse_machine_line,
                      schema.parse_machine_line)

    def test_no_plan_or_shadow_in_production(self):
        bad = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in (
                ".git", "board", "board-archive", "inbox", "metrics",
                "transfer", "__pycache__", "tests")]
            for fn in filenames:
                if not fn.endswith((".py", ".yml")):
                    continue
                path = os.path.join(dirpath, fn)
                if os.path.relpath(path, ROOT) == "gates/mech_gates.py":
                    continue  # 灰名单改名登记表含旧键，属历史映射
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                for token in ("plan_", "shadow", "metrics_phase0",
                              "shadow_diff", "clerk.py"):
                    if token in text:
                        bad.append((os.path.relpath(path, ROOT), token))
        self.assertEqual(bad, [])

    def test_manual_and_auto_same_obligation_one_row(self):
        # 落行侧去重（附录第 1 条边界）：手工行已在板，自动行同义务
        # （ref 全称/大小写变体）并发落行只落一行——自动行被去重。
        now = 1797000000
        manual = {"id": 1, "owner": "pool", "state": "ready",
                  "blocked_by": [], "lease_until": 0, "gen": 1,
                  "ref": "ops#653", "title": "derive 单引擎切换",
                  "updated": now, "kind": "work", "src": "",
                  "due": 0, "holder": "", "meta": "", "branch": "",
                  "next": "", "wo": ""}
        backend = store.FakeBackend()
        act = {"kind": "x", "text": "x", "writes": 1, "draft": None,
               "row": {"owner": "pool", "state": "ready",
                       "ref": "by940528-sudo/MUSE-OPS#653",
                       "kind": "work", "src": "auto-653",
                       "title": "derive 单引擎切换！"}}
        res = apply_mod.ActionApplier(
            store.Store(backend), board_branch="main").apply([act], [manual], {}, now)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["skipped_dup"], ["auto-653"])
        self.assertEqual(backend.files, {})

    def test_gh_source_branch_imports_team_transport(self):
        # gh 来源分支的闭包引用 team_transport：该分支内必须
        # 先 import，否则运行时 NameError（live 分支的 import
        # 在另一条件分支、救不了 gh 路径；行为测试未覆盖此
        # 路径，静态钉住导入面。原 clerk_split_test 例随旧
        # clerk_routing 迁 reconciler/entry.py，ops#658 解冲突）。
        with open(os.path.join(ROOT, "reconciler/entry.py"),
                  encoding="utf-8") as f:
            tree = ast.parse(f.read())
        gh_blocks = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and any(isinstance(c, ast.Constant) and c.value == "gh"
                    for c in node.test.comparators)]
        self.assertTrue(gh_blocks, "找不到 --source gh 分支")
        for block in gh_blocks:
            used = {n.id for n in ast.walk(block)
                    if isinstance(n, ast.Name)
                    and isinstance(n.ctx, ast.Load)}
            if "team_transport" not in used:
                continue
            imported = {
                a.name.split(".")[0]
                for stmt in block.body
                if isinstance(stmt, ast.Import)
                for a in stmt.names}
            self.assertIn(
                "team_transport", imported,
                "gh 分支引用 team_transport 但分支内未 import")


if __name__ == "__main__":
    unittest.main()
