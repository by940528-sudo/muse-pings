"""Aggregation + publish gate tests (by940528-sudo/muse-ops#810).

Synthetic fixtures shaped like the collector's store. Run:
python3 -m unittest gitmonitor.test_aggregate
Covers DESIGN.md sections 2/4/6/7 and the decide-row-6709 rulings:
k>=2 whole missing windows publish, unknown categories refuse,
violations never replace the live payload. Curve shape follows the
ops#887 ruling (2026-12-22): one joined segment per window,
completed windows extended flat to reset_at.
"""
import json
import os
import tempfile
import unittest

from .aggregate import build_payload, build_windows, gate, publish
from .collector import Store
from .model import AttributionStamp, Reading

RESET = 1_800_000_000


def reading(at_offset, used, pool="members", reset_at=RESET):
    return Reading(pool=pool, observed_at=reset_at + at_offset,
                   reset_at=reset_at, limit=5000,
                   remaining=5000 - used, used=used, run_id="t")


def stamp(at_offset, actor="bai1", category="repo_read", count=1,
          pool="members", reset_at=RESET, segment_reset=None):
    # Real stamps carry the segment reset of the counter they hit;
    # segment_reset=0 builds a legacy stamp without one.
    return AttributionStamp(
        ts=reset_at + at_offset, pool=pool, actor=actor,
        category=category, count=count,
        segment_reset=reset_at if segment_reset is None
        else segment_reset)


def seed_store(data_dir, readings, stamps):
    store = Store(data_dir)
    for r in readings:
        store.append_reading(r)
    for s in stamps:
        store.append_stamp(s)
    return store


def good_readings(pool="members", reset_at=RESET):
    return [reading(-3000, 10, pool, reset_at),
            reading(-1800, 40, pool, reset_at),
            reading(-60, 55, pool, reset_at)]


def good_stamps(pool="members", reset_at=RESET):
    return [stamp(-2900, count=20, pool=pool, reset_at=reset_at),
            stamp(-1000, actor="bai2", category="repo_write", count=15,
                  pool=pool, reset_at=reset_at)]


