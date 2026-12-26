#!/usr/bin/env python3
"""标题门控与机读门控一致性单测（by940528-sudo/muse-ops#379
方案 C，板行 3834 池审收敛后实施）：teamlib.title_gate_errors
判据单点正反例（前置行号缺挂硬拒/挂齐放行/已终结豁免/引号段
放行/决断·检查描述性提及放行/强触发无门控硬拒/带 blocked_by
或 hold 放行）＋ team apply_gate 撤门控终态硬拒 ＋ teamgraph
巡查 title_gate_mismatch 检出存量、合规不报 ＋ 文员 /blocked
登记后同判据只提示不回滚。
用法：python3 clerk/tests/title_gate_test.py [-v]"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))
import teamlib  # noqa: E402
import teamgraph  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

T = 1797462626


def row(**kw):
    r = {"id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
         "lease_until": 0, "gen": 1, "ref": "ops#379", "title": "x",
         "updated": T, "kind": "", "src": "", "due": 0, "holder": "",
         "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class TitleGateErrorsTest(unittest.TestCase):
    def setUp(self):
        self.rows = [row(id=1490, state="done"),
                     row(id=1495, state="done"),
                     row(id=1496, state="done"),
                     row(id=1503, owner="bai1", state="doing")]

    def test_prereq_list_missing_named(self):
        # 登记实证形态：标题列四行全 done 后、blocked_by 漏挂
        # 未终结的 1503（1490/1495/1496 已 done 豁免不报）
        errs = teamlib.title_gate_errors(
            self.rows, "板行 1490/1495/1496/1503 全 done 后收口",
            [1490, 1495, 1496])
        self.assertEqual(len(errs), 1)
        self.assertIn("#1503", errs[0])
        self.assertNotIn("#1490", errs[0])

    def test_prereq_hung_or_terminal_passes(self):
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "板行 1490/1503 全 done 后收口", [1503]), [])
        # 前置全终结不要求挂（gate 硬拒给已 done 行补门控）
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "板行 1490、1495 全 done 后收口", []), [])
        # 已归档前置同豁免
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "等板行 1400 合入后开工", [],
            archived_ids={1400}), [])

    def test_prereq_forms(self):
        for title in ("等板行 1503 合入后开工",
                      "待上游板行 1503 done 后推进",
                      "板行 1503（方案）done 且回帖后推进",
                      "前置：板行 1503"):
            errs = teamlib.title_gate_errors(self.rows, title, [])
            self.assertEqual(len(errs), 1, title)
            self.assertIn("#1503", errs[0], title)

    def test_prereq_does_not_cross_chinese_comma(self):
        # 前置判读不跨中文逗号：逗号后的 done 后不回挂前行号
        title = "板行 1503 的结论已同步，done 后收口"
        self.assertFalse(any(
            rx.search(title)
            for rx in teamlib._TITLE_GATE_PREREQ_RES))
        # 无逗号同形态仍认前置（正对照）
        title = "板行 1503 的结论已同步 done 后收口"
        self.assertTrue(any(
            rx.search(title)
            for rx in teamlib._TITLE_GATE_PREREQ_RES))

    def test_descriptive_mention_no_trigger(self):
        # 描述性「板行 N」提及（出处/对象引用）不触发
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "核板行 1503 现状并回帖", []), [])
        # 引号段内声明是转述，不触发（检查行实证形态）
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "转述「等板行 1503 done 后」是否属实", [],
            kind="check"), [])

    def test_strong_trigger_needs_machine_gate(self):
        # 登记实证形态：触发型标题无机读门控
        title = "触发=题库优化完成，未触发不认领"
        errs = teamlib.title_gate_errors(self.rows, title, [])
        self.assertEqual(len(errs), 1)
        self.assertIn("机读门控", errs[0])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [1503]), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [], meta="hold=bai3 触发后恢复"), [])

    def test_weak_trigger_own_attribute_only(self):
        for title in ("[押后] 等外部条件", "押后：等外部条件",
                      "[方案] 触发=外部条件",
                      "[方案][押后] 等外部条件",
                      "[方案] [触发=外部条件] 等外部条件"):
            self.assertEqual(len(teamlib.title_gate_errors(
                self.rows, title, [])), 1, title)
        # 中段描述性提及不触发（含中段方括号标签，
        # by940528-sudo/muse-pings#203 bai1 changes 探针）
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "标题含（押后）描述存量", []), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "存量押后件处置", []), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "处置[押后]标记误报机制", []), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "处置[触发条件]字段命名", []), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "[方案] 处置[押后]标记误报机制", []), [])

    def test_decide_check_broadcast_exemptions(self):
        # 决断行描述他行押后形态须可认领（板行 2301 实证）
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "[决断] 板行 2077 押后件触发=题库优化完成",
            [], kind="decide"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "[检查] 押后：核存量", [], kind="check"), [])
        # 广播行按设计不认领，前置/弱触发豁免；强声明一律生效
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "[全队] 板行 1503 全 done 后回帖", []), [])
        self.assertEqual(len(teamlib.title_gate_errors(
            self.rows, "[全队] 未触发不认领份额", [])), 1)


    def test_external_event_wait_needs_machine_gate(self):
        # 板行 9595 实证形态：check 承接行等外部事件裸 ready
        title = ("[ops#1000首验承接] 等下一次用户核查场合外部事件："
                 "事件发生后bai5回帖逐项对关闭条件并关单")
        for kind in ("check", "work", ""):
            errs = teamlib.title_gate_errors(
                self.rows, title, [], kind=kind)
            self.assertEqual(len(errs), 1, kind)
            self.assertIn("等外部事件", errs[0])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [1503], kind="check"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [], kind="check",
            meta="hold=bai5 等用户核查场合首验后恢复"), [])
        # 描述性中段提及/引号转述不触发
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "核等外部事件行现状并回帖", [],
            kind="check"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "转述「等下一次核查场合」是否属实", [],
            kind="check"), [])

    def test_holder_prereq_needs_machine_expression(self):
        # 板行 10389 实证形态：check 行前提持有者认领裸 ready
        title = ("[check][SW2.5][F53残件] dev站PL视角浏览器确认"
                 "（前提：已存PL开发测试登录持有者认领；"
                 "无PL登录持有者时落行给bai0转达）")
        for kind in ("check", "work", ""):
            errs = teamlib.title_gate_errors(
                self.rows, title, [], kind=kind)
            self.assertEqual(len(errs), 1, kind)
            self.assertIn("--capability", errs[0])
        # capability slug / blocked_by / hold 任一机读表达放行
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [], kind="check",
            meta="capability=sw25-pl-dev-login"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [1503], kind="check"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, title, [], kind="check",
            meta="hold=bai0 等PL登录提供后恢复"), [])
        # 需…持有者 / 等…持有者认领形态同认
        for t in ("dev站确认（需已存登录持有者认领）",
                  "等PL登录持有者认领后确认"):
            self.assertEqual(len(teamlib.title_gate_errors(
                self.rows, t, [], kind="check")), 1, t)
        # 描述性提及/引号转述/广播不触发
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "核持有者认领行现状并回帖", [],
            kind="check"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "转述「前提：持有者认领」是否属实", [],
            kind="check"), [])
        self.assertEqual(teamlib.title_gate_errors(
            self.rows, "[全队] 前提：持有者认领份额", []), [])


class GateFinalStateTest(unittest.TestCase):
    def test_gate_remove_prereq_refused_rows_untouched(self):
        rows = [row(id=1503, owner="bai1", state="doing"),
                row(id=1600, title="板行 1503 全 done 后收口",
                    blocked_by=[1503])]
        with self.assertRaises(team.BusinessError) as cm:
            team.apply_gate(rows, "bai10", 1600,
                            remove_blocked=[1503],
                            reason="https://example.invalid/x", t=T)
        self.assertIn("#1503", str(cm.exception))
        self.assertEqual(rows[1]["blocked_by"], [1503])

    def test_gate_add_missing_prereq_passes(self):
        rows = [row(id=1503, owner="bai1", state="doing"),
                row(id=1600, title="板行 1503 全 done 后收口")]
        r = team.apply_gate(rows, "bai10", 1600, add_blocked=[1503],
                            reason="https://example.invalid/x", t=T)
        self.assertEqual(r["blocked_by"], [1503])


class PatrolFindingTest(unittest.TestCase):
    def test_stock_mismatch_found_compliant_not_reported(self):
        rows = [row(id=1503, owner="bai1", state="doing"),
                row(id=1600, title="板行 1503 全 done 后收口"),
                row(id=1601, title="板行 1503 全 done 后推进",
                    blocked_by=[1503]),
                row(id=1602, state="done",
                    title="板行 1503 全 done 后旧行")]
        index = teamgraph.build_index(rows, archived_ids=())
        findings = teamgraph.board_findings(
            index, rows, {"bai1": T}, T + 60)
        hits = [f for f in findings
                if f["category"] == "title_gate_mismatch"]
        self.assertEqual([f["row_id"] for f in hits], [1600])
        self.assertIn("#1503", hits[0]["waiting_on"])


class ClerkBlockedPromptTest(unittest.TestCase):
    def test_blocked_registration_prompts_not_rollback(self):
        import reconciler
        rows = [row(id=1503, owner="bai1", state="doing",
                    ref="ops#379"),
                row(id=1600, owner="bai10", state="doing",
                    ref="ops#379",
                    title="板行 1503、1504 全 done 后收口",
                    blocked_by=[])]
        ev = {"body": "[bai10] /blocked #1503 ｜ 到期推进",
              "number": 379, "repo": "muse-ops",
              "author_association": "OWNER",
              "author_login": "by940528-sudo"}
        plans = reconciler.reconcile_blocked(ev, rows, T)
        self.assertEqual(plans[0]["kind"], "blocked-row")
        # 登记照常落（不回滚），确认帖附一致性提示明示仍缺 1504
        self.assertEqual(plans[0]["update"]["set"]["blocked_by"],
                         ["#1503"])
        self.assertIn("标题门控一致性提示", plans[0]["draft"])
        self.assertIn("#1504", plans[0]["draft"])


if __name__ == "__main__":
    unittest.main()
