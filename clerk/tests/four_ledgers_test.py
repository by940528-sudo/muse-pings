#!/usr/bin/env python3
"""文员四账机械化测试（C5 T1-T4，板行 1729，by940528-sudo/muse-ops#349）。

T1 跨仓轮次计数（plan_xrepo_rounds）、T2 墙钟 50/100/升 bai0
（mech.wallclock_stage＋plan_wallclock_scan）；T3 状态块与 T4
复盘校验已有实现，测试在 mech_test.py（StatusBlockSituationTest
／RecapReportTest），本文件只补 T1/T2 与计数继承。

用法：python3 clerk/tests/four_ledgers_test.py [-v]
"""
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import clerk as clerk_mod  # noqa: E402
import mech  # noqa: E402
import teamlib  # noqa: E402

NOW = 1797200000


# 承载行 ref 是被测 PR 本身（muse-ops#355 -> ops#355），不是 PR 正文
# 关联单 #349：plan_xrepo_rounds 按 PR 的板行 ref 找承载行（返工
# 板行 1763，bai1 一审打回条目 1）。关联单行在用例里显式写 ref。
def row(id, owner="pool", state="ready", ref="ops#355", kind="review",
        meta="", src="", title="[审] muse-ops PR #355", blocked_by=None):
    return {"id": id, "owner": owner, "state": state,
            "blocked_by": list(blocked_by or []),
            "lease_until": 0, "gen": 1, "ref": ref, "title": title,
            "updated": NOW, "kind": kind, "src": src, "due": 0,
            "holder": "", "meta": meta}


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


class WallclockPureTest(unittest.TestCase):
    def test_size_class_declaration(self):
        self.assertEqual(mech.parse_size_class("活", "大小：大件\n正文"),
                         "大件")
        self.assertEqual(mech.parse_size_class("[小件] 活", ""), "小件")
        # 正文随口提及不认，无声明默认中件
        self.assertEqual(mech.parse_size_class(
            "活", "讨论小件与大件分档口径"), "中件")

    def test_stages(self):
        created = NOW - 24 * 3600
        self.assertEqual(mech.wallclock_stage(created, NOW, "中件")[0], 50)
        self.assertEqual(mech.wallclock_stage(
            NOW - 48 * 3600, NOW, "中件")[0], 100)
        self.assertEqual(mech.wallclock_stage(
            NOW - 72 * 3600, NOW, "中件")[0], "bai0")
        self.assertIsNone(mech.wallclock_stage(
            NOW - 3600, NOW, "中件")[0])
        self.assertIsNone(mech.wallclock_stage(0, NOW, "中件")[0])
        self.assertEqual(mech.wallclock_stage(
            NOW - 12 * 3600, NOW, "小件")[0], 50)


