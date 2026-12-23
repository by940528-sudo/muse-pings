"""Invariant test skeleton (by940528-sudo/muse-ops#810 req 6).

Synthetic fixtures only. Run: python3 -m unittest gitmonitor.test_invariants
The same check_windows() gates publishing; a violation here means the
publisher must refuse the candidate payload.
"""
import unittest

from .invariants import (
    check_windows,
    curve_segments,
    derive_blocked,
    select_windows,
)
from .model import AttributionStamp, Reading, Window

RESET = 1_800_000_000  # arbitrary fixed epoch; window is [RESET-3600, RESET)


def reading(at_offset, used, pool="members", reset_at=RESET):
    return Reading(pool=pool, observed_at=reset_at + at_offset,
                   reset_at=reset_at, limit=5000,
                   remaining=5000 - used, used=used)


def stamp(at_offset, actor="bai1", category="repo_read", count=1,
          pool="members", reset_at=RESET):
    return AttributionStamp(ts=reset_at + at_offset, pool=pool,
                            actor=actor, category=category, count=count)


def good_window(reset_at=RESET, pool="members"):
    return Window(
        pool=pool, reset_at=reset_at,
        readings=[reading(-3000, 10, pool, reset_at),
                  reading(-1800, 40, pool, reset_at),
                  reading(-60, 55, pool, reset_at)],
        stamps=[stamp(-2900, count=20, pool=pool, reset_at=reset_at),
                stamp(-1000, actor="bai2", category="repo_write", count=15,
                      pool=pool, reset_at=reset_at)],
    ).aggregate()


def codes(windows, **kw):
    return [v.code for v in check_windows(windows, **kw)]


class MainInvariants(unittest.TestCase):
    def test_good_windows_pass(self):
        ws = [good_window(RESET), good_window(RESET + 3600)]
        self.assertEqual(check_windows(ws), [])
        self.assertEqual(ws[0].total, 55)
        self.assertEqual(ws[0].unattributed, 20)

    def test_window_length_deviation(self):
        # 4000s is not within tolerance of any whole number of
        # windows on the same counter grid.
        ws = [good_window(RESET), good_window(RESET + 4000)]
        self.assertIn("window_length", codes(ws))

    def test_interleaved_counter_grids_pass(self):
        # Two core counters with offset reset windows
        # interleave; each grid is 3600s, neither is a short window.
        ws = [good_window(RESET), good_window(RESET + 935),
              good_window(RESET + 3600),
              good_window(RESET + 935 + 3600)]
        self.assertNotIn("window_length", codes(ws))

    def test_whole_missing_window_allowed(self):
        # A 7200s interval is one whole window absent, not a violation.
        ws = [good_window(RESET), good_window(RESET + 7200)]
        self.assertEqual(check_windows(ws), [])

    def test_window_length_within_tolerance(self):
        ws = [good_window(RESET), good_window(RESET + 3600 + 300)]
        self.assertNotIn("window_length", codes(ws))
        ws = [good_window(RESET), good_window(RESET + 3600 + 301)]
        self.assertIn("window_length", codes(ws))

    def test_used_not_monotonic(self):
        w = good_window()
        w.readings.append(reading(-30, 50))  # drops below previous 55
        w.aggregate()
        self.assertIn("used_not_monotonic", codes([w]))

    def test_attribution_over_total_and_negative_unattributed(self):
        w = good_window()
        w.stamps.append(stamp(-500, count=100))
        w.aggregate()
        got = codes([w])
        self.assertIn("attribution_over_total", got)
        self.assertIn("unattributed_negative", got)
        self.assertLess(w.unattributed, 0)  # never clamped to zero

    def _over_window(self, extra):
        # good_window: total 55, attributed 35; +extra stamps make
        # attributed 35+extra, overage = extra-20 when extra > 20.
        w = good_window()
        w.stamps.append(stamp(-500, count=extra))
        return w.aggregate()

    def test_over_total_zero_tolerance_error(self):
        # One account total (ops#913): no other pool residual
        # excuses an overage; historical grading is the gate's.
        vs = check_windows([self._over_window(30)])  # over 10
        self.assertEqual({v.code for v in vs},
                         {"attribution_over_total",
                          "unattributed_negative"})
        self.assertTrue(all(v.severity == "error" for v in vs))
        self.assertTrue(all(v.blocking for v in vs))

    def test_cross_source_samples_do_not_false_monotonic(self):
        # Same counter sampled by both sources with timestamp
        # skew: clerk sample steps back across sources, but each
        # source alone is monotonic -- no violation, and the
        # curve presents the running maximum.
        w = good_window()
        w.pool = "account"
        w.readings.append(reading(-50, 54, pool="clerk"))
        w.readings.append(reading(-40, 56, pool="clerk"))
        w.aggregate()
        self.assertNotIn("used_not_monotonic", codes([w]))
        points = curve_segments(w)[0]
        self.assertEqual([u for _t, u in points],
                         sorted(u for _t, u in points))
        self.assertEqual(points[-1], (RESET - 40, 56))

    def test_unattributed_exactly_zero_passes(self):
        w = good_window()
        w.stamps.append(stamp(-500, count=20))
        w.aggregate()
        self.assertEqual(w.unattributed, 0)
        self.assertEqual(check_windows([w]), [])


