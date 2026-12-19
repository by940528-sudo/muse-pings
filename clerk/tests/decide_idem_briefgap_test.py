#!/usr/bin/env python3
"""by940528-sudo/muse-ops#348 验收夹具：decide 双认领只一裁、当事人拒、
到期默认生效留痕、无默认不翻、C4 合并提示与批量销账、B6 差集不全与
读全清除、文员不误翻 decide 行。纯函数＋mock commit，不碰网络。"""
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
sys.path.insert(0, os.path.join(ROOT, "clerk"))
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod2", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod2", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

team.contract_decider_for_ref = lambda ref: ("", None)
T = 1796837700
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2026-12-16 20:06 JST"}


def mkrow(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#348", "title": "裁 X",
         "updated": T, "kind": "decide", "src": "bai1", "due": T + 3600,
         "holder": "", "meta": teamlib.fmt_meta(
             {"parties": "bai2,bai3", "default": "按方案甲"}),
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def run_cmd(fn, rows, *a, **kw):
    orig = (team.begin, team.transact_rows, team.print_task_brief)
    out = io.StringIO()

    def fake_begin(m, write_stamp=False):
        team.BEGIN_INFO["report"] = dict(UNDER)
        team.BEGIN_INFO["rows_at_begin"] = rows
        return T

    def fake_transact(f, message):
        result = f(rows, {}, {})
        return result[1], rows, {}

    team.begin, team.transact_rows = fake_begin, fake_transact
    team.print_task_brief = lambda *x, **k: None
    _orig_cdec = team.contract_decider_for_ref
    team.contract_decider_for_ref = lambda ref: ("", None)
    try:
        with contextlib.redirect_stdout(out):
            rc = fn(*a, **kw)
    finally:
        team.begin, team.transact_rows, team.print_task_brief = orig
        team.contract_decider_for_ref = _orig_cdec
    return rc, out.getvalue()


class DecideGateTest(unittest.TestCase):
    def test_party_claim_rejected_readable(self):
        row = mkrow()
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_claim, [row], "bai2", 1)
        self.assertIn("当事人回避", str(cm.exception))
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))

    def test_initiator_claim_rejected(self):
        with self.assertRaises(team.BusinessError):
            run_cmd(team.cmd_claim, [mkrow()], "bai1", 1)

    def test_double_claim_only_one_decider(self):
        row = mkrow()
        rc, _ = run_cmd(team.cmd_claim, [row], "bai4", 1)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai4", "doing", 2))
        with self.assertRaises(Exception):
            run_cmd(team.cmd_claim, [row], "bai5", 1)
        self.assertEqual(row["owner"], "bai4")

    def test_pool_split_party_cannot_take(self):
        ok, no = team.pool_split([mkrow()], "bai2", None, T)
        self.assertEqual(ok, [])
        self.assertIn("当事人回避", no[0][1])
        ok2, _ = team.pool_split([mkrow()], "bai4", None, T)
        self.assertEqual(len(ok2), 1)


class DecideExpiryTest(unittest.TestCase):
    def test_due_default_executes_with_trace(self):
        row = mkrow(due=T - 1)
        changes, changed = team.reap([row], {}, T)
        self.assertEqual(row["state"], "done")
        self.assertEqual(row["gen"], 2)
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["defaulted"], "1")
        self.assertEqual(meta["default_actor"], "tool")
        self.assertIn(1, changed)
        self.assertTrue(any("默认裁定机械生效" in c for c in changes))

    def test_no_default_never_flips(self):
        row = mkrow(due=T - 1, meta=teamlib.fmt_meta(
            {"parties": "bai2", "no_default": "1"}))
        changes, _ = team.reap([row], {}, T)
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))
        self.assertEqual(teamlib.parse_meta(row["meta"])["due_alerted"], "1")
        changes2, changed2 = team.reap([row], {}, T + 60)
        self.assertEqual(changed2, set())  # 只提示一次

    def test_claimed_decide_not_defaulted(self):
        row = mkrow(due=T - 1, owner="bai4", state="doing",
                    lease_until=T + 3600)
        team.reap([row], {"bai4": T}, T)
        self.assertEqual(row["state"], "doing")


