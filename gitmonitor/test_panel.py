"""Panel alignment tests (by940528-sudo/muse-ops#810 step 4/5).

Run: python3 -m unittest gitmonitor.test_panel
The fixture payload is produced by the real pipeline (aggregate
build_windows/build_payload + snapshot build_snapshot), then every
pool x cycles x dimension combination is checked for curve / pie /
counts / list agreement (DESIGN.md section 6, requirement 7).
Assertions pin behaviour, not page shape (EXP-0011); the one shape
check only pins that panel.html carries the three switch groups and
reads the payload, since the page is the deliverable surface.
"""
import copy
import os
import unittest

from .aggregate import build_payload, build_windows
from .model import AttributionStamp, Reading
from .panel import CYCLES, DIMENSIONS, PAGE_POOLS, check_alignment, view
from .snapshot import build_snapshot

RESET = 1_800_000_000
GEN = RESET + 600


def fixture_payload():
    readings, stamps = [], []
    # members: 10 windows (8-cycle view must slice), clerk: 2 windows.
    for i in range(10):
        reset = RESET - (9 - i) * 3600
        readings += [
            Reading("members", reset - 3000, reset, 5000, 4990, 10 + i),
            Reading("members", reset - 60, reset, 5000, 4900, 100 + i),
        ]
        stamps += [
            AttributionStamp(reset - 2000, "members", "bai1",
                             "repo_read", 30),
            AttributionStamp(reset - 1000, "members", "bai2",
                             "issues_pulls_write", 20),
        ]
    for i in range(2):
        reset = RESET - (1 - i) * 3600
        readings.append(
            Reading("clerk", reset - 60, reset, 5000, 4995, 5 + i))
        stamps.append(AttributionStamp(
            reset - 1000, "clerk", "clerk", "repo_read", 5 + i))
    windows, violations = build_windows(readings, stamps)
    assert not violations, violations
    payload = build_payload(windows, GEN)
    snapshot, snap_violations = build_snapshot([
        {"id": "by940528-sudo/muse-ops#810", "kind": "issue",
         "repo": "by940528-sudo/muse-ops", "number": 810,
         "title": "x", "state": "open",
         "updated_at": GEN - 100, "blocked_by": [], "owner": "",
         "mentions_bai0": True, "url": "https://example.invalid/810"},
        {"id": "board:6714", "kind": "board", "repo": "", "number": 6714,
         "title": "panel", "state": "open", "updated_at": GEN - 100,
         "blocked_by": ["by940528-sudo/muse-ops#810"], "owner": "bai10",
         "mentions_bai0": False, "url": ""},
        {"id": "by940528-sudo/muse-ops#1", "kind": "issue",
         "repo": "by940528-sudo/muse-ops", "number": 1, "title": "old",
         "state": "closed", "updated_at": GEN - 99999,
         "blocked_by": [], "owner": "", "mentions_bai0": False,
         "url": ""},
    ], GEN)
    assert not snap_violations, snap_violations
    payload["snapshot"] = snapshot
    return payload


