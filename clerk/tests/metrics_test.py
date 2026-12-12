#!/usr/bin/env python3
"""metrics 单测：纯函数夹具——三数、空轮、唤醒/派生延迟分开、unknown。
用法：python3 clerk/tests/metrics_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import metrics  # noqa: E402


def ev(rid, epoch, category, owner="bai1", state="ready", actor=None,
       blocked=()):
    return {"row_id": rid, "epoch": epoch, "category": category,
            "actor": actor, "from": None,
            "to": {"state": state, "owner": owner, "gen": 1,
                   "blocked_by": list(blocked)}}


class MetricsTest(unittest.TestCase):
    def test_bai0_share(self):
        events = [ev(1, 0, "done", owner="bai0", state="done",
                     actor="bai0"),
                  ev(2, 0, "done", state="done", actor="bai1"),
                  ev(3, 0, "claimed", owner="bai0", state="doing")]
        r = metrics.bai0_share(events)
        self.assertEqual(r["done_owner_bai0_pct"], 50.0)
        self.assertEqual(r["claimed_owner_bai0_pct"], 100.0)

    def test_stuck_and_recovery(self):
        events = [ev(1, 0, "claimed", state="doing"),
                  ev(1, 3600, "reaped"),
                  ev(1, 5400, "claimed", state="doing"),
                  ev(2, 0, "created", blocked=(1,)),
                  ev(2, 7200, "updated", blocked=())]
        s = metrics.stuck(events, until=7200)
        self.assertEqual(s["reaped_count"], 1)
        self.assertEqual(s["reaped_doing_duration"]["median_min"], 60.0)
        self.assertEqual(s["blocked_duration_closed"]["median_min"], 120.0)
        r = metrics.rotation_recovery(events)
        self.assertEqual(r["recovered"]["median_min"], 30.0)
        self.assertEqual(r["reaped_not_reclaimed"], 0)

    def test_empty_round_and_wake_latency(self):
        wakes = [(1000, "bai1"), (5000, "bai1")]
        events = [ev(1, 900, "created"),               # 义务 900
                  ev(2, 1100, "done", state="done", actor="bai1")]
        w = metrics.wake_stats(wakes, events)
        self.assertEqual(w["empty_rounds"], 1)         # 5000 后无板动作
        self.assertEqual(w["empty_round_pct"], 50.0)
        lat = metrics.wake_latency(events, wakes)
        self.assertEqual(
            lat["obligation_to_wake"]["median_min"], round(100 / 60, 2))

    def test_derivation_unknown_and_measured(self):
        self.assertEqual(metrics.derivation_latency(None)["status"],
                         "unknown")
        r = metrics.derivation_latency({"derivation_pairs": [
            {"event_epoch": 0, "derived_epoch": 600}]})
        self.assertEqual(r["event_to_row"]["median_min"], 10.0)

    def test_actor_and_definitions_pending(self):
        self.assertEqual(metrics.actor_of("team done #1 by bai2"), "bai2")
        self.assertEqual(metrics.actor_of("[clerk] add #2 (review)"),
                         "clerk")
        self.assertEqual(metrics.DEFINITIONS["status"], "pending_ruling")


if __name__ == "__main__":
    unittest.main()