class AddDecideIdemTest(unittest.TestCase):
    def test_add_decide_validation(self):
        with self.assertRaises(team.BusinessError):
            run_cmd(team.cmd_add, [], "bai1", "bai2", "裁 X", "ops#348",
                    [], kind="decide", parties=["bai2"])
        with self.assertRaises(team.BusinessError):
            run_cmd(team.cmd_add, [], "bai1", "pool", "裁 X", "ops#348",
                    [], kind="decide")
        with self.assertRaises(team.BusinessError):
            run_cmd(team.cmd_add, [], "bai1", "pool", "裁 X", "ops#348",
                    [], kind="decide", parties=["bai2"], default="甲")

    def test_add_decide_row_shape(self):
        rows = []
        rc, out = run_cmd(team.cmd_add, rows, "bai1", "pool", "裁 X",
                          "ops#348", [], kind="decide", parties=["bai2"],
                          due_text="+4h", default="按方案甲")
        self.assertEqual(rc, 0)
        r = rows[0]
        self.assertEqual((r["kind"], r["src"], r["due"]),
                         ("decide", "bai1", T + 4 * 3600))
        self.assertIn("decide:", out)

    def test_idem_merge_prompt_and_batch_close(self):
        rows = []
        run_cmd(team.cmd_add, rows, "bai1", "bai2", "催办事项", "ops#348", [])
        self.assertTrue(teamlib.row_idem(rows[0]))
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_add, rows, "bai3", "bai2", "催办事项",
                    "ops#348", [])
        self.assertIn("合并提示", str(cm.exception))
        self.assertEqual(len(rows), 1)
        # 同键第二行（存量重复行）办结时批量销账
        key = teamlib.row_idem(rows[0])
        rows.append(mkrow(id=99, owner="pool", kind="work", src="",
                          due=0, title="另一行",
                          meta=teamlib.fmt_meta({"idem": key})))
        rows[0]["state"] = "doing"
        rc, out = run_cmd(team.cmd_done, rows, "bai2", rows[0]["id"])
        self.assertEqual(rc, 0)
        self.assertEqual(rows[1]["state"], "done")
        self.assertEqual(teamlib.parse_meta(rows[1]["meta"])
                         ["idem_closed_by"], str(rows[0]["id"]))
        self.assertIn("批量销账", out)


class BriefGapTest(unittest.TestCase):
    def test_brief_gap_retired(self):
        # 学习差集打印/brief_gap 已退役（by940528-sudo/muse-ops#310
        # 板行 2705）：判据函数删除，旧戳字段仍可解析兼容。
        self.assertFalse(hasattr(teamlib, "brief_gap"))

    def test_stamp_parse_brief_gap_and_clear(self):
        st = teamlib.parse_stamp(
            f"{T}\nused_pct: 1\nbrief_ver: 40\nbrief_gap: partial\n")
        self.assertEqual(st["brief_gap"], "partial")
        st2 = teamlib.parse_stamp(f"{T}\nbrief_ver: 41\n")
        self.assertIsNone(st2["brief_gap"])  # 下轮不带即清除


class ClerkAskExclusionTest(unittest.TestCase):
    def test_clerk_does_not_flip_decide(self):
        _l = importlib.machinery.SourceFileLoader(
            "clerk_mod", os.path.join(ROOT, "clerk", "clerk.py"))
        _s = importlib.util.spec_from_loader("clerk_mod", _l)
        clerk_mod = importlib.util.module_from_spec(_s)
        _l.exec_module(clerk_mod)
        row = mkrow(due=T - 1)
        self.assertIsNone(clerk_mod.parse_ask_row(row))
        self.assertEqual(clerk_mod.plan_aging([row], T), [])
        ask = mkrow(kind="ask", due=T - 1)
        self.assertIsNotNone(clerk_mod.parse_ask_row(ask))


if __name__ == "__main__":
    unittest.main()