class ConsistencyChecks(unittest.TestCase):
    def test_pool_isolation(self):
        # Members+clerk sources in one account window is the
        # model (ops#913); an unregistered source is isolation.
        w = good_window()
        w.pool = "account"
        w.stamps.append(stamp(-500, pool="clerk"))
        w.aggregate()
        self.assertNotIn("pool_isolation", codes([w]))
        w.stamps.append(stamp(-400, pool="org"))
        w.aggregate()
        self.assertIn("pool_isolation", codes([w]))

    def test_dimension_mismatch(self):
        w = good_window()
        w.by_category["repo_read"] += 1  # tamper after aggregation
        self.assertIn("dimension_mismatch", codes([w]))

    def test_dimension_key_swap_same_sum_refused(self):
        # Equal sums, swapped keys: recomputation from stamps refuses.
        w = good_window()
        w.by_actor = {"bai1": 15, "bai2": 20}
        self.assertIn("dimension_mismatch", codes([w]))
        w = good_window()
        w.by_category = {"repo_read": 15, "repo_write": 20}
        self.assertIn("dimension_mismatch", codes([w]))

    def test_unaggregated_window_refused(self):
        w = Window(pool="members", reset_at=RESET,
                   readings=[reading(-60, 55)],
                   stamps=[stamp(-50, count=20)])
        self.assertIn("not_aggregated", codes([w]))

    def test_none_total_refused(self):
        w = good_window()
        w.total = None
        self.assertIn("not_aggregated", codes([w]))

    def test_none_unattributed_refused(self):
        w = good_window()
        w.unattributed = None
        self.assertIn("not_aggregated", codes([w]))

    def test_total_must_be_max_used(self):
        w = good_window()
        w.total = 999
        self.assertIn("total_not_max_used", codes([w]))

    def test_sample_outside_window(self):
        w = good_window()
        w.readings.append(reading(-3601, 1))
        w.aggregate()
        self.assertIn("sample_outside_window", codes([w]))


class CurveAndSelection(unittest.TestCase):
    def test_first_sample_keeps_real_offset(self):
        segs = curve_segments(good_window())
        self.assertEqual(segs[0][0], (RESET - 3600, 0))
        self.assertEqual(segs[0][1], (RESET - 3000, 10))  # not pulled to 0

    def test_gap_joins_single_segment_without_fill(self):
        # ops#887: remaining quota is a state quantity -- samples
        # join straight across any gap, with no invented fill points
        # between the real samples.
        w = Window(pool="members", reset_at=RESET, readings=[
            reading(-3500, 5), reading(-3200, 9), reading(-100, 30),
        ]).aggregate()
        segs = curve_segments(w)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0], [(RESET - 3600, 0), (RESET - 3500, 5),
                                   (RESET - 3200, 9), (RESET - 100, 30)])

    def test_first_sample_gap_joins_from_origin(self):
        # ops#887 supersedes decide row 6709 here: the
        # start-to-first-sample gap joins too; the line runs from
        # the origin to the first sample at its real offset.
        w = Window(pool="members", reset_at=RESET, readings=[
            reading(-2000, 25), reading(-1700, 30),
        ]).aggregate()
        segs = curve_segments(w)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0], [(RESET - 3600, 0),
                                   (RESET - 2000, 25),
                                   (RESET - 1700, 30)])

    def test_completed_window_extends_flat_to_reset(self):
        # ops#887: a completed window's last value extends
        # horizontally to the window end, one full-span line.
        w = Window(pool="members", reset_at=RESET, readings=[
            reading(-3500, 5), reading(-100, 30),
        ]).aggregate()
        segs = curve_segments(w, complete=True)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][-1], (RESET, 30))
        self.assertEqual(segs[0][-2], (RESET - 100, 30))

    def test_current_window_stops_at_last_sample(self):
        # ops#887: the current window is never extrapolated -- its
        # line ends at the latest sample, short of reset_at.
        w = Window(pool="members", reset_at=RESET, readings=[
            reading(-3500, 5), reading(-100, 30),
        ]).aggregate()
        segs = curve_segments(w, complete=False)
        self.assertEqual(segs[0][-1], (RESET - 100, 30))
        self.assertNotIn(RESET, [t for t, _ in segs[0][1:]])

    def test_unknown_category_refused(self):
        # Decide row 6709: category outside the 8-class enum refuses.
        w = good_window()
        w.stamps.append(stamp(-500, category="invented_slice", count=1))
        w.aggregate()
        self.assertIn("unknown_category", codes([w]))

    def test_select_by_cycles_not_hours(self):
        ws = [good_window(RESET + 3600 * i) for i in range(10)]
        self.assertEqual(len(select_windows(ws, 8)), 8)
        self.assertEqual(select_windows(ws, 1)[0].reset_at,
                         RESET + 3600 * 9)
        with self.assertRaises(ValueError):
            select_windows(ws, 4)


class SnapshotDerivation(unittest.TestCase):
    def test_closed_blocker_does_not_block(self):
        items = [
            {"id": 1, "state": "closed"},
            {"id": 2, "state": "open"},
            {"id": 3, "state": "open", "blocked_by": [1, 2]},
            {"id": 4, "state": "open", "blocked_by": [1]},
        ]
        self.assertEqual(derive_blocked(items), {3: [2]})

    def test_unknown_blocker_raises(self):
        items = [{"id": 3, "state": "open", "blocked_by": [99]}]
        with self.assertRaises(ValueError):
            derive_blocked(items)


if __name__ == "__main__":
    unittest.main()
