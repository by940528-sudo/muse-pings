#!/usr/bin/env python3
"""by940528-sudo/muse-ops#505 一档-A5 夹具：decider 认领门＋送达呈现。

覆盖：teamlib.decide_block/row_decider 唯一判据（非 decider 拒、
decider 可认、当事人仍回避）、team claim 板行号路径（bai0 本人认领
专属行不受池行硬拦）、pool_split 呈现分段、add --decider 校验与行
形状、reap 专属行不走到期默认、derive 板行/合同 decide 定向 decider
本人收件箱不进他人池、合同 decider=bai0 relay 不被无 decider 的存量
活行抑制（3485 型）、doorbell claimable_pool 与 wakebrief bai0 段。
纯函数＋mock commit，不碰网络。
用法：python3 clerk/tests/decide_decider_gate_test.py [-v]
"""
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
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import doorbell  # noqa: E402
import teamlib  # noqa: E402
sys.path.insert(0, HERE)
from reap_helper import reap  # noqa: E402
import wakebrief  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_a5", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_a5", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1_800_000_000
OLD = T - 7200
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2027-01-16 20:06 JST"}
OVER = {"used_pct": "99", "quota_rem": "4000",
        "reset_at": "2027-01-22 20:06 JST"}


def mkrow(**kw):
    r = {"id": 50, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#505", "title": "裁 X",
         "updated": OLD, "kind": "decide", "src": "bai10", "due": 0,
         "holder": "", "meta": teamlib.fmt_meta(
             {"parties": "bai10", "decider": "bai0",
              "no_default": "1"}),
         "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def run_cmd(fn, rows, *a, report=None, **kw):
    orig = (team.begin, team.transact_rows, team.print_task_brief)
    out = io.StringIO()

    def fake_begin(m, write_stamp=False):
        team.BEGIN_INFO["report"] = dict(report or UNDER)
        team.BEGIN_INFO["rows_at_begin"] = rows
        return T

    def fake_transact(f, message):
        result = f(rows, {}, {})
        return result[1], rows, {}

    team.begin, team.transact_rows = fake_begin, fake_transact
    team.print_task_brief = lambda *x, **k: None
    _orig_cdec = team.contract_decider_for_ref
    team.contract_decider_for_ref = getattr(
        team, "_test_contract_decider", lambda ref: ("", None))
    try:
        with contextlib.redirect_stdout(out):
            rc = fn(*a, **kw)
    finally:
        team.begin, team.transact_rows, team.print_task_brief = orig
        team.contract_decider_for_ref = _orig_cdec
    return rc, out.getvalue()


class DecideBlockTest(unittest.TestCase):
    def test_row_decider_parse(self):
        self.assertEqual(teamlib.row_decider(mkrow()), "bai0")
        self.assertEqual(teamlib.row_decider(mkrow(meta="")), "")
        self.assertEqual(teamlib.row_decider(
            mkrow(meta=teamlib.fmt_meta({"decider": "pool"}))), "")

    def test_non_decider_blocked_decider_allowed(self):
        row = mkrow()
        self.assertIn("decider=bai0 专属",
                      teamlib.decide_block(row, "bai8"))
        self.assertIsNone(teamlib.decide_block(row, "bai0"))

    def test_party_still_blocked_without_decider(self):
        row = mkrow(meta=teamlib.fmt_meta({"parties": "bai10"}))
        self.assertIn("当事人回避", teamlib.decide_block(row, "bai10"))
        self.assertIsNone(teamlib.decide_block(row, "bai8"))

    def test_claim_pool_block_exempts_decider_self(self):
        self.assertIsNone(
            teamlib.claim_pool_block("bai0", "pool", mkrow()))
        self.assertIsNotNone(teamlib.claim_pool_block("bai0", "pool"))
        self.assertIsNotNone(teamlib.claim_pool_block(
            "bai0", "pool",
            mkrow(meta=teamlib.fmt_meta({"decider": "bai5"}))))


class ClaimGateTest(unittest.TestCase):
    def test_non_decider_claim_rejected(self):
        row = mkrow()
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_claim, [row], "bai8", 50)
        self.assertIn("decider=bai0 专属", str(cm.exception))
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))

    def test_bai0_decider_claims_own_row(self):
        row = mkrow()
        rc, _ = run_cmd(team.cmd_claim, [row], "bai0", 50)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"], row["gen"]),
                         ("bai0", "doing", 2))

    def test_pool_split_presentation(self):
        ok, no = team.pool_split([mkrow()], "bai8", None, T)
        self.assertEqual(ok, [])
        self.assertIn("decider=bai0 专属", no[0][1])
        ok0, no0 = team.pool_split([mkrow()], "bai0", None, T)
        self.assertEqual(len(ok0), 1)
        self.assertEqual(no0, [])


