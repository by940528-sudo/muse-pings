"""meter.py 测试：python3 tests/test_meter.py 直接跑，零第三方依赖。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import meter
from meter import MeterError

T0 = 1_700_000_000
R = T0 + 3600          # 窗 [T0, R)
LIMIT = 5000

REG = {
    "member:bai3": {"account": "acct", "kind": "member"},
    "member:bai5": {"account": "acct", "kind": "member"},
    "clerk-pat": {"account": "acct", "kind": "clerk"},
    "tssl-org": {"account": "acct", "kind": "org"},
}


def reading(counter, used, reset_at=R, read_at=T0 + 100, via=None):
    return meter.stamp_reading(
        "acct", counter,
        {"used": used, "limit": LIMIT, "reset_at": reset_at},
        read_at, via=via)


def call(credential, count, reset_at=R, actor="bai3", category="issues",
         **kw):
    d = {"credential": credential, "actor": actor, "category": category,
         "count": count, "reset_at": reset_at}
    d.update(kw)
    return d


def only_window(summary):
    wins = summary["accounts"]["acct"]["windows"]
    assert len(wins) == 1, wins
    return wins[0]


class DoubleCountTest(unittest.TestCase):
    """同账号双凭据/双通道读同一个计数器：同一笔钱，永不叠加。"""

    def test_same_counter_two_channels_not_added(self):
        s = meter.summarize(
            [reading("A", 1200, via="member:bai3"),
             reading("A", 1200, via="clerk-pat")], [], REG)
        self.assertEqual(only_window(s)["total"], 1200)

    def test_dual_counter_takes_max(self):
        s = meter.summarize(
            [reading("A", 1200), reading("B", 1500)], [], REG)
        w = only_window(s)
        self.assertEqual(w["total"], 1500)
        self.assertEqual(w["counters"], ["A", "B"])

    def test_total_never_from_stamps(self):
        # 归因戳之和超过读数也不影响总量（残差转负走作废，不是改总量）
        s = meter.summarize([reading("A", 100)],
                            [call("member:bai3", 60),
                             call("clerk-pat", 60, actor="clerk")], REG)
        self.assertEqual(s["accounts"]["acct"]["windows"], [])
        self.assertEqual(s["voided"][0]["total"], 100)


class ResidualTest(unittest.TestCase):
    def test_residual_is_total_minus_attributed(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [call("member:bai3", 300),
             call("member:bai5", 100, actor="bai5", category="search")],
            REG)
        w = only_window(s)
        self.assertEqual(w["attributed"], 400)
        self.assertEqual(w["unattributed"], 600)
        self.assertEqual(w["by_credential"],
                         {"member:bai3": 300, "member:bai5": 100})
        self.assertEqual(w["by_category"], {"issues": 300, "search": 100})

    def test_negative_residual_voids_window(self):
        s = meter.summarize(
            [reading("A", 100),
             reading("A", 900, reset_at=R + 3600, read_at=R + 100)],
            [call("member:bai3", 150)], REG)
        wins = s["accounts"]["acct"]["windows"]
        self.assertEqual([w["reset_at"] for w in wins], [R + 3600])
        self.assertEqual(len(s["voided"]), 1)
        self.assertEqual(s["voided"][0]["unattributed"], -50)
        self.assertEqual(len(s["warnings"]), 1)

    def test_negative_residual_not_clamped(self):
        s = meter.summarize([reading("A", 100)],
                            [call("member:bai3", 101)], REG)
        self.assertEqual(s["voided"][0]["unattributed"], -1)


class IdentityTest(unittest.TestCase):
    """计数器身份在读取时记录：只认通道参数，不认载荷自称。"""

    def test_identity_from_channel_not_payload(self):
        def source(counter):
            # 载荷里谎称自己是 B，身份仍以通道参数为准
            return {"used": 10, "limit": LIMIT, "reset_at": R,
                    "counter": "B", "account": "other"}
        rs = meter.read_counters(source, "acct", T0 + 5, via="clerk-pat")
        self.assertEqual([r["counter"] for r in rs], ["A", "B"])
        self.assertTrue(all(r["account"] == "acct" for r in rs))
        self.assertTrue(all(r["read_at"] == T0 + 5 for r in rs))
        self.assertTrue(all(r["via"] == "clerk-pat" for r in rs))

    def test_missing_counter_skipped(self):
        def source(counter):
            if counter == "B":
                return None
            return {"used": 10, "limit": LIMIT, "reset_at": R}
        rs = meter.read_counters(source, "acct", T0)
        self.assertEqual([r["counter"] for r in rs], ["A"])

    def test_broken_counter_skipped(self):
        def source(counter):
            if counter == "B":
                raise RuntimeError("boom")
            return {"used": 10, "limit": LIMIT, "reset_at": R}
        rs = meter.read_counters(source, "acct", T0)
        self.assertEqual([r["counter"] for r in rs], ["A"])

    def test_stamp_rejects_bad_raw(self):
        with self.assertRaises(MeterError):
            meter.stamp_reading("acct", "A", {"used": -1, "limit": LIMIT,
                                              "reset_at": R}, T0)
        with self.assertRaises(MeterError):
            meter.stamp_reading("acct", "A", {"used": 1, "reset_at": R}, T0)
        with self.assertRaises(MeterError):
            meter.stamp_reading("acct", "C",
                                {"used": 1, "limit": LIMIT, "reset_at": R},
                                T0)


class OrgTest(unittest.TestCase):
    """组织通道退出归因：不进任何归因维度，消耗只体现在残差里。"""

    def test_org_not_attributed(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [call("member:bai3", 300),
             call("tssl-org", 200, actor="org-bot")], REG)
        w = only_window(s)
        self.assertEqual(w["by_credential"], {"member:bai3": 300})
        self.assertEqual(w["by_actor"], {"bai3": 300})
        self.assertEqual(w["attributed"], 300)
        self.assertEqual(w["unattributed"], 700)
        self.assertEqual(w["org_excluded"], 200)


class QuarantineTest(unittest.TestCase):
    def test_unregistered_credential_quarantined(self):
        s = meter.summarize([reading("A", 1000)],
                            [call("mystery-pat", 50)], REG)
        self.assertEqual(only_window(s)["attributed"], 0)
        self.assertEqual(len(s["quarantine"]), 1)
        self.assertEqual(s["quarantine"][0]["reason"], "unregistered")

    def test_stamp_outside_known_windows_quarantined(self):
        s = meter.summarize([reading("A", 1000)],
                            [call("member:bai3", 50, reset_at=R + 7200)],
                            REG)
        self.assertEqual(only_window(s)["attributed"], 0)
        self.assertEqual(s["quarantine"][0]["reason"], "no_window")

    def test_reset_skew_seconds_same_window(self):
        # 账本段 reset（响应头）与读数窗 reset（/rate_limit 体）
        # 差 1-2 秒是同一窗，归因不进隔离；差一小时仍隔离。
        s = meter.summarize(
            [reading("A", 1000)],
            [call("member:bai3", 50, reset_at=R - 1),
             call("member:bai3", 30, reset_at=R + 2)], REG)
        self.assertEqual(only_window(s)["attributed"], 80)
        self.assertEqual(s["quarantine"], [])

    def test_duplicate_call_id_counted_once(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [call("member:bai3", 50, id="x1"),
             call("member:bai3", 50, id="x1")], REG)
        self.assertEqual(only_window(s)["attributed"], 50)


class GateViewTest(unittest.TestCase):
    def test_picks_binding_counter_and_window_fields(self):
        s = meter.summarize(
            [reading("A", 1000, read_at=T0 + 1800),
             reading("B", 2500, read_at=T0 + 1800)], [], REG)
        cur = meter.gate_view(s)["acct"]
        self.assertEqual(cur["counter"], "B")
        self.assertEqual(cur["used_pct"], 0.5)
        self.assertEqual(cur["remaining"], 2500)
        self.assertEqual(cur["window_start"], T0)
        self.assertEqual(cur["reset_at"], R)
        self.assertAlmostEqual(cur["t"], 0.5)


class PanelPayloadTest(unittest.TestCase):
    def test_series_24h_and_shared_current(self):
        now = T0 + 1800
        s = meter.summarize(
            [reading("A", 1000),
             reading("A", 800, reset_at=R - 90000,
                     read_at=R - 90000 - 100)],
            [call("member:bai3", 300)], REG)
        p = meter.panel_payload(s, now)
        wins = p["accounts"]["acct"]["windows"]
        self.assertEqual([w["reset_at"] for w in wins], [R])
        self.assertEqual(p["accounts"]["acct"]["current"]["used"], 1000)
        self.assertEqual(p["voided_count"], 0)

    def test_voided_window_not_in_series_but_signalled(self):
        s = meter.summarize([reading("A", 100)],
                            [call("member:bai3", 150)], REG)
        p = meter.panel_payload(s, T0 + 1800)
        self.assertEqual(p["accounts"]["acct"]["windows"], [])
        self.assertEqual(p["voided_count"], 1)
        # 诊断不进 payload 刷用户，只留计数（后端聚合另走）
        self.assertNotIn("warnings", p)



class FailFastTest(unittest.TestCase):
    """隔离/org 披露、多窗歧义、重复 id 异载荷、窗外读数不钳。"""

    def test_quarantine_and_org_disclosed_in_warnings_and_panel(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [call("mystery-pat", 50),
             call("tssl-org", 200, actor="org-bot")], REG)
        self.assertTrue(any("隔离调用 unregistered" in w
                            for w in s["warnings"]))
        self.assertTrue(any("org_excluded=200" in w
                            for w in s["warnings"]))
        p = meter.panel_payload(s, T0 + 1800)
        self.assertEqual(p["quarantine_count"], 1)
        self.assertNotIn("quarantine", p)
        self.assertNotIn("warnings", p)
        self.assertEqual(p["accounts"]["acct"]["org_excluded"], 200)

    def test_ambiguous_near_windows_quarantined(self):
        # 两个窗 reset 只差 4 秒，调用 reset 落在两者 ±5 内：歧义隔离。
        s = meter.summarize(
            [reading("A", 1000),
             reading("B", 1000, reset_at=R + 4, read_at=T0 + 100)],
            [call("member:bai3", 50, reset_at=R + 2)], REG)
        self.assertEqual(s["quarantine"][0]["reason"],
                         "ambiguous_window")
        self.assertTrue(all(w["attributed"] == 0
                            for w in s["accounts"]["acct"]["windows"]))

    def test_duplicate_id_different_payload_quarantined(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [call("member:bai3", 50, id="x1"),
             call("member:bai3", 999, id="x1")], REG)
        self.assertEqual(only_window(s)["attributed"], 50)
        self.assertEqual(s["quarantine"][0]["reason"],
                         "duplicate_id_conflict")
        self.assertTrue(any("duplicate_id_conflict" in w
                            for w in s["warnings"]))

    def test_reading_outside_window_quarantined_not_clamped(self):
        # read_at 在窗开始之前：隔离披露，不进总量/current，t 不钳。
        s = meter.summarize(
            [reading("A", 1000, read_at=T0 - 10),
             reading("B", 500, read_at=T0 + 1800)], [], REG)
        self.assertEqual(only_window(s)["total"], 500)
        self.assertEqual(s["quarantined_readings"][0]["reason"],
                         "reading_outside_window")
        self.assertTrue(any("reading_outside_window" in w
                            for w in s["warnings"]))
        cur = meter.gate_view(s)["acct"]
        self.assertEqual((cur["counter"], cur["t"]), ("B", 0.5))
        p = meter.panel_payload(s, T0 + 1800)
        self.assertNotIn("quarantined_readings", p)

    def test_malformed_call_quarantined_rest_still_counts(self):
        s = meter.summarize(
            [reading("A", 1000)],
            [{"credential": "member:bai3", "count": -1},
             call("member:bai3", 50)], REG)
        self.assertEqual(only_window(s)["attributed"], 50)
        self.assertEqual(s["quarantine"][0]["reason"], "malformed_call")


if __name__ == "__main__":
    unittest.main()
