#!/usr/bin/env python3
"""stuckloop 单测（ops#692）：卡死循环判定、add 卡点去重门、
广播份额超时豁免门、team escape 双人确认三模式，及以
ops#674 为回归用例的验收演练（份额长期未登记，检查轮次
有限轮内自行脱离且不产生重复行）。"""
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
import stuckloop  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_sl", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod_sl", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

T = 1797700000
H = 3600


def mkrow(**kw):
    r = {"id": 1, "owner": "bai11", "state": "ready",
         "blocked_by": [], "lease_until": 0, "gen": 1,
         "ref": "ops#674", "title": "x", "updated": T,
         "kind": "", "src": "", "due": 0, "holder": "",
         "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


def broadcast_row(created=T - 9 * H, done=15, roster_n=16):
    roster = [f"bai{i}" for i in range(roster_n)]
    return mkrow(
        id=4808, owner="pool", title="[全队] 模板更新",
        meta=teamlib.fmt_meta({
            "broadcast": "1", "roster": ",".join(roster),
            "shares_done": ",".join(roster[:done]),
            "created_at": str(created)}))


class EscapeHarness:
    def __init__(self, rows, now=T):
        self.rows, self.now = rows, now

    def escape(self, me, tid, **kw):
        orig = (team.begin, team.transact_rows)
        team.begin = lambda m, write_stamp=False: self.now
        team.transact_rows = lambda fn, msg: (
            fn(self.rows, {}, {})[1], self.rows, {})
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = team.cmd_escape(me, tid, **kw)
            return rc, out.getvalue()
        finally:
            team.begin, team.transact_rows = orig


class DetectLoopTest(unittest.TestCase):
    def test_loop_detected_and_progress_breaks_it(self):
        rows = [mkrow(id=i, kind="check",
                      meta=teamlib.fmt_meta(
                          {"created_at": str(T - 5 * H)}))
                for i in (4902, 4999, 5072)]
        hit = stuckloop.detect_loop(rows, "ops#674", "bai11", T)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["rounds"], 3)
        # 最近有实质行 done = 状态在变，不算卡死
        rows.append(mkrow(id=6000, state="done", kind="work",
                          updated=T - 60))
        self.assertIsNone(
            stuckloop.detect_loop(rows, "ops#674", "bai11", T))

    def test_add_guard_blocks_stacking(self):
        rows = [mkrow(id=i, owner="pool", kind="check")
                for i in (1, 2)]
        self.assertIn("卡点去重", stuckloop.add_loop_guard(
            rows, "pool", "ops#674", "check"))
        # 显式 idem 明示不同卡点放行
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "pool", "ops#674", "check", idem_explicit=True))
        rows = [mkrow(id=i) for i in (1, 2, 3)]
        self.assertIn("不再堆指名行", stuckloop.add_loop_guard(
            rows, "bai11", "ops#674", "work"))

    def test_closure_row_must_supersede_open_same_ref_owner(self):
        # 板行 7896 实证回放：7775（bai0，ready）未结时落
        # 7799 型 [收口] 行（同 ref+owner）须硬拒并指路
        # --supersedes；带 supersedes/idem、普通行、旧行
        # 已 done 时放行。
        rows = [mkrow(id=7775, owner="bai0", ref="ops#873",
                      kind="work", title="[转交] 池行办结后核收")]
        msg = stuckloop.add_loop_guard(
            rows, "bai0", "ops#873", "work",
            title="[收口] 请开单人核对收口")
        self.assertIn("收口取代门", msg)
        self.assertIn("--supersedes 7775", msg)
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai0", "ops#873", "work", supersedes=(7775,),
            title="[收口] 请开单人核对收口"))
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai0", "ops#873", "work", idem_explicit=True,
            title="[收口] 另一子项收口"))
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai0", "ops#873", "work",
            title="[处置] 普通指名行"))
        rows[0]["state"] = "done"
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai0", "ops#873", "work",
            title="[收口] 请开单人核对收口"))

    def test_writeoff_row_for_settled_target_refused(self):
        # 销账对象已终结实证回放：对象行已 done 时落
        # 「板行 N 销账事项」型行须硬拒（出生即满足）；
        # 对象未结、显式 idem、检查行放行；对象已归档
        # （不在板面 rows 内）同样硬拒。
        rows = [mkrow(id=7969, owner="bai5", ref="ops#879",
                      kind="work", state="done",
                      title="扩围实测交件")]
        title = "板行7969销账事项：证据已回，7969 done销账"
        msg = stuckloop.add_loop_guard(
            rows, "bai5", "ops#879", "work", title=title)
        self.assertIn("销账对象已终结门", msg)
        self.assertIn("#7969", msg)
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai5", "ops#879", "work", title=title,
            idem_explicit=True))
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "pool", "ops#879", "check", title=title))
        rows[0]["state"] = "ready"
        self.assertIsNone(stuckloop.add_loop_guard(
            rows, "bai5", "ops#879", "work", title=title))
        msg = stuckloop.add_loop_guard(
            [], "bai5", "ops#879", "work", title=title,
            archived_ids={7969})
        self.assertIn("销账对象已终结门", msg)


