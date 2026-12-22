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
    REWAKE_SECONDS, check_heartbeat, check_payload, consume_wake,
    decide_wake, run_guard)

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
        self.write({"generated_at": NOW - 60,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "a" * 40}})
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], [])
        self.assertEqual(r["age_min"], 1.0)

    def test_stale_payload_faults(self):
        self.write({"generated_at": NOW - 3600,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "a" * 40}})
        r = check_payload(self.path, NOW)
        self.assertEqual(r["faults"], ["publish_stale"])
        self.assertEqual(r["age_min"], 60.0)

    def test_stale_or_unknown_collector_code_faults(self):
        self.write({"generated_at": NOW - 60,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "b" * 40}})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["collector_code_stale"])
        self.write({"generated_at": NOW - 60})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["collector_code_unknown"])

    def test_code_stale_verdict_governs_over_sha(self):
        # ops#908: clerk data commits make head lag origin_main
        # in steady state; code_stale=False is healthy, True
        # faults even with equal shas (dirty working tree), and
        # a legacy payload without the verdict keeps the sha
        # comparison (covered above).
        self.write({"generated_at": NOW - 60,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "b" * 40,
                                       "code_stale": False}})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         [])
        self.write({"generated_at": NOW - 60,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "a" * 40,
                                       "code_stale": True}})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["collector_code_stale"])
        self.write({"generated_at": NOW - 60,
                    "collector_code": {"head": "a" * 40,
                                       "origin_main": "b" * 40,
                                       "code_stale": None}})
        self.assertEqual(check_payload(self.path, NOW)["faults"],
                         ["collector_code_stale"])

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
            json.dump({"generated_at": NOW - 3600, "collector_code": {"head": "a" * 40, "origin_main": "a" * 40}}, f)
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




class WakeProtocol(unittest.TestCase):
    """guard-wake.json consume/clear/merge protocol (ops#864
    review): no stale residue, no repeat wake in cooldown, timer
    and heartbeat writers never swallow each other."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.payload = os.path.join(d, "payload.json")
        self.state = os.path.join(d, "guard-state.json")
        self.hook_state = os.path.join(d, "guard-hook-state.json")
        self.wake = os.path.join(d, "guard-wake.json")
        self.beat = os.path.join(d, "guard-heartbeat.json")

    def tearDown(self):
        self.tmp.cleanup()

    def write_payload(self, generated_at):
        with open(self.payload, "w", encoding="utf-8") as f:
            json.dump({"generated_at": generated_at, "collector_code": {"head": "a" * 40, "origin_main": "a" * 40}}, f)

    def payload_round(self, now):
        return run_guard(payload_path=self.payload,
                         heartbeat_path=self.beat,
                         state_path=self.state, wake_path=self.wake,
                         now=now)

    def heartbeat_round(self, now):
        return run_guard(heartbeat_path=self.beat,
                         state_path=self.hook_state,
                         wake_path=self.wake, now=now,
                         write_heartbeat=False)

    def wake_file(self):
        with open(self.wake, encoding="utf-8") as f:
            return json.load(f)

    def test_healthy_clears_wake_no_residue(self):
        self.write_payload(NOW - 3600)
        self.assertTrue(self.payload_round(NOW)["wake"])
        self.assertTrue(os.path.exists(self.wake))
        self.write_payload(NOW + 300)
        r = self.payload_round(NOW + 300)
        self.assertEqual(r["reason"], "healthy")
        self.assertFalse(os.path.exists(self.wake))
        self.assertEqual(consume_wake(self.wake), [])

    def test_cooldown_no_repeat_wake_consumed_or_not(self):
        self.write_payload(NOW - 3600)
        first = self.payload_round(NOW)
        self.assertTrue(first["wake"])
        # Unconsumed: cooldown round leaves the same wake readable,
        # it does not mint a second one.
        r = self.payload_round(NOW + 300)
        self.assertFalse(r["wake"])
        self.assertEqual(self.wake_file()["at"], NOW)
        entries = consume_wake(self.wake)
        self.assertEqual([e["wake_id"] for e in entries],
                         [first["wake_id"]])
        self.assertFalse(os.path.exists(self.wake))
        # Consumed: cooldown round must not recreate it.
        r = self.payload_round(NOW + 600)
        self.assertFalse(r["wake"])
        self.assertFalse(os.path.exists(self.wake))
        self.assertEqual(consume_wake(self.wake), [])

    def test_payload_and_heartbeat_wakes_do_not_swallow(self):
        self.write_payload(NOW - 3600)
        self.assertTrue(self.payload_round(NOW)["wake"])
        # Heartbeat written by the payload round is fresh; age it
        # out so the hook side wakes on its own fault set.
        with open(self.beat, "w", encoding="utf-8") as f:
            json.dump({"last_run": NOW - 3600}, f)
        r = self.heartbeat_round(NOW + 60)
        self.assertTrue(r["wake"])
        data = self.wake_file()
        self.assertEqual(data["faults"],
                         ["guard_stale", "publish_stale"])
        self.assertEqual(
            sorted(e["source"] for e in data["wakes"]),
            ["heartbeat", "payload"])
        # Payload recovers: only its entry clears, heartbeat wake
        # survives for the hook to consume.
        self.write_payload(NOW + 120)
        self.payload_round(NOW + 120)
        data = self.wake_file()
        self.assertEqual([e["source"] for e in data["wakes"]],
                         ["heartbeat"])
        entries = consume_wake(self.wake)
        self.assertEqual([e["faults"] for e in entries],
                         [["guard_stale"]])
        self.assertEqual(consume_wake(self.wake), [])

    def test_main_consume_wake_and_volatile_config_refused(self):
        from .guard import main
        self.write_payload(NOW - 3600)
        self.payload_round(NOW)
        self.assertEqual(
            main(["--wake-file", self.wake, "--consume-wake"]), 3)
        self.assertEqual(
            main(["--wake-file", self.wake, "--consume-wake"]), 0)
        cfg = os.path.join(self.tmp.name, "config.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"data_dir": "/var/lib/gitmonitor",
                       "out_path": "/var/lib/gitmonitor/p.json",
                       "clone": "/var/lib/muse-pings"}, f)
        self.assertEqual(main(["--config", cfg]), 1)

if __name__ == "__main__":
    unittest.main()
