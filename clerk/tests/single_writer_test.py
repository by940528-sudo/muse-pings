"""单写者声明 lint（工具重构二轮终稿第 12 条，ops#648）。

声明正本在 store.SINGLE_WRITERS：每类仓内数据恰一个写入者
（角色）＋允许构造写操作的模块名单。本文件是机械执法（与
layering_test/criteria_single_test 同款，检测放测试）：AST 扫
生产代码的写入口——store.Write/write_file/publish/transact/
attempt_write、后端原语 put_contents/delete_contents/
batch_write、本地直写 open(...,"w"/"a")——路径可判定时按
类别核模块在名单内，路径判不定时核模块至少在某一类名单
内（名单外模块碰任何写入口即红）。store.py 本身是写路径
实现、gh/transport.py 是传输原语，二者不在扫描面。

验收（ops#648）：①夹具名单外模块写某类数据报红、名单内
通过；②声明表覆盖全部数据类别且每类恰一写入者；③既有
测试绿（全量另跑）。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)

import store  # noqa: E402

WRITE_METHODS = {"Write", "write_file", "publish", "transact",
                 "attempt_write", "put_contents",
                 "delete_contents", "batch_write"}
# 写路径实现与传输原语本身不扫（其调用方才是写入者）
EXEMPT = {"store.py"}
# 路径构造函数的类别（实测：team 行路径、批次台账路径）
PATH_HELPERS = {"row_path": "board",
                "batch_ledger_path": "batch-ledger"}
# iolive 的目录名属性（live=board/board-archive，
# shadow=board-shadow* 同归 board 类核模块）
DIR_ATTRS = {"board_dir_name": "board/",
             "archive_dir_name": "board-archive/"}

DECLARED = {row["category"]: row for row in store.SINGLE_WRITERS}
ALL_MODULES = {m for row in store.SINGLE_WRITERS
               for m in row["modules"]}


def _path_prefixes(node, assigns, depth=0):
    """路径表达式 -> 可判定的字面前缀集合。认字符串常量、
    f-string 首段、os.path.join 的字面段、已知路径构造
    函数、同名变量的全部简单赋值（多函数同名变量取并集，
    任一候选类别名单外即红——宁严勿漏）。"""
    if depth > 3:
        return set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.JoinedStr):
        out = ""
        for part in node.values:
            if isinstance(part, ast.Constant):
                out += str(part.value)
            elif isinstance(part, ast.FormattedValue) and \
                    isinstance(part.value, ast.Attribute) and \
                    part.value.attr in DIR_ATTRS and not out:
                out += DIR_ATTRS[part.value.attr]
            else:
                break
        return {out} if out else set()
    if isinstance(node, ast.Call):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) \
            else getattr(func, "id", "")
        if name in PATH_HELPERS:
            return {DECLARED[PATH_HELPERS[name]]["paths"][0]}
        if name == "join":
            segs = [sorted(_path_prefixes(a, assigns, depth + 1))
                    for a in node.args]
            out = {""}
            for opts in segs:
                out = {(o + "/" + s.strip("/")).strip("/")
                       for o in out for s in (opts or [""])}
                if len(out) > 16:
                    break
            return {o + "/" for o in out if o}
    if isinstance(node, ast.Name):
        out = set()
        for val in assigns.get(node.id, []):
            out |= _path_prefixes(val, assigns, depth + 1)
        return out
    return set()


def _branch_of(call):
    for kw in call.keywords:
        if kw.arg == "branch" and isinstance(kw.value, ast.Constant):
            return kw.value.value
        if kw.arg == "branch" and isinstance(kw.value, ast.Name) \
                and kw.value.id == "STAMPS_BRANCH":
            return "stamps"
    return None


def violations(module, source):
    """单模块源码 -> 单写者违规列表（空=通过）。"""
    tree = ast.parse(source, module)
    assigns = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            assigns.setdefault(node.targets[0].id,
                               []).append(node.value)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) \
            else getattr(func, "id", "")
        is_open_write = name == "open" and len(node.args) > 1 \
            and isinstance(node.args[1], ast.Constant) \
            and node.args[1].value in ("w", "a", "wb", "ab")
        # 写入口只认属性调用（store.Write/STORE.transact 形）；
        # 裸名同名本地函数（如 worldio.publish 快照发布）不算
        if not (isinstance(func, ast.Attribute)
                and name in WRITE_METHODS) and not is_open_write:
            continue
        # 路径实参：Write/write_file/open 首参；
        # put/delete_contents 第二参（首参 repo）
        idx = 1 if name in ("put_contents", "delete_contents") else 0
        paths = _path_prefixes(node.args[idx], assigns) \
            if len(node.args) > idx else set()
        branch = _branch_of(node)
        rows = {}
        for p in paths:
            row = store.writer_for_path(p, branch)
            if row is not None:
                rows[row["category"]] = (row, p)
        if not rows and branch is not None:
            brows = [r for r in store.SINGLE_WRITERS
                     if branch in (r["branch"] if isinstance(
                         r["branch"], tuple) else (r["branch"],))]
            if brows and not any(module in r["modules"]
                                 for r in brows):
                out.append(f"{module}:{node.lineno} 写 {branch} "
                           "分支不在任一该分支类别名单内")
            continue
        if not rows:
            if name != "open" and module not in ALL_MODULES:
                out.append(f"{module}:{node.lineno} {name} 写入口"
                           "不在任一单写者名单内")
            continue
        for row, p in rows.values():
            if module not in row["modules"]:
                out.append(
                    f"{module}:{node.lineno} 写 {row['category']} "
                    f"类数据（{p}），写入者应为 {row['writer']}，"
                    f"允许模块 {row['modules']}")
    return out


def _production_files():
    out = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in (".git", "tests", "__pycache__",
                                "board", "board-archive", "stamps",
                                "metrics", "inbox", "transfer",
                                "board-shadow", "clerk-drafts")]
        for name in files:
            if name.endswith(".py") or name == "team":
                rel = os.path.relpath(os.path.join(base, name), ROOT)
                if rel not in EXEMPT:
                    out.append(rel)
    return sorted(out)


class DeclarationTest(unittest.TestCase):
    def test_categories_cover_measured_data_and_one_writer(self):
        self.assertEqual(
            set(DECLARED),
            {"board", "archive", "stamps", "batch-ledger",
             "world", "clerk-metrics", "patrol-inbox",
             "transfer", "gitmonitor-mirror", "org-facts"})
        for row in store.SINGLE_WRITERS:
            self.assertTrue(row["writer"].strip(), row)
            self.assertTrue(row["paths"], row)
            self.assertTrue(row["modules"], row)
            for m in row["modules"]:
                self.assertTrue(
                    os.path.isfile(os.path.join(ROOT, m)),
                    f"{row['category']} 名单模块不存在：{m}")

    def test_writer_for_path_longest_prefix_and_branch(self):
        self.assertEqual(
            store.writer_for_path("stamps/batches/1.tsv",
                                  "stamps")["category"],
            "batch-ledger")
        self.assertEqual(
            store.writer_for_path("stamps/bai8.txt",
                                  "stamps")["category"], "stamps")
        self.assertEqual(
            store.writer_for_path("metrics/rest-clerk.json",
                                  "main")["category"],
            "clerk-metrics")
        self.assertEqual(
            store.writer_for_path("metrics/latency.json",
                                  "world")["category"], "world")
        self.assertIsNone(store.writer_for_path("README.md"))
        # board 正本只在孤儿分支：main 面 board/ 无写入者声明
        self.assertEqual(store.writer_for_path(
            "board/1.tsv", "board")["category"], "board")
        self.assertIsNone(store.writer_for_path(
            "board/1.tsv", "main"))


class LintFixtureTest(unittest.TestCase):
    """验收①：名单外写报红、名单内通过。"""

    def test_outsider_writing_board_is_red(self):
        src = ('import store\n'
               'store.Store(b).write_file("board/1.tsv", "x", "m")\n')
        self.assertTrue(violations("derive.py", src))

    def test_insider_writing_board_passes(self):
        src = ('import store\n'
               'store.Store(b).write_file("board/1.tsv", "x", "m")\n')
        self.assertEqual(violations("team", src), [])
        self.assertEqual(violations("reconciler/apply.py", src), [])

    def test_doorbell_stamps_passes_board_red(self):
        ok = 's.write_file(f"stamps/{me}.txt", c, m, branch="stamps")\n'
        self.assertEqual(violations("doorbell.py", ok), [])
        bad = 's.write_file("board/1.tsv", c, m)\n'
        self.assertTrue(violations("doorbell.py", bad))

    def test_outsider_local_write_and_transact_red(self):
        self.assertTrue(violations(
            "derive.py", 'open("board/1.tsv", "w").write(x)\n'))
        self.assertTrue(violations(
            "derive.py", "STORE.transact(plan, msg)\n"))
        self.assertEqual(violations(
            "patrol.py", 'open("inbox/patrol.md", "w").write(x)\n'),
            [])

    def test_world_publish_only_worldbuild(self):
        src = 'store.Store(b).publish(plan, msg, branch="world")\n'
        self.assertEqual(violations("worldbuild.py", src), [])
        self.assertTrue(violations("team", src))


class ProductionLintTest(unittest.TestCase):
    def test_production_writes_within_declaration(self):
        bad = []
        for rel in _production_files():
            with open(os.path.join(ROOT, rel),
                      encoding="utf-8") as f:
                bad += violations(rel, f.read())
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