class WaiveGateTest(unittest.TestCase):
    def test_gate_conditions(self):
        b = broadcast_row()
        rows = [b, mkrow(id=4902, owner="bai15"), mkrow(id=4999, owner="bai15")]
        ok, fails = stuckloop.waive_eligibility(
            rows, b, "bai15", T)
        self.assertTrue(ok, fails)
        # 行龄未满 3h
        young = broadcast_row(created=T - H)
        ok, fails = stuckloop.waive_eligibility(
            [young] + rows[1:], young, "bai15", T)
        self.assertFalse(ok)
        self.assertTrue(any("未满超时豁免门" in f for f in fails))
        # 提醒未满 2 次
        ok, fails = stuckloop.waive_eligibility(
            [b, mkrow(id=4902, owner="bai15")], b, "bai15", T)
        self.assertFalse(ok)
        self.assertTrue(any("提醒" in f for f in fails))
        # 前置未解锁
        b2 = broadcast_row()
        b2["blocked_by"] = [123]
        ok, fails = stuckloop.waive_eligibility(
            [b2] + rows[1:], b2, "bai15", T)
        self.assertFalse(ok)


class EscapeTest(unittest.TestCase):
    def test_waive_double_confirm_closes_and_followup(self):
        b = broadcast_row()
        rows = [b, mkrow(id=4902, owner="bai15"), mkrow(id=4999, owner="bai15"),
                mkrow(id=5072, owner="bai15", state="doing")]
        h = EscapeHarness(rows)
        # 自豁免提议拒
        with self.assertRaises(team.BusinessError):
            h.escape("bai15", 4808, mode="waive", member="bai15",
                     reason="https://example.com/e")
        h.escape("bai9", 4808, mode="waive", member="bai15",
                 reason="https://example.com/e")
        # 发起人自确认拒、被豁免者自确认拒
        with self.assertRaises(team.BusinessError):
            h.escape("bai9", 4808, confirm=True)
        with self.assertRaises(team.BusinessError):
            h.escape("bai15", 4808, confirm=True)
        rc, out = h.escape("bai4", 4808, confirm=True)
        self.assertEqual(rc, 0)
        self.assertEqual(b["state"], "done")  # 名册齐关行
        follow = [r for r in rows
                  if "escape_followup_from" in (r["meta"] or "")]
        self.assertEqual(len(follow), 1)
        self.assertEqual(follow[0]["owner"], "bai15")
        # 堆积指名行销账指向补办行
        for rid in (4902, 4999, 5072):
            r = next(x for x in rows if x["id"] == rid)
            self.assertEqual(r["state"], "done")

    def test_decide_and_close_modes(self):
        rows = [mkrow(id=100, owner="bai3")]
        h = EscapeHarness(rows)
        h.escape("bai9", 100, mode="decide",
                 reason="https://example.com/e")
        h.escape("bai4", 100, confirm=True)
        dec = [r for r in rows if r.get("kind") == "decide"]
        self.assertEqual(len(dec), 1)
        self.assertEqual(rows[0]["state"], "ready")
        # 非广播行不回归：parties 只含行 owner＋提议人，
        # 非当事人可认领（确认人 bai4 为 src，同属当事人面）
        parties = teamlib.parse_meta(
            dec[0]["meta"])["parties"].split(",")
        self.assertEqual(parties, ["bai3", "bai9"])
        self.assertIsNotNone(teamlib.decide_block(dec[0], "bai3"))
        self.assertIsNone(teamlib.decide_block(dec[0], "bai5"))
        rows2 = [mkrow(id=101, owner="bai3")]
        h2 = EscapeHarness(rows2)
        h2.escape("bai9", 101, mode="close",
                  reason="https://example.com/e")
        h2.escape("bai4", 101, confirm=True)
        self.assertEqual(rows2[0]["state"], "done")
        self.assertIn("escape_closed", rows2[0]["meta"])


    def test_decide_parties_include_broadcast_missing(self):
        # 板行 5384：广播行 owner=pool，escape decide 裁定整行
        # 去留直接改变缺席成员份额状态，缺席名册须并入
        # parties，claim 门（decide_block 读同一名单）机械拦截
        # 缺席成员认领；已登记份额者与名册外非当事人可认领。
        b = broadcast_row(done=2, roster_n=6)
        rows = [b]
        h = EscapeHarness(rows)
        h.escape("bai9", 4808, mode="decide",
                 reason="https://example.com/e")
        h.escape("bai7", 4808, confirm=True)
        dec = [r for r in rows if r.get("kind") == "decide"]
        self.assertEqual(len(dec), 1)
        parties = teamlib.parse_meta(
            dec[0]["meta"])["parties"].split(",")
        # 提议人 bai9＋缺席 bai2..bai5；owner=pool 不入名单，
        # 已登记 bai0/bai1 不入名单
        self.assertEqual(parties,
                         ["bai9", "bai2", "bai3", "bai4", "bai5"])
        for missing in ("bai2", "bai3", "bai4", "bai5"):
            self.assertIsNotNone(
                teamlib.decide_block(dec[0], missing), missing)
        self.assertIsNotNone(teamlib.decide_block(dec[0], "bai9"))
        # 已登记份额成员与名册外非当事人可认领
        self.assertIsNone(teamlib.decide_block(dec[0], "bai0"))
        self.assertIsNone(teamlib.decide_block(dec[0], "bai8"))