class PanelAlignment(unittest.TestCase):
    def setUp(self):
        self.payload = fixture_payload()

    def test_all_combinations_align(self):
        self.assertEqual(check_alignment(self.payload), [])

    def test_work_status_must_agree_with_blocked_depth(self):
        # ops#858 gate check: a payload whose label claims
        # "blocked" at canonical depth 0 (or hides it at depth
        # > 0) is an alignment problem, not a rendering choice.
        payload = copy.deepcopy(self.payload)
        issue = next(x for x in payload["snapshot"]["items"]
                     if x["id"] == "by940528-sudo/muse-ops#810")
        self.assertEqual(issue["work_status"], "no_row")
        issue["work_status"] = "blocked"
        problems = check_alignment(payload)
        self.assertTrue(any("work_status" in p and "#810" in p
                            for p in problems), problems)

    def test_negative_unattributed_needs_warning_marker(self):
        # ops#872: graded warning payload aligns; same numbers
        # without the marker are a problem.
        payload = copy.deepcopy(self.payload)
        w = payload["pools"]["members"]["windows"][-1]
        w["by_actor"]["bai1"] += w["unattributed"] + 5
        w["by_category"]["repo_read"] += w["unattributed"] + 5
        w["unattributed"] = -5
        self.assertTrue(any("unattributed negative" in p
                            for p in check_alignment(payload)))
        payload["warnings"] = [{
            "code": "attribution_over_total", "pool": "members",
            "reset_at": w["reset_at"], "detail": "over 5",
            "severity": "warning"}]
        self.assertEqual(check_alignment(payload), [])
        self.assertEqual(view(payload, "members", 1, "actor")
                         ["warnings"], payload["warnings"])

    def test_eight_cycles_slices_and_one_is_last_window(self):
        eight = view(self.payload, "members", 8, "actor")
        one = view(self.payload, "members", 1, "actor")
        self.assertEqual(eight["counts"]["windows"], 8)
        self.assertEqual(one["windows"], eight["windows"][-1:])
        self.assertEqual(one["counts"]["total"], 109)
        self.assertEqual(eight["counts"]["total"],
                         sum(100 + i for i in range(2, 10)))

    def test_pie_both_dimensions_and_unattributed_slice(self):
        for dim in DIMENSIONS:
            v = view(self.payload, "members", 8, dim)
            self.assertEqual(sum(v["pie"].values()),
                             v["counts"]["total"])
            self.assertEqual(v["pie"]["unattributed"],
                             v["counts"]["unattributed"])
            self.assertGreater(v["counts"]["unattributed"], 0)
        actor = view(self.payload, "members", 8, "actor")
        category = view(self.payload, "members", 8, "category")
        self.assertEqual(actor["pie"]["bai1"], 240)
        self.assertEqual(category["pie"]["repo_read"], 240)
        self.assertEqual(actor["counts"]["attributed"],
                         category["counts"]["attributed"])

    def test_unattributed_slice_present_when_zero(self):
        v = view(self.payload, "clerk", 1, "category")
        self.assertEqual(v["counts"]["unattributed"], 0)
        self.assertEqual(v["pie"]["unattributed"], 0)

    def test_curve_max_equals_window_total(self):
        for pool in PAGE_POOLS:
            for cycles in CYCLES:
                v = view(self.payload, pool, cycles, "actor")
                for line in v["curve"]:
                    points = [p for seg in line["segments"]
                              for p in seg]
                    self.assertEqual(points[0], [line["start"], 0])
                    self.assertEqual(max(p[1] for p in points),
                                     line["total"])

    def test_list_counts_match_list(self):
        v = view(self.payload, "members", 8, "actor")
        self.assertEqual(v["list_counts"]["open_issues"], 1)
        self.assertEqual(v["list_counts"]["board_rows"], 1)
        self.assertEqual(v["list_counts"]["blocked"], 1)
        self.assertEqual(v["list_counts"]["bai0_mentions"], 1)
        self.assertEqual(len(v["list"]), 2)  # closed item not listed

    def test_blocked_cycle_in_snapshot_is_caught(self):
        # Two board rows gating each other in a loop: the derived
        # item-level graph cycles and the alignment gate names it
        # (the page renders this graph; a cycle must not pass).
        bad = copy.deepcopy(self.payload)
        items = bad["snapshot"]["items"]
        for row_id, other in ((9001, 9002), (9002, 9001)):
            items.append({
                "id": f"board:{row_id}", "ref": "ops#810",
                "kind": "board", "repo": "", "repo_short": "",
                "number": None, "title": "loop", "state": "open",
                "owner": "bai1", "created_at": GEN - 50,
                "updated_at": GEN - 50, "url": "",
                "blocked_by": [f"board:{other}"], "blocked": True,
                "stale": False, "mentions_bai0": False,
                "board_state": "doing", "work_status": "",
                "work_owners": []})
        bad["snapshot"]["counts"]["board_rows"] += 2
        bad["snapshot"]["counts"]["blocked"] += 2
        problems = check_alignment(bad)
        self.assertTrue(
            any("blocked cycle" in p for p in problems), problems)

    def test_tampered_payload_is_caught(self):
        bad = copy.deepcopy(self.payload)
        bad["pools"]["members"]["windows"][-1]["total"] += 1
        self.assertTrue(check_alignment(bad))
        bad2 = copy.deepcopy(self.payload)
        bad2["snapshot"]["counts"]["blocked"] = 99
        self.assertTrue(check_alignment(bad2))

    def test_org_pool_is_not_a_page_pool(self):
        # Reserved/disabled (decide row 6915): org is neither in the
        # payload nor a page pool.
        self.assertNotIn("org", self.payload["pools"])
        with self.assertRaises(ValueError):
            view(self.payload, "org", 8, "actor")

    def test_page_carries_switches_and_reads_payload(self):
        path = os.path.join(os.path.dirname(__file__), "panel.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        for name in ("pool", "cycles", "dimension"):
            self.assertIn(f'name="{name}"', html)
        self.assertIn("payload.json", html)
        self.assertIn("unattributed", html)


if __name__ == "__main__":
    unittest.main()