class WallclockScanTest(unittest.TestCase):
    def _ev(self, issues):
        return {"xrepo": {"muse-ops": {"open_issues": issues}},
                "archived_srcs": []}

    def test_three_stages_and_dedup(self):
        issues = [
            {"number": 1, "title": "过半单", "body": "",
             "created_at": iso(NOW - 25 * 3600)},
            {"number": 2, "title": "到期单", "body": "大小：小件",
             "created_at": iso(NOW - 25 * 3600)},
            {"number": 3, "title": "升级单", "body": "",
             "created_at": iso(NOW - 80 * 3600)},
            {"number": 4, "title": "新单", "body": "",
             "created_at": iso(NOW - 3600)},
            {"number": 5, "title": "某总单", "body": "",
             "created_at": iso(NOW - 200 * 3600)},
        ]
        actions = clerk_mod.plan_wallclock_scan(self._ev(issues), [], NOW)
        by_src = {a["row"]["src"]: a for a in actions}
        self.assertEqual(set(by_src), {"wallclock-50:muse-ops#1",
                                       "wallclock-100:muse-ops#2",
                                       "wallclock-bai0:muse-ops#3"})
        self.assertEqual(by_src["wallclock-bai0:muse-ops#3"]
                         ["row"]["owner"], "bai0")
        self.assertIn("墙钟过半",
                      by_src["wallclock-50:muse-ops#1"]["row"]["title"])
        # 已落行同阶段不重落（板+归档双查）
        rows = [row(9, ref="ops#1", kind="check",
                    src="wallclock-50:muse-ops#1")]
        ev = self._ev(issues)
        ev["archived_srcs"] = ["wallclock-100:muse-ops#2"]
        actions = clerk_mod.plan_wallclock_scan(ev, rows, NOW)
        self.assertEqual([a["row"]["src"] for a in actions],
                         ["wallclock-bai0:muse-ops#3"])

    # ---- 门控期豁免四样本（by940528-sudo/muse-ops#324 板行
    # 3287 裁定 A，板行 3304）：bai0 阶段窄判据 ----
    def _bai0_issue(self, n=10):
        return [{"number": n, "title": "伞单", "body": "",
                 "created_at": iso(NOW - 80 * 3600)}]

    def _carrier(self, blocked_by):
        return row(100, ref="ops#10", kind="check",
                   title="[核关闭条件] 前置全 done 后核关闭条件",
                   blocked_by=blocked_by)

    def _row_srcs(self, actions):
        return [a["row"]["src"] for a in actions if a.get("row")]

    def test_gated_carrier_not_escalated(self):
        # 样本一：未 done 行全被未 done 前置门控＋载体行，
        # 门控期不落 bai0 升级行（只出声披露）；50/100 不变
        rows = [self._carrier([999]),
                row(999, ref="ops#99", kind="work", title="[实施] 前置")]
        actions = clerk_mod.plan_wallclock_scan(
            self._ev(self._bai0_issue()), rows, NOW)
        self.assertEqual(self._row_srcs(actions), [])
        self.assertTrue(any("墙钟不升 bai0" in a["text"]
                            for a in actions))
        issue100 = [{"number": 10, "title": "伞单", "body": "",
                     "created_at": iso(NOW - 50 * 3600)}]
        actions = clerk_mod.plan_wallclock_scan(
            self._ev(issue100), rows, NOW)
        self.assertEqual(self._row_srcs(actions),
                         ["wallclock-100:muse-ops#10"])

    def test_unlocked_carrier_pool_check_first(self):
        # 样本二：载体解锁（前置 done）先落池 check 行给
        # 24h 处置窗，不在解锁瞬间直升 bai0
        rows = [self._carrier([999]),
                row(999, ref="ops#99", kind="work", state="done",
                    title="[实施] 前置")]
        actions = clerk_mod.plan_wallclock_scan(
            self._ev(self._bai0_issue()), rows, NOW)
        self.assertEqual(self._row_srcs(actions),
                         ["wallclock-unlocked:muse-ops#10"])
        r = actions[0]["row"]
        self.assertEqual((r["owner"], r["kind"]), ("pool", "check"))
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["wallclock_unlocked_at"], str(NOW))

    def test_unlocked_window_expired_escalates(self):
        # 样本三：解锁处置窗未满不升，窗满仍未关升 bai0
        carrier = self._carrier([999])
        prereq = row(999, ref="ops#99", kind="work", state="done",
                     title="[实施] 前置")
        for since, expect in ((NOW - 3600, []),
                              (NOW - 25 * 3600,
                               ["wallclock-bai0:muse-ops#10"])):
            unlocked = row(
                101, ref="ops#10", kind="check",
                src="wallclock-unlocked:muse-ops#10",
                title="[墙钟解锁处置] 载体已解锁",
                meta=teamlib.fmt_meta(
                    {"wallclock_unlocked_at": str(since)}))
            actions = clerk_mod.plan_wallclock_scan(
                self._ev(self._bai0_issue()),
                [carrier, prereq, unlocked], NOW)
            self.assertEqual(self._row_srcs(actions), expect)
            if expect:
                self.assertEqual(actions[0]["row"]["owner"], "bai0")

    def test_unlocked_archived_window_by_since(self):
        # 样本五（by940528-sudo/muse-ops#526 板行 3720）：done 即
        # 归档后解锁行已归档不再证明处置窗满——按归档留痕时刻
        # 判窗，窗内不升 bai0、窗满照常升
        carrier = self._carrier([999])
        prereq = row(999, ref="ops#99", kind="work", state="done",
                     title="[实施] 前置")
        for since, expect in ((NOW - 3600, []),
                              (NOW - 25 * 3600,
                               ["wallclock-bai0:muse-ops#10"])):
            ev = self._ev(self._bai0_issue())
            ev["archived_srcs"] = ["wallclock-unlocked:muse-ops#10"]
            ev["archived_src_since"] = {
                "wallclock-unlocked:muse-ops#10": since}
            actions = clerk_mod.plan_wallclock_scan(
                ev, [carrier, prereq], NOW)
            self.assertEqual(self._row_srcs(actions), expect)

    def test_workable_row_escalates_despite_carrier(self):
        # 样本四：有未门控可施工行照常升 bai0，不豁免；
        # 载体从未门控（blocked_by 空）同样照常升
        rows = [self._carrier([999]),
                row(999, ref="ops#99", kind="work", title="[实施] 前置"),
                row(102, ref="ops#10", kind="work", title="[实施] 可施工")]
        actions = clerk_mod.plan_wallclock_scan(
            self._ev(self._bai0_issue()), rows, NOW)
        self.assertEqual(self._row_srcs(actions),
                         ["wallclock-bai0:muse-ops#10"])
        actions = clerk_mod.plan_wallclock_scan(
            self._ev(self._bai0_issue()), [self._carrier([])], NOW)
        self.assertEqual(self._row_srcs(actions),
                         ["wallclock-bai0:muse-ops#10"])

    def test_rounds_exhausted_skips_wallclock(self):
        issues = [{"number": 7, "title": "耗尽单", "body": "",
                   "created_at": iso(NOW - 100 * 3600)}]
        rows = [row(9, ref="ops#7",
                    meta=teamlib.fmt_meta({"rounds": "3"}))]
        self.assertEqual(
            clerk_mod.plan_wallclock_scan(self._ev(issues), rows, NOW),
            [])