class Drill674Test(unittest.TestCase):
    """验收演练（ops#692 第 5 项）：构造「一份份额长期未
    登记」（16 人名册 15 齐、bai15 缺席、前置已解锁），逐轮
    模拟检查者处置——先落指名行提醒（2 次），再试图落检查行
    与同义指名行（被卡点去重门拒、不产生重复行），最终走
    脱离动作豁免：有限轮内广播行关行、补办行承接、堆积行
    销账。"""

    def test_drill_escapes_in_finite_rounds_no_dup_rows(self):
        b = broadcast_row(created=T - 9 * H)
        rows = [b]
        rounds = 0
        # 第 1-2 轮：提醒指名行（合法处置）
        for rid in (4902, 4999):
            rounds += 1
            self.assertIsNone(stuckloop.add_loop_guard(
                rows, "bai15", "ops#674", "work"))
            rows.append(mkrow(id=rid, owner="bai15"))
        # 第 3 轮起：同义指名行被拒（堆积门），检查行落 2 张后被拒
        rounds += 1
        rows.append(mkrow(id=5072, owner="bai15"))
        self.assertIsNotNone(stuckloop.add_loop_guard(
            rows, "bai15", "ops#674", "work"))
        for rid in (5100, 5101):
            self.assertIsNone(stuckloop.add_loop_guard(
                rows, "pool", "ops#674", "check"))
            rows.append(mkrow(id=rid, owner="pool", kind="check"))
        self.assertIsNotNone(stuckloop.add_loop_guard(
            rows, "pool", "ops#674", "check"))
        n_before = len(rows)
        # 脱离：任一成员提议豁免、另一成员确认
        rounds += 1
        h = EscapeHarness(rows)
        h.escape("bai9", 4808, mode="waive", member="bai15",
                 reason="https://example.com/drill")
        h.escape("bai4", 4808, confirm=True)
        self.assertLessEqual(rounds, 4)  # 有限轮脱离
        self.assertEqual(b["state"], "done")
        # 只新增补办行一张，无重复检查/指名行
        self.assertEqual(len(rows), n_before + 1)
        open_rows = [r for r in rows if r["state"] != "done"]
        self.assertEqual(len(open_rows), 1)
        self.assertEqual(open_rows[0]["owner"], "bai15")
        print(f"演练：{rounds} 轮内脱离，广播行关行，"
              f"仅新增补办行 #{open_rows[0]['id']}，"
              "堆积行全销账，无重复行")


