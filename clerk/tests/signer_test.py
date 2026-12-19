#!/usr/bin/env python3
"""文员署名/成员识别形状测试（2026-12-11 查询面实施附带发现）。

署名正则原写死 bai[0-6]，bai7/bai8 的 [代号] 署名在命令解析层认不出。
口径：代号形状＝teamlib.MEMBER_SHAPE（bai+数字，不写死编号段），
成员资格另由 derive_members 现算集验（不在本文件范围）。
覆盖：parse_signer、find_command 的署名前缀剥离、parse_blocked 的
代号对象——三处新代号（bai7/bai8/bai10）通过、旧代号不回归、
无数字/非代号形状不误认。

用法：python3 clerk/tests/signer_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import reconciler as clerk_mod  # noqa: E402
import teamlib  # noqa: E402


class SignerShapeTest(unittest.TestCase):
    def test_shape_constant_is_open_ended(self):
        # 形状口径唯一正本在 teamlib，clerk 三处正则都引用它。
        self.assertEqual(teamlib.MEMBER_SHAPE, r"bai\d+")
        for rx in (clerk_mod.SIGNER_RE, clerk_mod._SIGNER_PREFIX_RE,
                   clerk_mod.BLOCKED_OBJ_RE):
            self.assertNotIn("[0-6]", rx.pattern)

    def test_parse_signer_old_members_no_regression(self):
        for n in range(0, 7):
            body = f"[bai{n} 一审·通过]\n/verdict approve 理由充分"
            self.assertEqual(clerk_mod.parse_signer(body), f"bai{n}")

    def test_parse_signer_new_members(self):
        self.assertEqual(clerk_mod.parse_signer("[bai7 一审·打回]\n正文"), "bai7")
        self.assertEqual(clerk_mod.parse_signer("[bai8]\n正文"), "bai8")
        self.assertEqual(clerk_mod.parse_signer("[bai10 审查]\n正文"), "bai10")

    def test_parse_signer_rejects_non_shapes(self):
        self.assertIsNone(clerk_mod.parse_signer("无署名正文"))
        self.assertIsNone(clerk_mod.parse_signer("[bai] 正文"))
        self.assertIsNone(clerk_mod.parse_signer("[baix] 正文"))
        self.assertIsNone(clerk_mod.parse_signer("[bai7x] 正文"))

    def test_find_command_strips_new_signer_prefix(self):
        body = "[bai7] /verdict approve 理由充分"
        self.assertEqual(clerk_mod.find_command(body, "/verdict"),
                         "approve 理由充分")
        body = "[bai8 一审·通过]\n/verdict approve 理由充分"
        self.assertEqual(clerk_mod.find_command(body, "/verdict"),
                         "approve 理由充分")
        # 旧代号不回归
        body = "[bai3] /verdict changes 理由充分"
        self.assertEqual(clerk_mod.find_command(body, "/verdict"),
                         "changes 理由充分")

    def test_parse_blocked_accepts_new_member_objects(self):
        r = clerk_mod.parse_blocked("[bai2] /blocked @bai7 ｜ 等他交件后催办")
        self.assertEqual(r, {"object": "bai7", "action": "等他交件后催办"})
        r = clerk_mod.parse_blocked("/blocked bai8 ｜ 到期点名")
        self.assertEqual(r["object"], "bai8")
        # 旧代号与单号对象不回归
        r = clerk_mod.parse_blocked("/blocked @bai0 ｜ 到期点名")
        self.assertEqual(r["object"], "bai0")
        r = clerk_mod.parse_blocked("/blocked #123 ｜ 到期点名")
        self.assertEqual(r["object"], "#123")
        # 非代号非单号的对象仍不认
        self.assertIsNone(clerk_mod.parse_blocked("/blocked baix ｜ 到期点名"))


if __name__ == "__main__":
    unittest.main()
