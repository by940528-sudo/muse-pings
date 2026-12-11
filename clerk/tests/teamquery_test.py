#!/usr/bin/env python3
"""teamquery 用例层单测：show 结果 dict 与文本同源（EXP-0012）。
快照与版本由夹具注入，不碰网络与真实板。
用法：python3 clerk/tests/teamquery_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamgraph  # noqa: E402
import teamlib  # noqa: E402
import teamquery  # noqa: E402

NOW = 1796900000


def mkrow(rid, owner="bai1", state="ready", blocked_by=(), ref="", **kw):
    r = {"id": rid, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "lease_until": 0, "gen": 1,
         "ref": ref, "title": f"行{rid}", "updated": NOW - 100,
         "kind": "work", "src": "", "due": 0, "holder": "", "meta": ""}
    r.update(kw)
    return r


def snap_of(rows, arch=()):
    all_rows = list(rows) + list(arch)
    return {"rows": list(rows), "archived_rows": list(arch),
            "all_rows": all_rows, "stamps": {}, "stamp_epochs": {},
            "stamp_meta": {}, "archived_ids": {r["id"] for r in arch},
            "bad_files": [], "members": [],
            "is_review_row": lambda r: (r.get("kind") or "") == "review",
            "index": teamgraph.build_index(
                all_rows, {r["id"] for r in arch})}


class ShowTest(unittest.TestCase):
    def test_show_full(self):
        rows = [mkrow(1, state="done", ref="ops#9"),
                mkrow(2, state="doing", blocked_by=[1], ref="ops#9"),
                mkrow(3, state="ready", ref="ops#9")]
        snap = snap_of(rows)
        versions = [(NOW - 7200, mkrow(2, state="ready")),
                    (NOW - 3600, mkrow(2, state="doing"))]
        res = teamquery.show_result(snap, 2, NOW, versions=versions,
                                    with_chain=True)
        self.assertEqual(res["schema"], teamlib.QUERY_SCHEMA_VER)
        self.assertEqual(res["row"]["blocked"][0]["status"], "resolved")
        self.assertEqual(res["chain"]["fwd_depth"], 1)
        self.assertEqual(res["version_time"]["entered_at"], NOW - 3600)
        self.assertEqual([s["id"] for s in res["siblings"]], [1, 3])
        self.assertEqual([s["id"] for s in res["chain_rows"]["ancestors"]],
                         [1])
        text = "\n".join(teamquery.fmt_show(res))
        self.assertIn("前链深度 1", text)
        self.assertIn("同 ref 兄弟行", text)

    def test_show_missing_and_no_history(self):
        snap = snap_of([mkrow(1)])
        self.assertIsNone(teamquery.show_result(snap, 999, NOW))
        res = teamquery.show_result(snap, 1, NOW, versions=None)
        self.assertIsNone(res["history"])
        self.assertEqual(res["disclosures"]["history"], "unavailable")


class FindTest(unittest.TestCase):
    def setUp(self):
        self.rows = [mkrow(10, state="doing", ref="exp#16", kind="work"),
                     mkrow(11, state="ready", ref="exp#16", kind="review"),
                     mkrow(12, state="ready", ref="ops#116")]
        self.snap = snap_of(self.rows)

    def test_resolve_modes(self):
        p = teamquery.resolve_query(self.snap, "exp#16")
        self.assertEqual(p["mode"], "ref")
        self.assertEqual(sorted(p["row_ids"]), [10, 11])
        p = teamquery.resolve_query(
            self.snap, "https://github.com/by940528-sudo/muse-exp/pull/16")
        self.assertEqual(p["mode"], "url")
        self.assertEqual(p["refs"], ["exp#16"])
        p = teamquery.resolve_query(self.snap, "12")
        self.assertEqual(p["mode"], "row")
        p = teamquery.resolve_query(self.snap, "16")
        self.assertEqual(p["mode"], "number_refs")
        self.assertEqual(p["refs"], ["exp#16"])
        p = teamquery.resolve_query(self.snap, "行1")
        self.assertEqual(p["mode"], "keyword")
        self.assertTrue(p["row_ids"])

    def test_find_result_with_gh(self):
        gh = {"exp#16": {"status": {"state": "closed", "title": "考试层",
                                    "first_line": "", "head": "abc",
                                    "merged": True, "is_pr": True},
                         "verdicts": [{"action": "approve", "sha": "abc",
                                       "reason": "好"}]}}
        res = teamquery.find_result(self.snap, "exp#16", NOW, gh_by_ref=gh)
        e = res["entities"][0]
        self.assertTrue(e["has_verdict"])
        self.assertEqual(e["review_rows"], [11])
        text = "\n".join(teamquery.fmt_find(res))
        self.assertIn("审查结论（/verdict）：有", text)

    def test_find_gh_unknown_disclosed(self):
        res = teamquery.find_result(self.snap, "exp#16", NOW,
                                    gh_by_ref={"exp#16": {"status": None,
                                                          "verdicts": None}})
        self.assertEqual(res["disclosures"]["gh_unknown_refs"], 1)
        self.assertIn("gh unknown", "\n".join(teamquery.fmt_find(res)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