class EscapeDecideDedupeTest(unittest.TestCase):
    # 5357 裁定 ops#692 板行 5362：同 ref 同 parties 已有
    # 未结 decide 行时 confirm 不新建并行双裁行
    def test_confirm_points_at_existing_decide(self):
        target = mkrow(id=5341, owner="bai2", state="doing",
                       ref="ops#692", meta=teamlib.fmt_meta({
                           "escape_proposal_mode": "decide",
                           "escape_proposal_by": "bai11",
                           "escape_proposal_at": str(T),
                           "escape_proposal_reason":
                               "https://example.com/x"}))
        existing = mkrow(id=5357, owner="pool", kind="decide",
                         ref="ops#692", meta=teamlib.fmt_meta({
                             "parties": "bai2,bai11"}))
        rows = [target, existing]
        h = EscapeHarness(rows)
        rc, _ = h.escape("bai14", 5341, confirm=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 2)
        meta = teamlib.parse_meta(target["meta"])
        self.assertEqual(meta["escape_decide_row"], "5357")
        self.assertNotIn("escape_proposal_mode", meta)

    def test_confirm_new_decide_when_parties_differ(self):
        target = mkrow(id=5341, owner="bai2", state="doing",
                       ref="ops#692", meta=teamlib.fmt_meta({
                           "escape_proposal_mode": "decide",
                           "escape_proposal_by": "bai11",
                           "escape_proposal_at": str(T),
                           "escape_proposal_reason":
                               "https://example.com/x"}))
        other = mkrow(id=5357, owner="pool", kind="decide",
                      ref="ops#692", meta=teamlib.fmt_meta({
                          "parties": "bai2,bai3"}))
        rows = [target, other]
        h = EscapeHarness(rows)
        rc, _ = h.escape("bai14", 5341, confirm=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1]["kind"], "decide")


