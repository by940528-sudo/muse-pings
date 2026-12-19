#!/usr/bin/env python3
"""八模块收尾验收（ops#661 终稿第 7 条）：schema/render/rules
唯一实现位置、旧模块名零命中、解析序列化往返、呈现同源、
policy 阈值单点。断言钉行为（EXP-0011），不钉实现形状。"""
import ast
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import render  # noqa: E402
import schema  # noqa: E402
from rules import policy  # noqa: E402

OLD_MODULES = ("facts", "boardsnap", "boardhist", "teamquery", "wakebrief")


def _prod_files():
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in
                  (".git", "board", "board-archive", "__pycache__")]
        for fn in fns:
            if fn.endswith(".py") or fn == "team":
                yield os.path.join(dp, fn)


class UniqueModuleTest(unittest.TestCase):
    def test_old_modules_deleted(self):
        for name in OLD_MODULES:
            self.assertFalse(os.path.exists(os.path.join(ROOT, name + ".py")),
                             name)

    def test_old_module_names_zero_hits(self):
        hits = []
        for path in _prod_files():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    hits += [(path, a.name) for a in node.names
                             if a.name.split(".")[0] in OLD_MODULES]
                elif isinstance(node, ast.ImportFrom):
                    if (node.module or "").split(".")[0] in OLD_MODULES:
                        hits.append((path, node.module))
        self.assertEqual(hits, [])

    def test_new_modules_exist(self):
        for rel in ("schema.py", "render.py", "rules/policy.py",
                    "store.py", "flags.py"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, rel)), rel)


class SchemaRoundtripTest(unittest.TestCase):
    def test_row_meta_ref_roundtrip(self):
        row = {"id": 4575, "owner": "bai13", "state": "doing",
               "blocked_by": [4561], "lease_until": 123, "gen": 2,
               "ref": "ops#661", "title": "收尾", "updated": 456,
               "kind": "work", "src": "", "due": 0, "holder": "bai13:s",
               "meta": schema.fmt_meta({"a": "x y", "b": "1"}),
               "branch": "b", "next": "", "wo": ""}
        self.assertEqual(schema.parse_board(schema.dump_row(row)), [row])
        self.assertEqual(schema.parse_meta(row["meta"]),
                         {"a": "x y", "b": "1"})
        self.assertEqual(schema.parse_ref("by940528-sudo/muse-ops#661"),
                         ("ops", 661))
        self.assertEqual(schema.make_ref("muse-ops", 661), "ops#661")

    def test_stamp_parse(self):
        got = schema.parse_stamp("100\nused_pct: 10\nquota_rem: 20\n")
        self.assertEqual(got["epoch"], 100)
        self.assertEqual(got["used_pct"], 10)


class RenderSameSourceTest(unittest.TestCase):
    def _snap(self):
        row = {"id": 1, "owner": "pool", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "ops#661", "title": "收尾", "updated": 100,
               "kind": "work", "src": "", "due": 0, "holder": "",
               "meta": "", "branch": "", "next": "", "wo": ""}
        return {"rows": [row], "archived_rows": [], "all_rows": [row],
                "stamps": {}, "stamp_epochs": {}, "stamp_meta": {},
                "archived_ids": set(), "bad_files": [], "members": ()}

    def test_query_text_and_json_same_dict(self):
        res = render.find_result(self._snap(), "ops#661", now=200)
        text = "\n".join(render.fmt_find(res))
        self.assertIn("ops#661", text)
        self.assertEqual(json.loads(json.dumps(res))["kind"], res["kind"])

    def test_wake_brief_renders(self):
        lines = render.render_wake_brief("bai13", rows=(), inbox=(),
                                         pool=(), relay=(), now=200)
        self.assertTrue(lines)
        self.assertIn(render.FIRST_LINE, lines[0])


class PolicySinglePointTest(unittest.TestCase):
    def test_thresholds_defined_only_in_policy(self):
        names = {n for n in dir(policy) if n.endswith(("_SEC", "_DAYS"))}
        self.assertIn("STALE_THRESHOLD_SEC", names)
        offenders = []
        for path in _prod_files():
            if path.endswith(os.path.join("rules", "policy.py")):
                continue
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in tree.body:
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id in names and \
                                isinstance(node.value, ast.BinOp):
                            offenders.append((path, t.id))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