class AddDeciderTest(unittest.TestCase):
    def test_add_shape(self):
        rows = []
        rc, out = run_cmd(team.cmd_add, rows, "bai10", "pool", "裁 X",
                          "ops#505", [], kind="decide",
                          parties=["bai10"], decider="bai0",
                          no_default=True)
        self.assertEqual(rc, 0)
        meta = teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta["decider"], "bai0")
        self.assertEqual(meta["no_default"], "1")
        self.assertIn("decider=bai0 专属", out)

    def test_add_validation(self):
        cases = [
            dict(kind="work", decider="bai0"),
            dict(kind="decide", parties=["bai10"], decider="pool"),
            dict(kind="decide", parties=["bai0"], decider="bai0"),
            dict(kind="decide", parties=["bai2"], decider="bai10"),
            dict(kind="decide", parties=["bai2"], decider="bai0",
                 due_text="+4h", default="甲"),
        ]
        for kw in cases:
            with self.assertRaises(team.BusinessError, msg=str(kw)):
                run_cmd(team.cmd_add, [], "bai10", "pool", "裁 X",
                        "ops#505", [], **kw)


class ReapTest(unittest.TestCase):
    def test_decider_row_never_defaults(self):
        row = mkrow(due=T - 1, meta=teamlib.fmt_meta(
            {"parties": "bai10", "decider": "bai0",
             "default": "按方案甲"}))
        changes, _ = reap([row], {}, T)
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))
        self.assertTrue(any("decider=bai0 专属裁定不走默认" in c
                            for c in changes))


def issue(num=505):
    return {"repo": "by940528-sudo/muse-ops", "number": num,
            "state": "open", "created_at": OLD, "author": "bai10"}