PR_BODY = "Agent: bai2\n单：by940528-sudo/muse-ops#349\n执行人：bai2｜审查者：pool\n"


def verdict_comment(cid, signer="bai9", action="changes", ts=NOW - 3600,
                    sha="abc1234", reason="理由一二三"):
    return {"id": cid, "created_at": iso(ts),
            "author_association": "OWNER",
            "body": f"[{signer} 一审] /verdict {action}@{sha} ｜ {reason}"}


def rereview_comment(cid, ts):
    return {"id": cid, "created_at": iso(ts),
            "author_association": "OWNER",
            "body": "[bai2] 返工交件，请复审"}


class XrepoRoundsTest(unittest.TestCase):
    def _data(self, comments):
        return {"open_prs": [{"number": 355, "title": "[bai2] 活",
                              "body": PR_BODY}],
                "pr_comments": {"355": comments}}

    def test_changes_counted_ledger_and_idempotent(self):
        rows = [row(10, owner="bai9"), row(11, owner="bai2",
                                           kind="work", ref="ops#349")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data([verdict_comment(101)]), rows, {})
        kinds = [a["kind"] for a in actions]
        self.assertEqual(kinds, ["rounds-count", "rounds-ledger"])
        meta = teamlib.parse_meta(actions[0]["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertIn("c101=1", meta["rounds_src"])
        ledger = actions[1]["comment"]
        self.assertEqual((ledger["repo"], ledger["number"]),
                         ("muse-ops", 349))
        self.assertTrue(ledger["body"].startswith(
            "轮次：1/3｜事件：打回｜经手：bai9"))
        # 已计数重扫不重复 +1、不重发账
        rows2 = [row(10, owner="bai9",
                     meta=actions[0]["update"]["set"]["meta"])]
        self.assertEqual(clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data([verdict_comment(101)]), rows2, {}),
            [])

    def test_warning_and_exhausted_decide_row(self):
        # 真轮次：每轮新头＋作者请复审交件信号（同头同结论重提
        # 不计轮，见 test_same_head_same_verdict_repost_dedup）
        comments = [verdict_comment(101, ts=NOW - 7200),
                    rereview_comment(201, NOW - 5400),
                    verdict_comment(102, ts=NOW - 3600, sha="def5678",
                                    reason="理由四五六")]
        rows = [row(10, owner="bai9")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        kinds = [a["kind"] for a in actions]
        self.assertIn("rounds-warning-row", kinds)
        warn = next(a for a in actions
                    if a["kind"] == "rounds-warning-row")
        self.assertEqual(warn["row"]["owner"], "pool")
        # 第三轮耗尽落 decide 行，当事人含作者与经手人
        comments += [rereview_comment(202, NOW - 1800),
                     verdict_comment(103, ts=NOW - 60, sha="fed9012",
                                     reason="理由七八九")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        dec = next(a for a in actions
                   if a["kind"] == "rounds-exhausted-row")
        self.assertEqual(dec["row"]["kind"], "decide")
        parties = teamlib.parse_meta(dec["row"]["meta"])["parties"]
        self.assertEqual(set(parties.split(",")), {"bai2", "bai9"})

    def test_same_head_same_verdict_repost_dedup(self):
        # 板行 2244 活例形态（muse-pings PR #111 头 cbf86ffe）：
        # 同一打回因机读行补提被原样重提三次，中间还有作者帖，
        # 只计一轮、不落预警，重复来源落 rounds_skip
        comments = [verdict_comment(101, ts=NOW - 7200),
                    verdict_comment(102, ts=NOW - 5400),
                    rereview_comment(201, NOW - 3600),
                    verdict_comment(103, ts=NOW - 1800)]
        rows = [row(10, owner="bai9")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        kinds = [a["kind"] for a in actions]
        self.assertNotIn("rounds-warning-row", kinds)
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertIn("c101=1", meta["rounds_src"])
        self.assertEqual(meta.get("rounds_skip"), "c102,c103")
        # 重扫（meta 已落）：零新计、零新账
        rows2 = [row(10, owner="bai9",
                     meta=count["update"]["set"]["meta"])]
        self.assertEqual(clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows2, {}), [])
        # 首提已计、重提后到（分两轮扫描）：重提只落 skip 不计轮
        rows3 = [row(10, owner="bai9", meta=teamlib.fmt_meta(
            {"rounds": "1", "rounds_src": "c101=1"}))]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows3, {})
        self.assertEqual([a["kind"] for a in actions
                          if a["kind"] == "rounds-count"], [])
        skip_act = next(a for a in actions
                        if a["kind"] == "rounds-skip")
        meta = teamlib.parse_meta(skip_act["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertEqual(meta.get("rounds_skip"), "c102,c103")

    def test_same_head_different_reason_counts(self):
        # 同头不同结论是新判读：交件信号在场时计新轮
        comments = [verdict_comment(101, ts=NOW - 7200),
                    rereview_comment(201, NOW - 5400),
                    verdict_comment(102, ts=NOW - 3600,
                                    reason="另一处须修")]
        rows = [row(10, owner="bai9")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "2")
        self.assertIn("rounds-warning-row",
                      [a["kind"] for a in actions])

    def test_in_transit_skip_then_repost_counts(self):
        # 板行 2286（bai4 打回 7672551759）：去重键只登记真正
        # 计过轮的事件。changes@aaa 计第 1 轮 -> changes@bbb
        # 无交件信号在途 skip（没计过）-> 作者请复审 -> 同头
        # 同结论重提 changes@bbb 须计第 2 轮，不得被去重吞；
        # 计过之后再同头同结论重提才落 dup skip。
        comments = [verdict_comment(101, ts=NOW - 9000, sha="aaa1111"),
                    verdict_comment(102, ts=NOW - 7200, sha="bbb2222"),
                    rereview_comment(201, NOW - 5400),
                    verdict_comment(103, ts=NOW - 3600, sha="bbb2222"),
                    verdict_comment(104, ts=NOW - 1800, sha="bbb2222")]
        rows = [row(10, owner="bai9")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "2")
        self.assertIn("c101=1", meta["rounds_src"])
        self.assertIn("c103=2", meta["rounds_src"])
        self.assertEqual(meta.get("rounds_skip"), "c102,c104")
        self.assertIn("rounds-warning-row",
                      [a["kind"] for a in actions])
        # 分两轮扫描：首轮已落 rounds=1＋在途 skip c102 存量，
        # 交件后重提 c103 到达时照样计第 2 轮（存量 skip 不
        # 登记去重键）
        rows2 = [row(10, owner="bai9", meta=teamlib.fmt_meta(
            {"rounds": "1", "rounds_src": "c101=1",
             "rounds_skip": "c102"}))]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments[:4]), rows2, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "2")
        self.assertIn("c103=2", meta["rounds_src"])
        # 重扫（meta 已落）：零新计、零新 skip
        rows3 = [row(10, owner="bai9", meta=teamlib.fmt_meta(
            {"rounds": "2", "rounds_src": "c101=1,c103=2",
             "rounds_skip": "c102,c104"}))]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows3, {})
        self.assertEqual([a["kind"] for a in actions
                          if a["kind"] in ("rounds-count",
                                           "rounds-skip")], [])

    def test_approve_new_cycle_same_head_changes_counts(self):
        # 板行 2286 口径：approve 开新周期后同头同结论再打回
        # 是新周期新判读，不去重、照交件门计新轮；该次计轮后
        # 无新 approve 的同头同结论重提仍去重落 skip。
        comments = [verdict_comment(101, ts=NOW - 9000, sha="aaa1111"),
                    verdict_comment(102, ts=NOW - 7200, sha="aaa1111",
                                    action="approve", reason="通过"),
                    verdict_comment(103, ts=NOW - 3600, sha="aaa1111"),
                    verdict_comment(104, ts=NOW - 1800, sha="aaa1111")]
        rows = [row(10, owner="bai9")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "2")
        self.assertIn("c101=1", meta["rounds_src"])
        self.assertIn("c103=2", meta["rounds_src"])
        self.assertEqual(meta.get("rounds_skip"), "c104")
        # 存量已计（rounds_src 在册）＋approve 后重提：同样计
        # 新轮，不被存量登记的去重键吞掉
        rows2 = [row(10, owner="bai9", meta=teamlib.fmt_meta(
            {"rounds": "1", "rounds_src": "c101=1"}))]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments[:3]), rows2, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "2")
        self.assertIn("c103=2", meta["rounds_src"])

    def test_round_cmd_party_gate(self):
        comments = [
            {"id": 201, "created_at": iso(NOW - 3600),
             "author_association": "OWNER",
             "body": "[bai2] /round 异议往返 ｜ 异议成立重审"},
            {"id": 202, "created_at": iso(NOW - 1800),
             "author_association": "OWNER",
             "body": "[bai5] /round 改派重开 ｜ 无关署名不计"},
        ]
        # 作者 bai2 须在现算成员集内（关联单行），否则 /round
        # 署名过不了成员门——与承载行 ref 错位同属 fixture 问题。
        rows = [row(10, owner="bai9"), row(11, owner="bai5",
                                           kind="work"),
                row(12, owner="bai2", kind="work", ref="ops#349")]
        actions = clerk_mod.plan_xrepo_rounds(
            "muse-ops", self._data(comments), rows, {})
        count = next(a for a in actions if a["kind"] == "rounds-count")
        meta = teamlib.parse_meta(count["update"]["set"]["meta"])
        self.assertEqual(meta["rounds"], "1")
        self.assertIn("c201=1", meta["rounds_src"])

    def test_status_block_chain_max_only_without_live_review(self):
        # B5 调和（返工板行 1763，bai1 打回条目 2）：有 live 审查行
        # 时轮次栏只认 live 行（既有 bookkeep_test B5 例）；无 live
        # 审查行时才取同 ref 链最大值——跨仓计轮可能只落 done
        # 承载行，块上旧栏须被链现值纠正。
        rows = [row(600, owner="bai1", ref="pings#39", state="done",
                    meta=teamlib.fmt_meta({"rounds": "2"}))]
        ev = {"xrepo": {"muse-pings": {"open_issues": [], "open_prs": [
            {"number": 39, "title": "t",
             "body": "> 在办〔板况：bai1 done〕 ｜ 板行 600 ｜ 轮次：1/3\n"}]}}}
        actions = clerk_mod.plan_bookkeep_scan(ev, rows, NOW)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["patch_body"]["used"], 2)


if __name__ == "__main__":
    unittest.main()