class AttributionLoopTest(unittest.TestCase):
    """久未更新归因回路判据单点（ops#803）。"""

    def test_signature_shapes(self):
        sig = stuckloop.stale_signature
        self.assertEqual(sig({"category": "stale_entity",
                              "entity_kind": "issue",
                              "stale_row_ids": []}),
                         "stale_entity:issue:no-actionable-row")
        self.assertEqual(sig({"category": "stale_entity",
                              "entity_kind": "pr",
                              "stale_row_ids": [7]}),
                         "stale_entity:pr:actionable-silent")
        self.assertEqual(sig({"category": "stale_unblocked",
                              "owner": "pool"}),
                         "stale_unblocked:pool-unclaimed")
        self.assertEqual(sig({"category": "stale_unblocked",
                              "owner": "bai3"}),
                         "stale_unblocked:named-owner-silent")
        # 板行 8277：bai0 队列静默单列签名，不与普通指名混签
        self.assertEqual(sig({"category": "stale_unblocked",
                              "owner": "bai0"}),
                         "stale_unblocked:bai0-queue-silent")
        self.assertEqual(sig({"category": "stale_unblocked",
                              "owner": "pool",
                              "attribution_row": 1}),
                         "stale_unblocked:attribution-row")
        self.assertEqual(sig({"category": "blocker_idle"}), "")

    def test_bai0_queue_same_round_cross_ref_merges(self):
        # 板行 8277 回放：同轮 bai0 两行跨 ref 静默（8083/
        # ops#885 与 8095/ops#882）只落一宿主、第二条并入；
        # 普通指名 owner 跨 ref 同轮仍不并入。
        import tempfile
        host = mkrow(
            id=8276, owner="pool", kind="check", ref="ops#885",
            src="patrol-stale-row:8083",
            meta=teamlib.fmt_meta({
                "stale_signature":
                    "stale_unblocked:bai0-queue-silent",
                "detected_at": str(T), "hit_count": "1",
                "since": str(T - 6000)}))
        finding = {"category": "stale_unblocked", "row_id": 8095,
                   "owner": "bai0", "ref": "ops#882",
                   "since": T - 6000}
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [host], {}, "8095", finding, T, set())
        self.assertEqual(act, {"action": "merged", "ref": "8095",
                               "row_id": 8276})
        meta = teamlib.parse_meta(host["meta"])
        self.assertEqual(meta["merged_keys"], "8095")
        self.assertEqual(meta["hit_count"], "2")
        host2 = mkrow(
            id=9001, owner="pool", kind="check", ref="ops#885",
            src="patrol-stale-row:8001",
            meta=teamlib.fmt_meta({
                "stale_signature":
                    "stale_unblocked:named-owner-silent",
                "detected_at": str(T), "hit_count": "1"}))
        finding2 = {"category": "stale_unblocked", "row_id": 8002,
                    "owner": "bai3", "ref": "ops#882",
                    "since": T - 6000}
        with tempfile.TemporaryDirectory() as board:
            act2 = stuckloop.attribution_handle(
                board, [host2], {}, "8002", finding2, T, set())
        self.assertIsNone(act2)

    def test_fix_inflight_suppression(self):
        # 人工归因行 done 且修复在办窗内：同对象同段再命中
        # 不重复派生；窗外照常落行（复发）；异段不抑制。
        import tempfile
        prev = mkrow(id=8700, owner="bai11", state="done",
                     ref="ops#914", updated=T - 1800,
                     title="[行级久未动归因] 板行8681（owner bai0）")
        finding = {"category": "stale_unblocked", "row_id": 8681,
                   "owner": "bai0", "ref": "ops#914",
                   "since": T - 9000}
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "8681", finding, T, set(), [prev])
        self.assertEqual(act, {"action": "suppressed_fix_inflight",
                               "ref": "8681", "row_id": 8700})
        old = dict(prev, updated=T - 5 * H)
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "8681", finding, T, set(), [old])
        self.assertIsNone(act)
        patrol_prev = mkrow(
            id=8600, owner="bai3", state="done", ref="ops#900",
            src="patrol-stale-row:8500", updated=T - 600,
            meta=teamlib.fmt_meta({"stale_row_id": "8500",
                                   "since": str(T - 9000)}))
        finding2 = dict(finding, row_id=8500, ref="ops#900",
                        since=T - 3000)
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "8500", finding2, T, set(),
                [patrol_prev])
        self.assertIsNone(act)
        # 超串标题不抑制：标题认读带数字边界，异行
        # 板行18681 不认 key 8681、ops#914 不认 ops#91，
        # 窗内也不得静默误抑制。
        super_row = dict(
            prev, id=8701,
            title="[行级久未动归因] 板行18681（owner bai0）")
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "8681", finding, T, set(),
                [super_row])
        self.assertIsNone(act)
        super_ref = dict(
            prev, id=8702,
            title="[久未更新归因] by940528-sudo/muse-ops#914")
        finding3 = dict(finding, ref="ops#91")
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "ops#91", finding3, T, set(),
                [super_ref])
        self.assertIsNone(act)
        # 并入键同享抑制（板行 9635 回放 9615→9513）：
        # 宿主自有键 9392、9513 为 merged_keys 并入命中，
        # 宿主 done 窗内同段再命中不重落；异段/窗外照落。
        host = mkrow(
            id=9615, owner="bai1", state="done", ref="ops#974",
            src="patrol-stale-row:9392", updated=T - 1324,
            title="[行级久未动归因] 板行 #9392（owner bai0）",
            meta=teamlib.fmt_meta({
                "stale_row_id": "9392",
                "stale_signature":
                    "stale_unblocked:bai0-queue-silent",
                "since": str(T - 20000),
                "merged_keys": "9513",
                "merged_hits": f"9513@{T - 9000}",
                "hit_count": "2"}))
        merged_finding = {"category": "stale_unblocked",
                          "row_id": 9513, "owner": "bai0",
                          "ref": "ops#1003", "since": T - 9000}
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "9513", merged_finding, T,
                set(), [host])
        self.assertEqual(act, {"action": "suppressed_fix_inflight",
                               "ref": "9513", "row_id": 9615})
        # 异段：9513 已有新静默段，不抑制
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "9513",
                dict(merged_finding, since=T - 3000), T,
                set(), [host])
        self.assertIsNone(act)
        # 窗外：宿主 done 超抑制窗，同段照常复发落行
        with tempfile.TemporaryDirectory() as board:
            act = stuckloop.attribution_handle(
                board, [], {}, "9513", merged_finding, T,
                set(), [dict(host, updated=T - 5 * H)])
        self.assertIsNone(act)

    def test_note_gap_validation(self):
        for cat, ev in (("missing_state", ""),
                        ("", "https://e.com/x"),
                        ("忘了看", "https://e.com/x"),
                        ("missing_state", "不是链接")):
            with self.assertRaises(ValueError):
                stuckloop.note_gap({}, cat, ev, ValueError)
        meta = stuckloop.note_gap({}, "missing_reminder",
                                  "https://e.com/x", ValueError,
                                  now=T)
        self.assertEqual(meta["gap_category"], "missing_reminder")
        self.assertEqual(meta["gap_at"], str(T))
        meta = stuckloop.note_gap(meta, "", "", ValueError)
        self.assertNotIn("gap_category", meta)

    def test_note_gap_row_only_attribution_rows(self):
        plain = mkrow(id=9, src="")
        with self.assertRaises(ValueError):
            stuckloop.note_gap_row({}, plain, "missing_state",
                                   "https://e.com/x", ValueError)
        attr = mkrow(id=10, src="patrol-stale-row:7")
        meta = stuckloop.note_gap_row({}, attr, "missing_state",
                                      "https://e.com/x", ValueError,
                                      now=T)
        self.assertEqual(meta["gap_category"], "missing_state")

    def test_note_gap_row_title_marker_attribution(self):
        # 板行 8700：人工落的归因行无 patrol src，标题标记
        # 须认作归因行，否则 gap_category 登记被拒。
        row = mkrow(id=8700, src="",
                    title="[行级久未动归因] 板行8681")
        meta = stuckloop.note_gap_row(
            {}, row, "missing_dependency",
            "https://e.com/x", ValueError, now=T)
        self.assertEqual(meta["gap_category"],
                         "missing_dependency")

    def test_note_gap_row_patrol_attribution_marker(self):
        # ops#925 板行 8887：巡扫人工归因行 [巡扫归因] 无
        # patrol src，须认作归因行登记 gap_category。
        row = mkrow(id=8887, src="",
                    title="[巡扫归因] stuck 跨 ref 等待误报")
        meta = stuckloop.note_gap_row(
            {}, row, "missing_dependency",
            "https://e.com/x", ValueError, now=T)
        self.assertEqual(meta["gap_category"],
                         "missing_dependency")

    def test_attribution_title_markers_converged(self):
        # 板行 10710：[巡扫处置] 含归因认、无归因不认；
        # 既有标记与 src 形态不回归，判读单点在 boardactivity。
        import boardactivity
        self.assertIs(stuckloop.is_attribution_row,
                      boardactivity.is_attribution_row)
        yes = ("[行级久未动归因] 板行1", "[久未更新归因] ops#1",
               "[巡扫归因] x",
               "[巡扫处置] 板行10484久未动表达归因登记 gap")
        no = ("[巡扫处置] 板行1 催办确认", "普通行谈归因",
              "[处置] 归因")
        for title in yes:
            self.assertTrue(stuckloop.is_attribution_row(
                mkrow(title=title)), title)
        for title in no:
            self.assertFalse(stuckloop.is_attribution_row(
                mkrow(title=title)), title)
        for src in ("patrol-stale-entity:ops#1",
                    "patrol-stale-row:1", "patrol-pool-queue"):
            self.assertTrue(stuckloop.is_attribution_row(
                mkrow(src=src)), src)

    def test_note_gap_row_patrol_disposal_attribution(self):
        # 板行 10700 形态：[巡扫处置]…归因 无 src 须放行登记，
        # [巡扫处置] 无归因的泛处置行仍拒。
        row = mkrow(id=10700, src="",
                    title="[巡扫处置] 板行10484久未动表达归因")
        meta = stuckloop.note_gap_row(
            {}, row, "missing_dependency",
            "https://e.com/x", ValueError, now=T)
        self.assertEqual(meta["gap_category"],
                         "missing_dependency")
        plain = mkrow(id=10701, src="",
                      title="[巡扫处置] 板行10484 催办")
        with self.assertRaises(ValueError):
            stuckloop.note_gap_row(
                {}, plain, "missing_dependency",
                "https://e.com/x", ValueError, now=T)

    def test_fix_inflight_patrol_title_markers(self):
        # fix_inflight 与 is_attribution_row 同源：[巡扫归因]/
        # [巡扫处置]归因 done 行窗内抑制，泛处置 done 不抑制。
        import tempfile
        finding = {"category": "stale_unblocked", "row_id": 8681,
                   "owner": "bai0", "ref": "ops#914",
                   "since": T - 9000}
        for rid, title, want in (
                (10702, "[巡扫归因] 板行8681 久未动", True),
                (10703, "[巡扫处置] 板行8681久未动归因", True),
                (10704, "[巡扫处置] 板行8681 催办", False)):
            prev = mkrow(id=rid, owner="bai11", state="done",
                         ref="ops#914", updated=T - 1800,
                         title=title)
            with tempfile.TemporaryDirectory() as board:
                act = stuckloop.attribution_handle(
                    board, [], {}, "8681", finding, T, set(),
                    [prev])
            if want:
                self.assertEqual(
                    act, {"action": "suppressed_fix_inflight",
                          "ref": "8681", "row_id": rid}, title)
            else:
                self.assertIsNone(act, title)

    def test_note_next_wait_guard(self):
        # 等待声明散文 next 无 blocked_by 须拒；等待不合法，
        # 不许登记时间等待，带 blocked_by/可行动 next 放行。
        msg = stuckloop.note_next_wait_guard(
            "已在待问，等对方确认；巡扫按年龄抓取，不设到期", [])
        self.assertIn("等待不合法", msg)
        self.assertIn("blocked_by", msg)
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "等对方确认", [7]))
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "现在转达五件并回帖", []))
        for prose in ("余下实质＝等回答，跟进归 ops#865 巡扫，"
                      "保持 open 不销",
                      "等待对方回答", "待反馈", "等外部答复",
                      "催办归巡扫", "保持open不销",
                      "等管理员开通权限", "待账号侧处理",
                      "预期等待至明日09:00，到期动作升级主聊天"):
            self.assertIsNotNone(
                stuckloop.note_next_wait_guard(prose, []), prose)
            self.assertIsNone(
                stuckloop.note_next_wait_guard(prose, [7]), prose)
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "用管理员通道新建 dev 项目并页面验收回帖", []))
        self.assertIsNone(stuckloop.note_next_wait_guard(
            "现在转达并回帖，回答到后另落实施行进池", []))

    def test_duty_text_close_conditions(self):
        duty = stuckloop.ATTRIBUTION_DUTY
        self.assertIn("不是归因终点", duty)
        self.assertIn("原单恢复更新不构成", duty)
        self.assertIn("--gap-category", duty)
        for cat in stuckloop.GAP_CATEGORIES:
            self.assertIn(cat, duty)


if __name__ == "__main__":
    unittest.main()
