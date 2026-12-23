"""Panel alignment tests (by940528-sudo/muse-ops#810 step 4/5).

Run: python3 -m unittest gitmonitor.test_panel
The fixture payload is produced by the real pipeline (aggregate
build_windows/build_payload + snapshot build_snapshot), then every
cycles x dimension combination of the merged view is checked for curve / pie /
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
GEN = RESET - 600  # before last reset: 1 view = current window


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
                             "repo_read", 30, segment_reset=reset),
            AttributionStamp(reset - 1000, "members", "bai2",
                             "issues_pulls_write", 20,
                             segment_reset=reset),
        ]
    for i in range(2):
        reset = RESET - (1 - i) * 3600
        readings.append(
            Reading("clerk", reset - 60, reset, 5000, 4995, 5 + i))
        stamps.append(AttributionStamp(
            reset - 1000, "clerk", "clerk", "repo_read", 5 + i,
            segment_reset=reset))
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

    def test_negative_unattributed_never_aligns(self):
        # Single pool (ops#914): a published window must satisfy
        # by_actor + unattributed = total with unattributed >= 0;
        # a negative residual is an alignment problem even with a
        # warnings marker (bad windows are dropped upstream).
        payload = copy.deepcopy(self.payload)
        w = payload["pools"]["account"]["windows"][-1]
        w["by_actor"]["bai1"] += w["unattributed"] + 5
        w["by_category"]["repo_read"] += w["unattributed"] + 5
        w["unattributed"] = -5
        payload["warnings"] = [{
            "code": "attribution_over_total", "pool": "account",
            "reset_at": w["reset_at"], "detail": "over 5",
            "severity": "warning"}]
        problems = check_alignment(payload)
        self.assertTrue(any("unattributed" in p and "< 0" in p
                            for p in problems), problems)

    def test_legacy_payload_merges_and_account_never_double_reads(self):
        # ops#913 read side: a legacy members/clerk payload renders
        # as one merged account window (total max, attribution
        # summed); once "account" is present it is authoritative
        # and legacy beside it is never read (no double count).
        def win(total, actor, count):
            return {"start": RESET - 3600, "reset_at": RESET,
                    "total": total, "unattributed": total - count,
                    "by_actor": {actor: count},
                    "by_category": {"repo_read": count},
                    "segments": [[[RESET - 3600, 0],
                                  [RESET - 60, total]]]}
        legacy = {"schema": 1, "generated_at": GEN, "warnings": [],
                  "snapshot": {"items": [], "counts": {}},
                  "pools": {
                      "members": {"last_reading_at": GEN,
                                  "windows": [win(627, "bai1", 311)]},
                      "clerk": {"last_reading_at": GEN,
                                "windows": [win(617, "world", 251)]}}}
        v = view(legacy, 1, "actor")
        self.assertEqual(v["counts"], {"windows": 1, "total": 627,
                                       "attributed": 562,
                                       "unattributed": 65})
        both = copy.deepcopy(legacy)
        both["schema"] = 2
        both["pools"]["account"] = {
            "last_reading_at": GEN,
            "windows": [win(627, "bai1", 562)]}
        both["pools"]["members"]["windows"][0]["by_actor"] = {
            "bai1": 9999}
        v = view(both, 1, "actor")
        self.assertEqual(v["counts"]["attributed"], 562)
        self.assertEqual(v["counts"]["unattributed"], 65)

    def test_eight_is_last_8_hours_one_is_current_per_lane(self):
        # ops#910: "8" = windows resetting within 8 hours (both
        # pools merged; clerk windows share resets with members
        # here, so they merge instead of adding lines), "1" =
        # each lane's current unreset window.
        eight = view(self.payload, 8, "actor")
        one = view(self.payload, 1, "actor")
        self.assertEqual(eight["counts"]["windows"], 9)
        self.assertEqual(len(eight["lanes"]), 1)
        self.assertEqual(one["counts"]["windows"], 1)
        self.assertEqual(one["windows"][0]["reset_at"], RESET)
        self.assertEqual(one["counts"]["total"], 109)
        self.assertEqual(eight["counts"]["total"],
                         sum(100 + i for i in range(1, 10)))

    def test_pie_both_dimensions_and_unattributed_slice(self):
        for dim in DIMENSIONS:
            v = view(self.payload, 8, dim)
            self.assertEqual(sum(v["pie"].values()),
                             v["counts"]["total"])
            self.assertEqual(v["pie"]["unattributed"],
                             v["counts"]["unattributed"])
            self.assertGreater(v["counts"]["unattributed"], 0)
        actor = view(self.payload, 8, "actor")
        category = view(self.payload, 8, "category")
        self.assertEqual(actor["pie"]["bai1"], 270)
        self.assertEqual(actor["pie"]["clerk"], 11)
        self.assertEqual(category["pie"]["repo_read"], 281)
        self.assertEqual(actor["counts"]["attributed"],
                         category["counts"]["attributed"])

    def test_unattributed_slice_present_when_zero(self):
        payload = copy.deepcopy(self.payload)
        for pool in payload["pools"].values():
            for w in pool["windows"]:
                w["by_actor"] = {"bai1": w["total"]}
                w["by_category"] = {"repo_read": w["total"]}
                w["unattributed"] = 0
        v = view(payload, 1, "category")
        self.assertEqual(v["counts"]["unattributed"], 0)
        self.assertEqual(v["pie"]["unattributed"], 0)

    def test_curve_max_equals_window_total(self):
        for cycles in CYCLES:
            v = view(self.payload, cycles, "actor")
            for lane in v["lanes"]:
                for line in lane["curve"]:
                    points = [p for seg in line["segments"]
                              for p in seg]
                    self.assertEqual(points[0], [line["start"], 0])
                    self.assertEqual(max(p[1] for p in points),
                                     line["total"])

    def test_list_counts_match_list(self):
        v = view(self.payload, 8, "actor")
        self.assertEqual(v["list_counts"]["open_issues"], 1)
        self.assertEqual(v["list_counts"]["board_rows"], 1)
        self.assertEqual(v["list_counts"]["blocked"], 1)
        self.assertEqual(v["list_counts"]["bai0_mentions"], 1)
        self.assertEqual(len(v["list"]), 2)  # closed item not listed

    def test_board_title_mismatch_is_caught(self):
        # A board row publishing its own instruction text instead
        # of its ref issue's title makes the nested blocker
        # rendering disagree with the plain list entry.
        payload = copy.deepcopy(self.payload)
        items = payload["snapshot"]["items"]
        issue = next(x for x in items if x["kind"] == "issue")
        board = next(x for x in items if x["kind"] == "board")
        board.update(repo=issue["repo"], number=issue["number"],
                     ref=issue["ref"], row_title=board["title"],
                     title="整段行指令全文")
        problems = check_alignment(payload)
        self.assertTrue(
            any("title consistency" in p for p in problems),
            problems)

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
        bad["pools"]["account"]["windows"][-1]["total"] += 1
        self.assertTrue(check_alignment(bad))
        bad2 = copy.deepcopy(self.payload)
        bad2["snapshot"]["counts"]["blocked"] = 99
        self.assertTrue(check_alignment(bad2))

    def test_single_account_pool_only(self):
        # ops#914: exactly one pool in payload and page; org and
        # the legacy members/clerk pools never appear.
        self.assertEqual(set(self.payload["pools"]), {"account"})
        self.assertEqual(PAGE_POOLS, ("account",))
        with self.assertRaises(ValueError):
            view(self.payload, 4, "actor")

    def test_page_carries_switches_and_reads_payload(self):
        path = os.path.join(os.path.dirname(__file__), "panel.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        for name in ("cycles", "dimension"):
            self.assertIn(f'name="{name}"', html)
        self.assertNotIn('name="pool"', html)
        self.assertIn("payload.json", html)
        self.assertIn("unattributed", html)


if __name__ == "__main__":
    unittest.main()


class SpecV2Acceptance(unittest.TestCase):
    """ops#910 numeric acceptance, synthetic payload shaped to the
    spec table (the snapshot file itself lives on bai0's machine):
    now=1797986682, lane :19 line ends 901..88, lane :38 ends
    863,584,62, pie centre 4591, "1" one line per lane (88, 62).
    Windows are single-pool account entries (ops#914)."""

    NOW = 1797986682

    def _payload(self):
        import datetime
        jst = datetime.timezone(datetime.timedelta(hours=9))
        day = datetime.datetime.fromtimestamp(self.NOW, jst).date()

        def at(hour, minute):
            return int(datetime.datetime(
                day.year, day.month, day.day, hour, minute,
                tzinfo=jst).timestamp())

        def split(reset, total):
            # One account window: member+clerk attribution already
            # summed upstream, total is the shared counter once.
            start = reset - 3600
            attributed = total // 2 + 10
            return {
                "start": start, "reset_at": reset, "total": total,
                "unattributed": total - attributed,
                "by_actor": {"bai1": total // 2, "clerk": 10},
                "by_category": {"repo_read": attributed},
                "segments": [[[start, 0], [start + 1800, total]]]}

        lane_a = [901, 703, 479, 357, 278, 276, 88]  # resets ..10:19
        lane_b = [863, 584, 62]                      # resets ..10:38
        windows = []
        for i, total in enumerate(lane_a):
            windows.append(split(
                at(10, 19) - (len(lane_a) - 1 - i) * 3600, total))
        for i, total in enumerate(lane_b):
            windows.append(split(
                at(10, 38) - (len(lane_b) - 1 - i) * 3600, total))
        # One window resetting over 8 hours ago: excluded from "8".
        windows.append(split(at(10, 19) - 9 * 3600, 999))
        return {
            "schema": 2, "generated_at": self.NOW, "warnings": [],
            "pools": {"account": {"windows": windows,
                                  "last_reading_at": self.NOW}},
        }

    def test_spec_table(self):
        payload = self._payload()
        eight = view(payload, 8, "actor")
        lanes = {lane["reset_at"] % 3600 // 60:
                 [w["total"] for w in lane["windows"]]
                 for lane in eight["lanes"]}
        # reset minute in JST = (epoch + 9h) minute-of-hour
        lanes = {(lane["reset_at"] + 32400) % 3600 // 60:
                 [w["total"] for w in lane["windows"]]
                 for lane in eight["lanes"]}
        self.assertEqual(lanes[19], [901, 703, 479, 357, 278, 276, 88])
        self.assertEqual(lanes[38], [863, 584, 62])
        self.assertEqual(eight["counts"]["total"], 4591)
        one = view(payload, 1, "actor")
        self.assertEqual(sorted(w["total"] for w in one["windows"]),
                         [62, 88])
        self.assertEqual(check_alignment(payload), [])