class Aggregation(unittest.TestCase):
    def test_dual_counter_stamps_join_own_window(self):
        # B-counter stamps flushed inside the A window
        # must not land in it; each counter's attribution is
        # judged against its own total.
        readings = [reading(-60, 590, "clerk", RESET),
                    reading(-60, 1500, "clerk", RESET + 935)]
        stamps = [
            AttributionStamp(ts=RESET - 100, pool="clerk",
                             actor="world", category="repo_read",
                             count=237, segment_reset=RESET - 1),
            AttributionStamp(ts=RESET - 100, pool="clerk",
                             actor="world",
                             category="issues_pulls_read",
                             count=1233, segment_reset=RESET + 935),
        ]
        windows, violations = build_windows(readings, stamps)
        self.assertEqual(violations, [])
        by_reset = {w.reset_at: w for w in windows["account"]}
        self.assertEqual(by_reset[RESET].unattributed, 590 - 237)
        self.assertEqual(by_reset[RESET + 935].unattributed,
                         1500 - 1233)
        self.assertEqual(gate(windows), [])

    def test_legacy_stamp_in_counter_overlap_not_assigned(self):
        # No segment reset + ts inside both counter windows:
        # guessing a window fabricates attribution (the merged
        # over-total residue). The stamp enters no window and
        # surfaces as a violation; closed windows grade warning.
        readings = [reading(-60, 590, "clerk", RESET),
                    reading(-60, 1500, "clerk", RESET + 935)]
        stamps = [AttributionStamp(
            ts=RESET - 100, pool="clerk", actor="world",
            category="issues_pulls_read", count=1233)]
        windows, violations = build_windows(
            readings, stamps, now=RESET + 7200)
        self.assertEqual([v.code for v in violations],
                         ["stamp_counter_ambiguous"])
        self.assertEqual(violations[0].severity, "warning")
        for w in windows["account"]:
            self.assertEqual(w.by_actor, {})
            self.assertEqual(w.unattributed, w.total)
        # Still-open overlap grades error, never silent.
        _, violations = build_windows(
            readings, stamps, now=RESET - 50)
        self.assertEqual(violations[0].severity, "error")

    def test_legacy_stamp_single_known_grid_not_assigned(self):
        # Historical shape: only one counter grid has readings
        # (the second counter was not probed yet), so ts falls in
        # exactly one KNOWN window -- but the other counter's
        # window still covered that instant, and its calls are in
        # the legacy stamp batch. Single-candidate assignment is
        # how second-counter calls landed in the first counter's
        # window and merged attribution exceeded the shared
        # total; the stamp enters no window instead.
        legacy = [stamp(-2900, count=20, segment_reset=0),
                  stamp(-1000, actor="bai2",
                        category="repo_write", count=15,
                        segment_reset=0)]
        windows, violations = build_windows(
            good_readings(), legacy, now=RESET + 7200)
        # Aggregated per (pool, severity): one violation
        # carrying the full excluded count, not one per stamp.
        self.assertEqual([v.code for v in violations],
                         ["stamp_counter_ambiguous"])
        self.assertEqual(violations[0].severity, "warning")
        self.assertIn("count=35", violations[0].detail)
        w = windows["account"][0]
        self.assertEqual(w.by_actor, {})
        self.assertEqual(w.unattributed, w.total)
        # No round clock: stays error, never silently assigned.
        _, violations = build_windows(good_readings(), legacy)
        self.assertTrue(all(v.severity == "error"
                            for v in violations))

    def test_account_over_total_gate_grading(self):
        # Each source alone under the sampled total, summed
        # attribution over the one account total: the account
        # gate sees it once. Open window grades error; the same
        # window closed grades historical warning (ops#913).
        readings = [reading(-60, 100, "members"),
                    reading(-60, 100, "clerk")]
        stamps = [stamp(-100, count=60, pool="members",
                        reset_at=RESET),
                  stamp(-100, actor="world", count=60,
                        pool="clerk", reset_at=RESET)]
        windows, violations = build_windows(readings, stamps)
        self.assertEqual(violations, [])
        self.assertEqual(len(windows["account"]), 1)
        over = [v for v in gate(windows, now=RESET - 50)
                if v.code == "attribution_over_total"]
        self.assertTrue(over)
        self.assertTrue(all(v.pool == "account" for v in over))
        self.assertTrue(all(v.severity == "error" for v in over))
        over = [v for v in gate(windows, now=RESET + 1)
                if v.code in ("attribution_over_total",
                              "unattributed_negative")]
        self.assertTrue(over)
        self.assertTrue(all(v.severity == "warning" for v in over))

    def test_window_aggregation_single_derivation(self):
        windows, violations = build_windows(
            good_readings(), good_stamps())
        self.assertEqual(violations, [])
        self.assertEqual(gate(windows), [])
        w = windows["account"][0]
        self.assertEqual(w.total, 55)  # max used, attribution aside
        self.assertEqual(w.by_actor, {"bai1": 20, "bai2": 15})
        self.assertEqual(w.by_category,
                         {"repo_read": 20, "repo_write": 15})
        self.assertEqual(w.unattributed, 20)  # residual, not clamped
        self.assertEqual(set(windows), {"account"})
        # Reserved org (decide row 6915) is absent, not an empty pool.
        self.assertNotIn("org", windows)

    def test_same_reset_sources_one_account_window(self):
        # Same reset across sources is one counter (ops#913):
        # ONE window, total recorded once (max sampled 100, not
        # 100 per source and not 200), attribution sums across
        # sources, one unattributed residual.
        readings = [reading(-60, 90, "members"),
                    reading(-30, 100, "clerk")]
        windows, violations = build_windows(
            readings,
            good_stamps("members") + good_stamps("clerk"))
        self.assertEqual(violations, [])
        self.assertEqual(gate(windows), [])
        self.assertEqual(set(windows), {"account"})
        self.assertEqual(len(windows["account"]), 1)
        w = windows["account"][0]
        self.assertEqual(w.total, 100)
        self.assertEqual(sum(w.by_actor.values()), 70)
        self.assertEqual(w.unattributed, 30)
        payload = build_payload(windows, generated_at=RESET + 100)
        totals = [x["total"] for pool in payload["pools"].values()
                  for x in pool["windows"]]
        self.assertEqual(totals, [100])  # once, never double

    def test_cross_source_stamp_joins_sampled_window(self):
        # A clerk-bound stamp whose reset window only members
        # sampled (and vice versa) lands in the one account
        # window instead of orphaning into unattributed.
        readings = [reading(-60, 100, "members")]
        stamps = [stamp(-100, actor="world", count=40,
                        pool="clerk", reset_at=RESET)]
        windows, violations = build_windows(readings, stamps)
        self.assertEqual(violations, [])
        w = windows["account"][0]
        self.assertEqual(w.by_actor, {"world": 40})
        self.assertEqual(w.unattributed, 60)

    def test_reserved_org_data_refused_no_double_total(self):
        # Same-bucket org readings/stamps (decide row 6915) must not
        # publish as a second copy of the members total.
        windows, violations = build_windows(
            good_readings("members") + good_readings("org"),
            good_stamps("members") + good_stamps("org"))
        self.assertEqual([v.code for v in violations],
                         ["unknown_pool"] * 5)
        self.assertTrue(gate(windows, violations))
        self.assertNotIn("org", windows)
        payload = build_payload(windows, generated_at=RESET + 100)
        self.assertEqual(set(payload["pools"]), {"account"})
        totals = [w["total"] for pool in payload["pools"].values()
                  for w in pool["windows"]]
        self.assertEqual(totals, [55])  # counted once, never twice

    def test_stamp_outside_known_window_refused_not_dropped(self):
        windows, violations = build_windows(
            good_readings(),
            good_stamps() + [stamp(100, reset_at=RESET,
                                   segment_reset=RESET + 3600)])
        self.assertEqual([v.code for v in violations],
                         ["stamp_outside_window"])
        self.assertTrue(gate(windows, violations))

    def test_historical_orphan_stamp_grades_warning(self):
        # ops#908: an orphan whose window closed long ago can
        # never join a live-sampled window; it stays disclosed
        # as a warning instead of failing every round forever.
        # The same orphan while its window may still appear, and
        # with no round clock, stays error.
        orphan = stamp(100, reset_at=RESET,
                       segment_reset=RESET + 3600)  # absent window
        _, v = build_windows(good_readings(),
                             good_stamps() + [orphan],
                             now=RESET + 7200)
        self.assertEqual([(x.code, x.severity) for x in v],
                         [("stamp_outside_window", "warning")])
        _, v = build_windows(good_readings(),
                             good_stamps() + [orphan],
                             now=RESET + 200)
        self.assertEqual([(x.code, x.severity) for x in v],
                         [("stamp_outside_window", "error")])
        _, v = build_windows(good_readings(),
                             good_stamps() + [orphan])
        self.assertEqual([x.severity for x in v], ["error"])

    def test_unknown_pool_refused(self):
        windows, violations = build_windows(
            [reading(-60, 5, pool="mystery")], [])
        self.assertEqual([v.code for v in violations], ["unknown_pool"])

    def test_cutover_excludes_history(self):
        windows, violations = build_windows(
            good_readings(), good_stamps(),
            cutover_epoch=RESET + 1)
        self.assertEqual(violations, [])
        self.assertEqual(windows["account"], [])


