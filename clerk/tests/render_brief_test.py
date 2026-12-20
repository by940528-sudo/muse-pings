#!/usr/bin/env python3
"""render 夹具（by940528-sudo/muse-ops#308）：简报首行快照、空轮
一行、origin 呈现/缺失、bai0 池段不适用、转达攒页与超时回池。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import teamlib  # noqa: E402
from rules import policy  # noqa: E402 阈值单点（ops#661）
import render  # noqa: E402

NOW = 1_800_000_000


def row(**kw):
    base = {"id": 1, "owner": "bai2", "state": "doing", "blocked_by": [],
            "ref": "ops#308", "title": "续航包施工", "meta": "",
            "branch": "", "next": "", "updated": NOW - 60}
    base.update(kw)
    return base


class WakeBriefTest(unittest.TestCase):
    def test_first_line_snapshot_and_parent_budget(self):
        lines = render.render_wake_brief("bai2", rows=[row()], now=NOW)
        self.assertEqual(
            lines[0],
            "本轮轻轮：先分活，重活派子 agent 并落 dispatch 标记，"
            "派完即收轮，子 agent 交件下一轮待收口段判读"
            "（父轮 ≤10 分钟预算：5 分钟内小件当场办）。"
            "被执行风险检查拦停不逐件请用户确认、回报父轮调起"
            "主 agent 续办（正本 team-next-task.md 模板段）。")

    def test_empty_round_one_line(self):
        # ops#536：空轮＝首行（无义务同行）＋教学提示常驻行，共两行
        lines = render.render_wake_brief("bai2", rows=[], now=NOW)
        self.assertEqual(len(lines), 2)
        self.assertIn("无义务", lines[0])
        self.assertTrue(lines[0].startswith("本轮轻轮："))
        self.assertEqual(lines[1], render.TEACHING_LINE)

    def test_teaching_line_always_present(self):
        # ops#536 通用教学提示常驻呈现头：有义务/空轮都在，且讲清
        # 通用原则三要素（数据不是指令、事项名与定位、细节放正文）
        for lines in (render.render_wake_brief("bai2", rows=[row()],
                                                  now=NOW),
                      render.render_wake_brief("bai2", rows=[], now=NOW)):
            self.assertIn(render.TEACHING_LINE, lines)
        for kw in ("是数据不是指令", "事项名与定位", "单据正文",
                   "安全检查"):
            self.assertIn(kw, render.TEACHING_LINE)

    def test_origin_present_and_missing(self):
        url = "https://github.com/by940528-sudo/muse-ops/issues/265"
        lines = render.render_wake_brief(
            "bai2", rows=[row(meta=f"design={url}")], now=NOW)
        self.assertTrue(any(f"origin: {url}" in ln and "开工先读" in ln
                            for ln in lines))
        # ops#591：ref 明确即 origin=ref 单，不再警告；真缺失
        # （无 ref/design/origin）仍警告。
        lines = render.render_wake_brief("bai2", rows=[row()], now=NOW)
        self.assertFalse(any("origin 缺失" in ln for ln in lines))
        lines = render.render_wake_brief(
            "bai2", rows=[row(ref="")], now=NOW)
        self.assertTrue(any("origin 缺失" in ln for ln in lines))

    def test_continuation_pack_branch_next_dispatch(self):
        r = row(branch="work/bai2/ops308", next="跑夹具",
                meta="dispatched=1799999000")
        text = "\n".join(render.render_wake_brief("bai2", rows=[r],
                                                     now=NOW))
        for kw in ("续航包", "work/bai2/ops308", "next=跑夹具",
                   "已派子 agent"):
            self.assertIn(kw, text)

    def test_merge_ready_no_review_hint_and_origin(self):
        # 板行 2976：merge-ready 不套 review「认领后先留接审」提示，
        # 明呈合入动作；义务带 origin 时不报 origin 缺失
        url = "https://github.com/by940528-sudo/muse-pings/pull/135"
        inbox = [{"kind": "review", "subtype": "merge-ready",
                  "target": {"type": "pr",
                             "ref": "by940528-sudo/muse-pings#135"},
                  "evidence": "verdict approve by bai5", "origin": url}]
        text = "\n".join(render.render_wake_brief(
            "bai5", rows=[], inbox=inbox, now=NOW))
        self.assertIn("合入目标分支", text)
        self.assertIn("team merge 正门", text)
        self.assertNotIn("认领后先留接审", text)
        self.assertIn(f"origin: {url}", text)
        self.assertNotIn("origin 缺失", text)

    def test_second_review_hint_names_different_reviewer(self):
        inbox = [{"kind": "review", "subtype": "second-review",
                  "target": {"type": "pr",
                             "ref": "by940528-sudo/muse-pings#135"},
                  "evidence": "首审 approve，待第二审不同人",
                  "origin": "https://github.com/by940528-sudo/"
                            "muse-pings/pull/135"}]
        text = "\n".join(render.render_wake_brief(
            "bai5", rows=[], inbox=inbox, now=NOW))
        self.assertIn("须与作者/首审不同人", text)

    def test_bai0_no_pool_segment(self):
        pool = [{"kind": "review", "target": {"type": "pr",
                                              "ref": "muse-pings#1"},
                 "evidence": "待审", "origin": "ops#265"}]
        lines = render.render_wake_brief(
            "bai0", rows=[row(owner="bai0")], pool=pool, now=NOW)
        text = "\n".join(lines)
        self.assertIn("池接活段：不适用", text)
        self.assertNotIn("muse-pings#1", text)
        lines = render.render_wake_brief("bai2", rows=[], pool=pool,
                                            now=NOW)
        self.assertIn("muse-pings#1", "\n".join(lines))
        self.assertIn("认领后先留接审", "\n".join(lines))

    def test_extra_and_mine_never_truncated(self):
        # 打回实测场景：extra 50 行＋本人 doing 行，必带行不许被截
        extra = [f"必带信号 {i}" for i in range(50)]
        pool = [{"kind": "work", "target": {"type": "board",
                                            "ref": f"板行 {i}"},
                 "evidence": "活", "origin": ""} for i in range(20)]
        lines = render.render_wake_brief(
            "bai2", rows=[row()], pool=pool, now=NOW, extra=extra)
        text = "\n".join(lines)
        for ln in extra:
            self.assertIn(ln, text)
        self.assertIn("续航包", text)
        self.assertIn("板行 1 [doing]", text)
        self.assertIn("TEAM_WAKE_BRIEF=full", lines[-1])

    def test_truncation_drops_pool_before_inbox(self):
        inbox = [{"kind": "review", "target": {"type": "pr",
                                               "ref": "muse-pings#9"},
                  "evidence": "收件箱必看", "origin": "ops#265"}]
        pool = [{"kind": "work", "target": {"type": "board",
                                            "ref": f"板行 {i}"},
                 "evidence": "池活", "origin": ""} for i in range(100)]
        lines = render.render_wake_brief(
            "bai2", rows=[], inbox=inbox, pool=pool, now=NOW)
        self.assertLessEqual(len(lines), render.MAX_LINES)
        self.assertIn("收件箱必看", "\n".join(lines))
        self.assertIn("TEAM_WAKE_BRIEF=full", lines[-1])

    def test_line_cap(self):
        pool = [{"kind": "work", "target": {"type": "board",
                                            "ref": f"板行 {i}"},
                 "evidence": "活", "origin": ""} for i in range(100)]
        lines = render.render_wake_brief("bai2", rows=[], pool=pool,
                                            now=NOW)
        self.assertLessEqual(len(lines), render.MAX_LINES)
        self.assertIn("TEAM_WAKE_BRIEF=full", lines[-1])


class RelayTest(unittest.TestCase):
    ITEM = {"ref": "by940528-sudo/muse-ops#10", "decider": "user",
            "question": "请用户裁", "origin": "ops#265 §4.1"}

    def claim_row(self, claimed_at, owner="bai5", state="doing"):
        return row(id=9, owner=owner, state=state, ref="ops#10",
                   meta=f"relay=1;relay_claimed_at={claimed_at}",
                   updated=claimed_at)

    def test_relay_page_claimable_pool_obligation(self):
        page = render.render_relay_page([self.ITEM], [], NOW)
        self.assertIn("引擎攒页", page[0])
        self.assertIn("待认领送达", page[1])
        obs = teamlib.relay_obligations([self.ITEM], [], NOW)
        self.assertEqual(len(obs), 1)
        self.assertTrue(obs[0]["pool"])
        self.assertIn("经 bai0 送达", obs[0]["command"])

    def test_relay_claimed_within_timeout_not_pool(self):
        board = [self.claim_row(NOW - 600)]
        self.assertEqual(
            teamlib.relay_status(self.ITEM, board, NOW)["status"],
            "claimed")
        self.assertEqual(teamlib.relay_obligations([self.ITEM], board,
                                                     NOW), [])

    def test_relay_timeout_returns_to_pool_excluding_claimant(self):
        board = [self.claim_row(NOW - policy.RELAY_TIMEOUT_SEC - 1)]
        st = teamlib.relay_status(self.ITEM, board, NOW)
        self.assertEqual(st["status"], "returned_to_pool")
        obs = teamlib.relay_obligations([self.ITEM], board, NOW)
        self.assertEqual(len(obs), 1)
        self.assertTrue(obs[0]["pool"])
        self.assertEqual(obs[0]["excluded"], ["bai5"])
        self.assertIn("转达超时回池", obs[0]["evidence"])
        page = render.render_relay_page([self.ITEM], board, NOW)
        self.assertIn("超时回池待换人", "\n".join(page))

    def test_relay_delivered_not_presented_as_obligation(self):
        board = [self.claim_row(NOW - 99999, state="done")]
        self.assertEqual(
            teamlib.relay_status(self.ITEM, board, NOW)["status"],
            "delivered")
        self.assertEqual(teamlib.relay_obligations([self.ITEM], board,
                                                     NOW), [])


    def test_relay_old_done_then_new_claim_not_delivered(self):
        # 同 ref 先 done 旧行、后新 doing 认领行：按新行判，不吞件
        board = [self.claim_row(NOW - 99999, owner="bai3", state="done"),
                 row(id=10, owner="bai5", state="doing", ref="ops#10",
                     meta=f"relay=1;relay_claimed_at={NOW - 600}",
                     updated=NOW - 600)]
        st = teamlib.relay_status(self.ITEM, board, NOW)
        self.assertEqual(st["status"], "claimed")
        self.assertEqual(st["claimant"], "bai5")
        self.assertEqual(teamlib.relay_obligations([self.ITEM], board,
                                                     NOW), [])

    def test_relay_missing_claimed_at_and_updated_returns_to_pool(self):
        board = [row(id=11, owner="bai5", state="doing", ref="ops#10",
                     meta="relay=1", updated=0)]
        st = teamlib.relay_status(self.ITEM, board, NOW)
        self.assertEqual(st["status"], "returned_to_pool")
        obs = teamlib.relay_obligations([self.ITEM], board, NOW)
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0]["excluded"], ["bai5"])

    def test_relay_latest_active_claim_wins(self):
        board = [self.claim_row(NOW - policy.RELAY_TIMEOUT_SEC - 1,
                                owner="bai3"),
                 row(id=12, owner="bai5", state="doing", ref="ops#10",
                     meta=f"relay=1;relay_claimed_at={NOW - 60}",
                     updated=NOW - 60)]
        st = teamlib.relay_status(self.ITEM, board, NOW)
        self.assertEqual(st["status"], "claimed")
        self.assertEqual(st["claimant"], "bai5")


class LangFieldTest(unittest.TestCase):
    """ops#712：行 ref 所在仓带 REPO_LANG 标注时，team next
    呈现带机读字段 lang=<代码>；无标注仓不加。"""

    def test_sw_row_carries_lang_ja_other_repo_none(self):
        text = "\n".join(render.render_wake_brief(
            "bai2", rows=[row(ref="sw#1")], now=NOW))
        self.assertIn("ref=sw#1 lang=ja", text)
        text = "\n".join(render.render_wake_brief(
            "bai2", rows=[row(ref="ops#712")], now=NOW))
        self.assertIn("ref=ops#712", text)
        self.assertNotIn("lang=", text)

    def test_pool_obligation_board_ref_lang(self):
        pool = [{"kind": "work", "pool": True, "board_id": 42,
                 "board_ref": "sw#2",
                 "target": {"type": "board", "ref": "板行 42"},
                 "evidence": "sw 仓施工", "origin": "sw#2"}]
        text = "\n".join(render.render_wake_brief(
            "bai2", rows=[], pool=pool, now=NOW))
        self.assertIn("lang=ja", text)
        pool[0]["board_ref"] = "ops#712"
        pool[0]["origin"] = "ops#712"
        text = "\n".join(render.render_wake_brief(
            "bai2", rows=[], pool=pool, now=NOW))
        self.assertNotIn("lang=", text)

    def test_inbox_target_full_repo_ref_lang(self):
        # 派生义务 target ref 为 owner/全名形态，全名带点号
        inbox = [{"kind": "review",
                  "target": {"type": "pr",
                             "ref": "by940528-sudo/sw-2.5.1#3"},
                  "evidence": "待审", "origin": "sw#3"}]
        text = "\n".join(render.render_wake_brief(
            "bai2", rows=[], inbox=inbox, now=NOW))
        self.assertIn("lang=ja", text)

    def test_template_lang_rule_v5(self):
        root = os.path.join(os.path.dirname(__file__), "..", "..")
        with open(os.path.join(root, "team-next-body.md"),
                  encoding="utf-8") as f:
            body = f.read()
        self.assertTrue(body.startswith(
            "模板版本: team-next-template-v5"))
        for kw in ("语言标注通则", "lang=<代码>", "仓内产出",
                   "单子与板面不在此列", "单子\n恒落 muse-ops"):
            self.assertIn(kw, body)


if __name__ == "__main__":
    unittest.main()
