"""Guard tests (ops#864 items 1-2).

Run: python3 -m unittest gitmonitor.test_guard
Regression shape: 2026-12-22 a global 6h wake cooldown hid two
later, different faults; a fresh payload was misjudged age_min=-1;
the hook ran 0ms for ~50 minutes with no escalation.
"""
import json
import os
import tempfile
import unittest

from .guard import (
    REWAKE_SECONDS, check_heartbeat, check_payload, decide_wake,
    run_guard)

NOW = 1_800_000_000


class PerFaultSetCooldown(unittest.TestCase):
    def test_new_fault_set_wakes_immediately(self):
        wake, reason, _ = decide_wake(["publish_stale"], {}, NOW)
        self.assertTrue(wake)
        self.assertEqual(reason, "new_fault_set")

    def test_other_fault_set_not_suppressed_by_cooldown(self):
        # The 04:25 wake must not hide the 05:37 / 10:04 faults.
        _, _, state = decide_wake(["unit_missing"], {}, NOW)
        wake, reason, _ = decide_wake(
            ["publish_stale"], state, NOW + 3600)
        self.assertTrue(wake)
        self.assertEqual(reason, "new_fault_set")

    def test_same_set_cooldown_then_rewake_after_45min(self):
        _, _, state = decide_wake(["publish_stale"], {}, NOW)
        wake, reason, state = decide_wake(
            ["publish_stale"], state, NOW + 600)
        self.assertFalse(wake)
        self.assertEqual(reason, "cooldown_same_fault_set")
        wake, reason, _ = decide_wake(
            ["publish_stale"], state, NOW + REWAKE_SECONDS)
        self.assertTrue(wake)
        self.assertEqual(reason, "fault_set_persisted")

    def test_cleared_then_recurring_set_wakes_again(self):
        _, _, state = decide_wake(["publish_stale"], {}, NOW)
        wake, _, state = decide_wake([], state, NOW + 300)
        self.assertFalse(wake)
        self.assertEqual(state, {})
        wake, reason, _ = decide_wake(
            ["publish_stale"], state, NOW + 600)
        self.assertTrue(wake)
        self.assertEqual(reason, "new_fault_set")

    def test_set_change_is_new_set(self):
        _, _, state = decide_wake(["publish_stale"], {}, NOW)
        wake, _, _ = decide_wake(
            ["publish_stale", "payload_missing"], state, NOW + 60)
        self.assertTrue(wake)


class PayloadCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "payload.json")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, obj):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def test_fresh_payload_healthy_age_never_negative(self):
        self.write({"generated_at": NOW - 60})
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], [])
        self.assertEqual(r["age_min"], 1.0)

    def test_stale_payload_faults(self):
        self.write({"generated_at": NOW - 3600})
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], ["publish_stale"])
        self.assertEqual(r["age_min"], 60.0)

    def test_missing_payload_named_fault_no_sentinel(self):
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], ["payload_missing"])
        self.assertIsNone(r["age_min"])

    def test_future_payload_named_fault_no_negative_age(self):
        self.write({"generated_at": NOW + 3600})
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], ["payload_future"])
        self.assertIsNone(r["age_min"])

    def test_unparseable_and_missing_field(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{nope")
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["payload_unparseable"])
        self.write({"pools": {}})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["payload_no_generated_at"])


class HeartbeatAndRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.payload = os.path.join(d, "payload.json")
        self.state = os.path.join(d, "guard-state.json")
        self.wake = os.path.join(d, "guard-wake.json")
        self.beat = os.path.join(d, "guard-heartbeat.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_stale_heartbeat_is_waking_fault(self):
        with open(self.beat, "w", encoding="utf-8") as f:
            json.dump({"last_run": NOW - 3600}, f)
        r = check_heartbeat(self.beat, NOW)
        self.assertEqual(r["faults"], ["guard_stale"])
        missing = check_heartbeat(self.beat + ".no", NOW)
        self.assertEqual(missing["faults"],
                         ["guard_heartbeat_missing"])
        self.assertIsNone(missing["age_min"])

    def test_run_guard_writes_heartbeat_and_wake_file(self):
        with open(self.payload, "w", encoding="utf-8") as f:
            json.dump({"generated_at": NOW - 3600}, f)
        r = run_guard(payload_path=self.payload,
                      heartbeat_path=self.beat,
                      state_path=self.state, wake_path=self.wake,
                      now=NOW)
        self.assertTrue(r["wake"])
        with open(self.beat, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["last_run"], NOW)
        with open(self.wake, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["faults"],
                             ["publish_stale"])
        # Same set inside cooldown: no second wake.
        r2 = run_guard(payload_path=self.payload,
                       heartbeat_path=self.beat,
                       state_path=self.state, wake_path=self.wake,
                       now=NOW + 300)
        self.assertFalse(r2["wake"])
        self.assertEqual(r2["reason"], "cooldown_same_fault_set")

    def test_heartbeat_check_does_not_refresh_heartbeat(self):
        r = run_guard(heartbeat_path=self.beat,
                      state_path=self.state, wake_path=self.wake,
                      now=NOW, write_heartbeat=False)
        self.assertTrue(r["wake"])
        self.assertEqual(r["faults"], ["guard_heartbeat_missing"])
        self.assertFalse(os.path.exists(self.beat))


if __name__ == "__main__":
    unittest.main()