class Payload(unittest.TestCase):
    def test_payload_shape_and_cycle_slice_consistency(self):
        readings, stamps = [], []
        for i in range(10):
            reset_at = RESET + 3600 * i
            readings += good_readings(reset_at=reset_at)
            stamps += good_stamps(reset_at=reset_at)
        windows, violations = build_windows(readings, stamps)
        self.assertEqual(gate(windows, violations), [])
        payload = build_payload(windows, generated_at=RESET + 40000)
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["generated_at"], RESET + 40000)
        members = payload["pools"]["account"]
        self.assertEqual(members["last_reading_at"],
                         RESET + 3600 * 9 - 60)
        self.assertEqual(len(members["windows"]), 10)
        # 8/1 selection is a slice of this one list; every number in
        # the slice still reconciles with the same window entry.
        for cycles in (8, 1):
            for entry in members["windows"][-cycles:]:
                self.assertEqual(
                    sum(entry["by_actor"].values())
                    + entry["unattributed"], entry["total"])
                self.assertEqual(
                    sum(entry["by_category"].values()),
                    sum(entry["by_actor"].values()))
                # ops#887: one joined segment per window; every
                # window here is complete at generated_at, so the
                # line ends flat-extended at (reset_at, total).
                self.assertEqual(len(entry["segments"]), 1)
                last_point = entry["segments"][-1][-1]
                self.assertEqual(last_point,
                                 [entry["reset_at"], entry["total"]])
        self.assertEqual(set(payload["pools"]), {"account"})
        self.assertNotIn("org", payload["pools"])

    def test_last_reading_survives_bad_window_drop(self):
        # Freshness reports readings received even when every
        # recent window was dropped as a broken measurement;
        # otherwise a live collector reads as dead.
        windows, violations = build_windows(
            good_readings(), good_stamps())
        payload = build_payload(
            {"account": []},
            generated_at=RESET + 60,
            last_reading_by_pool={"account": RESET - 60},
            collector_code={"head": "a" * 40,
                            "origin_main": "b" * 40})
        self.assertEqual(
            payload["pools"]["account"]["last_reading_at"],
            RESET - 60)
        self.assertEqual(payload["collector_code"]["head"],
                         "a" * 40)

    def test_missing_window_absent_not_fabricated(self):
        # k=2 interval (one whole window missing) publishes; the
        # payload simply has no entry for the absent window.
        readings = (good_readings(reset_at=RESET)
                    + good_readings(reset_at=RESET + 7200))
        stamps = (good_stamps(reset_at=RESET)
                  + good_stamps(reset_at=RESET + 7200))
        windows, violations = build_windows(readings, stamps)
        self.assertEqual(gate(windows, violations), [])
        payload = build_payload(windows, generated_at=RESET + 8000)
        resets = [w["reset_at"]
                  for w in payload["pools"]["account"]["windows"]]
        self.assertEqual(resets, [RESET, RESET + 7200])


class PublishGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = os.path.join(self.tmp.name, "data")
        self.out = os.path.join(self.tmp.name, "live", "payload.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_publish_clean_data_atomically(self):
        seed_store(self.data_dir, good_readings(), good_stamps())
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertEqual(result.windows, {"account": 1})
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        entry = payload["pools"]["account"]["windows"][0]
        self.assertEqual(entry["total"], 55)
        self.assertEqual(entry["unattributed"], 20)
        # No temp file is left beside the live payload.
        self.assertEqual(os.listdir(os.path.dirname(self.out)),
                         ["payload.json"])

    def test_violation_round_still_publishes_with_marker(self):
        # Panel payload always publishes (ops#872 user ruling
        # 2026-12-22): an error-grade round replaces the live
        # payload and carries the violation in "warnings"; the
        # error surfaces via the round outcome, not a freeze.
        seed_store(self.data_dir, good_readings(), good_stamps())
        self.assertTrue(publish(self.data_dir, self.out,
                                generated_at=RESET + 100).published)
        with open(self.out, "rb") as f:
            before = f.read()
        # 4000s fake window: same-grid interval off whole windows,
        # structural bad grid, error grade.
        store = Store(self.data_dir)
        for r in good_readings(reset_at=RESET + 4000):
            store.append_reading(r)
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 200)
        self.assertTrue(result.published)
        self.assertTrue(any(v.blocking for v in result.violations))
        self.assertIn("window_length",
                      [v.code for v in result.violations])
        with open(self.out, "rb") as f:
            after = f.read()
        self.assertNotEqual(after, before)
        payload = json.loads(after)
        self.assertEqual(payload["generated_at"], RESET + 200)
        self.assertIn("window_length",
                      [w["code"] for w in payload["warnings"]])

    def test_unknown_category_publishes_with_error_marker(self):
        seed_store(self.data_dir, good_readings(),
                   good_stamps() + [stamp(-500, category="invented",
                                          count=1)])
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertIn("unknown_category",
                      [v.code for v in result.violations])
        self.assertTrue(os.path.exists(self.out))
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertIn("unknown_category",
                      [w["code"] for w in payload["warnings"]])

    def test_reserved_org_reading_publishes_with_error_marker(self):
        seed_store(self.data_dir,
                   good_readings() + good_readings("org"),
                   good_stamps())
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertIn("unknown_pool",
                      [v.code for v in result.violations])
        self.assertNotIn("org", result.windows)
        self.assertTrue(os.path.exists(self.out))

    def test_attribution_over_total_open_window_error_marker(self):
        # Open window over total: error grade, panel still
        # publishes with the marker (ops#872 user ruling).
        seed_store(self.data_dir, good_readings(),
                   good_stamps() + [stamp(-500, count=100)])
        result = publish(self.data_dir, self.out,
                         generated_at=RESET - 50)
        self.assertTrue(result.published)
        codes = [v.code for v in result.violations]
        self.assertIn("attribution_over_total", codes)
        self.assertIn("unattributed_negative", codes)
        self.assertTrue(any(v.blocking for v in result.violations))
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual(
            {w["code"] for w in payload["warnings"]},
            {"attribution_over_total", "unattributed_negative"})
        self.assertTrue(all(w["severity"] == "error"
                            for w in payload["warnings"]))

    def test_negative_unattributed_window_dropped_and_archived(self):
        # Window RESET: stamps 20+15+40=75 over total 55 -> -20, a
        # broken measurement. Window RESET+3600 stays clean (+20).
        # User ruling 2026-12-22: the bad window is deleted from
        # the payload whole and archived in the data dir, once.
        seed_store(
            self.data_dir,
            good_readings() + good_readings(reset_at=RESET + 3600),
            good_stamps()
            + [stamp(-500, actor="bai3", count=40)]
            + good_stamps(reset_at=RESET + 3600))
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 3700)
        self.assertTrue(result.published)
        self.assertEqual(result.windows, {"account": 1})
        self.assertEqual(
            result.dropped,
            [{"pool": "account", "reset_at": RESET,
              "unattributed": -20}])
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        windows = payload["pools"]["account"]["windows"]
        self.assertEqual([w["reset_at"] for w in windows],
                         [RESET + 3600])
        # The gate still graded the broken window: the consumer
        # error signal survives the deletion.
        self.assertIn("unattributed_negative",
                      [v.code for v in result.violations])
        archive = os.path.join(self.data_dir,
                               "dropped-bad-windows.jsonl")
        with open(archive, encoding="utf-8") as f:
            lines = [json.loads(l) for l in f if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["pool"], "account")
        self.assertEqual(lines[0]["reset_at"], RESET)
        self.assertEqual(lines[0]["total"], 55)
        self.assertEqual(lines[0]["unattributed"], -20)
        self.assertEqual(lines[0]["by_actor"],
                         {"bai1": 20, "bai2": 15, "bai3": 40})
        # Republishing the same store does not duplicate the
        # archive record for the same bad value.
        publish(self.data_dir, self.out, generated_at=RESET + 3800)
        with open(archive, encoding="utf-8") as f:
            self.assertEqual(len([l for l in f if l.strip()]), 1)

    def test_source_over_merged_under_publishes_clean(self):
        # The ops#913 shape: members stamps (65) exceed the
        # members-sampled total (55), but clerk sampled the same
        # counter later at 100 and summed attribution (65+15)
        # sits under the one account total. Old per-pool model
        # dropped the members window and errored; account model
        # publishes the complete window, three numbers, no
        # attribution_over_total/unattributed_negative at all.
        seed_store(
            self.data_dir,
            good_readings() + [reading(-30, 100, "clerk")],
            good_stamps() + [stamp(-500, count=30),
                             stamp(-400, actor="world", count=15,
                                   pool="clerk")])
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertEqual(result.violations, [])
        self.assertEqual(result.dropped, [])
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual(set(payload["pools"]), {"account"})
        entry = payload["pools"]["account"]["windows"][0]
        self.assertEqual(entry["total"], 100)
        self.assertEqual(sum(entry["by_actor"].values()), 80)
        self.assertEqual(entry["unattributed"], 20)

    def test_merged_over_closed_window_warning_and_dropped(self):
        # Summed attribution over the account total on a closed
        # window: historical warning (not a round-failing error
        # forever), bad window deleted whole, marker disclosed.
        seed_store(
            self.data_dir,
            good_readings() + good_readings("clerk"),
            good_stamps() + good_stamps("clerk")
            + [stamp(-500, count=30)])
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertTrue(result.violations)
        self.assertTrue(all(v.severity == "warning"
                            for v in result.violations))
        self.assertFalse(any(v.blocking for v in result.violations))
        with open(self.out, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual(
            {w["code"] for w in payload["warnings"]},
            {"attribution_over_total", "unattributed_negative"})
        self.assertEqual(payload["pools"]["account"]["windows"], [])
        self.assertEqual(
            result.dropped,
            [{"pool": "account", "reset_at": RESET,
              "unattributed": -45}])

    def test_clean_publish_carries_empty_warnings(self):
        seed_store(self.data_dir, good_readings(), good_stamps())
        result = publish(self.data_dir, self.out,
                         generated_at=RESET + 100)
        self.assertTrue(result.published)
        self.assertEqual(result.violations, [])
        with open(self.out, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["warnings"], [])

    def test_real_shaped_reading_publishes(self):
        # Shape of a live /rate_limit core reading as the collector
        # stores it (limit/remaining/used/reset from the real body).
        seed_store(self.data_dir,
                   [Reading(pool="members", observed_at=RESET - 120,
                            reset_at=RESET, limit=5000, remaining=3173,
                            used=1827, run_id="real-shape")],
                   [])
        result = publish(self.data_dir, self.out,
                         generated_at=RESET - 60)
        self.assertTrue(result.published)
        with open(self.out, encoding="utf-8") as f:
            entry = json.load(f)["pools"]["account"]["windows"][0]
        self.assertEqual(entry["total"], 1827)
        self.assertEqual(entry["unattributed"], 1827)
        # ops#887: first sample 3480s after window start still joins
        # the origin in one segment; the window is current at
        # generated_at (RESET-60 < RESET), so no tail extension.
        self.assertEqual(entry["segments"],
                         [[[RESET - 3600, 0], [RESET - 120, 1827]]])


if __name__ == "__main__":
    unittest.main()
