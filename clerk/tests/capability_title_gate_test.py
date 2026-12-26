#!/usr/bin/env python3
"""能力限定认领标题一致性单测（板行 10631，归因
missing_derivation）：裸标题硬拒判据、带 slug 放行、引号段
描述性提及放行、坏 slug 照报、add 入口组合硬拒、巡查
title_gate_mismatch 检出存量、suspected 词表命中。
用法：python3 clerk/tests/capability_title_gate_test.py [-v]"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import boardactivity  # noqa: E402
import poolqueue  # noqa: E402
import teamgraph  # noqa: E402

T = 1798260000
TITLE_10310 = ("[SW2.5][F21] 実機確認承接（ログイン済みブラウザ/"
               "実機を持つ者のみ claim）：dev 幅390px前後で"
               "パンくずスクショ＋開始知らせタップ遷移確認")


def row(**kw):
    r = {"id": 10310, "owner": "pool", "state": "ready",
         "blocked_by": [], "lease_until": 0, "gen": 1,
         "ref": "ops#1032", "title": TITLE_10310, "updated": T,
         "kind": "check", "src": "", "due": 0, "holder": "",
         "meta": "", "branch": "", "next": "", "wo": ""}
    r.update(kw)
    return r


class CapabilityTitleGateTest(unittest.TestCase):
    def test_bare_title_rejected(self):
        errs = boardactivity.capability_title_gate_errors(
            TITLE_10310, "")
        self.assertEqual(len(errs), 1)
        self.assertIn("--capability", errs[0])
        self.assertIn("correct-meta", errs[0])

    def test_slug_passes_bad_slug_rejected(self):
        self.assertEqual(
            boardactivity.capability_title_gate_errors(
                TITLE_10310, "capability=live-browser"), [])
        self.assertEqual(len(
            boardactivity.capability_title_gate_errors(
                TITLE_10310, "capability=Live Browser")), 1)
        # 多 slug 全持合法值放行，任一分量坏整值作废照报
        self.assertEqual(
            boardactivity.capability_title_gate_errors(
                TITLE_10310,
                "capability=supabase-mcp-deploy,dev-login"), [])
        self.assertEqual(len(
            boardactivity.capability_title_gate_errors(
                TITLE_10310, "capability=live-browser,Bad")), 1)

    def test_quoted_mention_passes(self):
        self.assertEqual(
            boardactivity.capability_title_gate_errors(
                "归因：标题「を持つ者のみ claim」裸声明检出", ""), [])

    def test_chinese_forms(self):
        for title in ("只有登录态持有者才能认领：实机截图",
                      "仅限实机持有者认领：开始通知确认"):
            self.assertEqual(len(
                boardactivity.capability_title_gate_errors(
                    title, "")), 1, title)

    def test_plain_title_passes(self):
        self.assertEqual(
            boardactivity.capability_title_gate_errors(
                "[SW2.5] 実機確認：パンくずスクショ", ""), [])

    def test_add_entry_hard_rejects(self):
        r = row()
        with self.assertRaises(Exception) as cm:
            boardactivity.add_row_warnings(
                [r], r, r["title"], [], "check", (), ValueError)
        self.assertIn("--capability", str(cm.exception))

    def test_patrol_detects_stock_row(self):
        rows = [row()]
        index = teamgraph.build_index(rows, archived_ids=())
        findings = teamgraph.board_findings(
            index, rows, {}, T + 7200)
        cats = [f["category"] for f in findings
                if f.get("row_id") == 10310]
        self.assertIn("title_gate_mismatch", cats)

    def test_suspected_words(self):
        self.assertTrue(poolqueue.capability_suspected(row()))


if __name__ == "__main__":
    unittest.main()