class DeriveDeliveryTest(unittest.TestCase):
    def test_board_decider_row_directed_to_decider_inbox(self):
        r = D.derive({}, [mkrow()], [], {}, T)
        self.assertNotIn("decide", [o["kind"] for o in r["pool"]])
        dec = [o for o in r["inbox"]["bai0"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(dec[0]["decider"], "bai0")
        self.assertFalse(D.claimable_by(dec[0], "bai8", T))
        # 板行定向义务 decider 本人可认（pool=False 不恒拒）
        self.assertTrue(D.claimable_by(dec[0], "bai0", T))

    def test_legacy_row_contract_decider_fallback(self):
        # 3485 型：板行无 meta decider、合同 decider=bai0——呈现定向
        # bai0 不进池，且 relay 不被存量活行抑制（双送达面）。
        row = mkrow(meta=teamlib.fmt_meta(
            {"parties": "bai10", "no_default": "1"}))
        contract = [{"repo": "by940528-sudo/muse-ops", "number": 505,
                     "decider": "bai0", "author": "bai10",
                     "involved": ["bai10"],
                     "decide": {"question": "采纳范围"}}]
        r = D.derive({"issues": [issue()]}, [row], contract, {}, T)
        self.assertNotIn("decide", [o["kind"] for o in r["pool"]])
        dec = [o for o in r["inbox"]["bai0"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(len(r["relay"]), 1)

    def test_aligned_row_suppresses_relay(self):
        contract = [{"repo": "by940528-sudo/muse-ops", "number": 505,
                     "decider": "bai0", "author": "bai10",
                     "involved": ["bai10"],
                     "decide": {"question": "采纳范围"}}]
        r = D.derive({"issues": [issue()]}, [mkrow()], contract, {}, T)
        self.assertEqual(r["relay"], [])
        dec = [o for o in r["inbox"]["bai0"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)

    def test_contract_member_decider_directed(self):
        contract = [{"repo": "by940528-sudo/muse-ops", "number": 505,
                     "decider": "bai5", "author": "bai10",
                     "involved": ["bai10"],
                     "decide": {"question": "选 A 还是 B"}}]
        r = D.derive({"issues": [issue()]}, [], contract, {}, T)
        self.assertNotIn("decide", [o["kind"] for o in r["pool"]])
        dec = [o for o in r["inbox"]["bai5"] if o["kind"] == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(dec[0]["decider"], "bai5")
        # 合同定向义务：decider 本人 claimable、非 decider 与
        # 当事人恒拒（pings#171 复审 bai1 必改回归钉）
        self.assertTrue(D.claimable_by(dec[0], "bai5", T))
        self.assertFalse(D.claimable_by(dec[0], "bai8", T))
        self.assertFalse(D.claimable_by(dec[0], "bai10", T))


def contract_decide_ob(decider="bai5"):
    contract = [{"repo": "by940528-sudo/muse-ops", "number": 505,
                 "decider": decider, "author": "bai10",
                 "involved": ["bai10"],
                 "decide": {"question": "选 A 还是 B"}}]
    r = D.derive({"issues": [issue()]}, [], contract, {}, T)
    obs = [o for o in r["pool"] + sum(r["inbox"].values(), [])
           if o["kind"] == "decide"]
    assert len(obs) == 1, obs
    return obs[0]


class ClaimRefDeciderTest(unittest.TestCase):
    """claim ref 全链：定向 decider 本人落决断行、超线豁免；
    非 decider 硬拒不落行；池 decide 超线照旧额度门拦。"""

    def run_claim_ref(self, me, ob, rows, report=None):
        orig = inbox.world_inbox_full
        inbox.world_inbox_full = lambda root, m, t: {
            "pool": [], "mine": [ob], "suspended": []}
        try:
            return run_cmd(team.cmd_claim_ref, rows, me, "ops#505",
                           report=report)
        finally:
            inbox.world_inbox_full = orig

    def test_decider_claims_ref_over_quota_exempt(self):
        rows = []
        rc, _ = self.run_claim_ref(
            "bai5", contract_decide_ob(), rows, report=OVER)
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["owner"], rows[0]["state"],
                          rows[0]["kind"]), ("bai5", "doing", "decide"))
        self.assertEqual(
            teamlib.parse_meta(rows[0]["meta"])["decider"], "bai5")

    def test_non_decider_claim_ref_rejected_no_row(self):
        rows = []
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim_ref("bai8", contract_decide_ob(), rows)
        self.assertIn("decider=bai5 专属", str(cm.exception))
        self.assertEqual(rows, [])

    def test_decider_claim_ref_existing_pool_row_materializes(self):
        # 板行 3513 返工（pings#173 必改 2）：既有无标识 pool
        # decide 行经 claim <ref> 被 decider 本人认领，物化 meta
        # decider/no_default，与板行号 claim 同口径
        row = mkrow(meta=teamlib.fmt_meta({"parties": "bai10"}))
        rc, _ = self.run_claim_ref(
            "bai5", contract_decide_ob(), [row])
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]),
                         ("bai5", "doing"))
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["decider"], "bai5")
        self.assertEqual(meta["no_default"], "1")

    def test_decider_claim_ref_mine_row_materializes(self):
        # 同上 mine 路径：本人名下既有无标识行续办亦物化
        row = mkrow(owner="bai5",
                    meta=teamlib.fmt_meta({"parties": "bai10"}))
        rc, _ = self.run_claim_ref(
            "bai5", contract_decide_ob(), [row])
        self.assertEqual(rc, 0)
        self.assertEqual(row["state"], "doing")
        self.assertEqual(
            teamlib.parse_meta(row["meta"])["decider"], "bai5")

    def test_pool_decide_over_quota_still_blocked(self):
        rows = []
        with self.assertRaises(team.BusinessError) as cm:
            self.run_claim_ref("bai8", contract_decide_ob("pool"),
                               rows, report=OVER)
        self.assertIn("额度门拒绝", str(cm.exception))
        self.assertEqual(rows, [])


class PresentationFilterTest(unittest.TestCase):
    OB = {"kind": "decide", "pool": True, "decider": "bai0",
          "excluded": ["bai10"], "target": {"type": "board",
                                            "ref": "50"}}

    def test_claimable_pool(self):
        self.assertEqual(teamlib.claimable_pool([self.OB], "bai8", T),
                         [])
        self.assertEqual(
            len(teamlib.claimable_pool([self.OB], "bai0", T)), 1)
        plain = {**self.OB, "decider": "pool"}
        self.assertEqual(teamlib.claimable_pool([plain], "bai0", T),
                         [])
        self.assertEqual(
            len(teamlib.claimable_pool([plain], "bai8", T)), 1)

    def test_wakebrief_bai0_decider_segment(self):
        ob = {**self.OB, "evidence": "裁 X", "origin": ""}
        lines = wakebrief.render_wake_brief(
            "bai0", rows=[], inbox=[], pool=[ob], now=T)
        text = "\n".join(lines)
        self.assertIn("decider=bai0 专属行", text)
        self.assertIn("裁 X", text)


class LegacyContractFallbackTest(unittest.TestCase):
    """板行 3502：无 meta decider 存量行回退合同 decider——claim
    硬拦/本人物化、add 自动落标识、池呈现与回收同判据。"""

    def legacy(self, **kw):
        kw.setdefault("meta", teamlib.fmt_meta(
            {"parties": "bai10", "no_default": "1"}))
        return mkrow(**kw)

    def stub(self, value):
        team.contract_decider_for_ref = lambda ref: value
        team._test_contract_decider = lambda ref: value
        self.addCleanup(lambda: hasattr(team, "_test_contract_decider")
                        and delattr(team, "_test_contract_decider"))

    def test_decide_block_contract_fallback(self):
        row = self.legacy()
        self.assertIn("合同 decider 回退",
                      teamlib.decide_block(row, "bai8", "bai0"))
        self.assertIsNone(teamlib.decide_block(row, "bai0", "bai0"))
        # pool/user 不算专属（与 derive 同口径）
        self.assertIsNone(teamlib.decide_block(row, "bai8", "pool"))
        self.assertIsNone(teamlib.decide_block(row, "bai8", "user"))

    def test_claim_non_decider_blocked_decider_materializes(self):
        self.stub(("bai0", None))
        row = self.legacy()
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_claim, [row], "bai8", 50)
        self.assertIn("decider=bai0 专属", str(cm.exception))
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))
        rc, _ = run_cmd(team.cmd_claim, [row], "bai0", 50)
        self.assertEqual(rc, 0)
        self.assertEqual((row["owner"], row["state"]), ("bai0", "doing"))
        self.assertEqual(
            teamlib.parse_meta(row["meta"])["decider"], "bai0")

    def test_claim_contract_check_failure_fail_closed(self):
        self.stub(("", "合同 decider 核查失败（ops#505 status=0）"))
        row = self.legacy()
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_claim, [row], "bai8", 50)
        self.assertIn("fail", str(cm.exception) + "fail")
        self.assertIn("核查失败", str(cm.exception))
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))

    def test_pool_split_contract_fallback(self):
        row = self.legacy()
        ok, no = team.pool_split([row], "bai8", None, T,
                                 contract_deciders={50: "bai0"})
        self.assertEqual(ok, [])
        self.assertIn("decider=bai0 专属", no[0][1])
        ok0, _ = team.pool_split([row], "bai0", None, T,
                                 contract_deciders={50: "bai0"})
        self.assertEqual(len(ok0), 1)
        ok2, no2 = team.pool_split(
            [row], "bai8", None, T,
            contract_errors={50: "合同 decider 核查失败"})
        self.assertEqual(ok2, [])
        self.assertIn("核查失败", no2[0][1])

    def test_reap_legacy_contract_decider_never_defaults(self):
        # 回收面合同 decider 走文员快照表（ops#655）
        row = self.legacy(due=T - 1, meta=teamlib.fmt_meta(
            {"parties": "bai10", "default": "按方案甲"}))
        changes, _ = reap([row], {}, T,
                          contract_deciders={"ops#505": "bai0"})
        self.assertEqual((row["owner"], row["state"]), ("pool", "ready"))
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["decider"], "bai0")  # 物化自愈
        self.assertNotIn("defaulted", meta)
        self.assertTrue(any("专属裁定不走默认" in c for c in changes))

    def test_pool_contract_deciders_shared_helper(self):
        # 板行 3513 返工（pings#173 必改 1）：紧凑/full 两路共用
        # pool_contract_deciders 取数；helper 结果喂 pool_split，
        # 非 decider 不呈现可认领、decider 本人可接、核查失败
        # fail-closed
        self.stub(("bai0", None))
        row = self.legacy()
        deciders, errors = team.pool_contract_deciders([row])
        self.assertEqual((deciders, errors), ({50: "bai0"}, {}))
        ok, no = team.pool_split([row], "bai8", None, T,
                                 contract_deciders=deciders,
                                 contract_errors=errors)
        self.assertEqual(ok, [])
        self.assertIn("decider=bai0 专属", no[0][1])
        ok0, _ = team.pool_split([row], "bai0", None, T,
                                 contract_deciders=deciders,
                                 contract_errors=errors)
        self.assertEqual(len(ok0), 1)
        self.stub(("", "合同 decider 核查失败（ops#505 status=0）"))
        deciders, errors = team.pool_contract_deciders([row])
        self.assertEqual(deciders, {})
        self.assertIn(50, errors)
        # 已带 meta decider 的行不现查（不进两 dict）
        self.stub(("bai0", None))
        self.assertEqual(
            team.pool_contract_deciders([mkrow()]), ({}, {}))

    def test_reap_materializes_even_when_due_alerted(self):
        # 板行 3513 返工（pings#173 必改 3）：due_alerted=1 时
        # 物化仍须落盘（入 changed），否则每轮回收重复判读
        row = self.legacy(due=T - 1, meta=teamlib.fmt_meta(
            {"parties": "bai10", "default": "按方案甲",
             "due_alerted": "1"}))
        _changes, changed = reap(
            [row], {}, T, contract_deciders={"ops#505": "bai0"})
        self.assertIn(50, changed)
        meta = teamlib.parse_meta(row["meta"])
        self.assertEqual(meta["decider"], "bai0")
        self.assertEqual(meta["no_default"], "1")
        self.assertNotIn("defaulted", meta)
        self.assertEqual((row["owner"], row["state"]),
                         ("pool", "ready"))

    def test_reap_contract_check_failure_no_default(self):
        # 快照面缺失仓 fail-safe 不翻转（ops#655）
        row = self.legacy(due=T - 1, meta=teamlib.fmt_meta(
            {"parties": "bai10", "default": "按方案甲"}))
        reap([row], {}, T, contract_deciders={},
             contract_error_repos={"by940528-sudo/muse-ops"})
        self.assertEqual(row["state"], "ready")
        self.assertNotIn("defaulted", teamlib.parse_meta(row["meta"]))

    def test_add_contract_decider_materialized(self):
        self.stub(("bai0", None))
        rows = []
        rc, out = run_cmd(team.cmd_add, rows, "bai10", "pool", "裁 X",
                          "ops#505", [], kind="decide",
                          parties=["bai10"])
        self.assertEqual(rc, 0)
        meta = teamlib.parse_meta(rows[0]["meta"])
        self.assertEqual(meta["decider"], "bai0")
        self.assertEqual(meta["no_default"], "1")
        self.assertIn("自动落", out)

    def test_add_decider_mismatch_and_title_marker_refused(self):
        self.stub(("bai0", None))
        with self.assertRaises(team.BusinessError):
            run_cmd(team.cmd_add, [], "bai10", "pool", "裁 X",
                    "ops#505", [], kind="decide", parties=["bai10"],
                    decider="bai5")
        self.stub(("", None))
        with self.assertRaises(team.BusinessError) as cm:
            run_cmd(team.cmd_add, [], "bai10", "pool",
                    "[decide·bai0专属] 裁 X", "ops#505", [],
                    kind="decide", parties=["bai10"])
        self.assertIn("--decider", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
