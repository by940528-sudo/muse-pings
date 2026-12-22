import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from gitmonitor.collector import Store
from gitmonitor.ingest import ingest_clerk_doc, ingest_member_stamp

RESET = 1800000000


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = Store(self.dir)
        self.state = {"member_cum": {}, "clerk_segments": {},
                      "clerk_reading_at": 0}

    def test_member_stamp_dedupe_and_gap(self):
        segs = [{"reset": RESET,
                 "counts": {"member|repo_read": 3,
                            "tssl-org|other_read": 1}}]
        r = ingest_member_stamp(
            self.store, self.state, actor="bai11",
            epoch=RESET - 100, gm_cum=4, gm_segments=segs)
        self.assertEqual(r["stamps"], 4)
        stamps = self.store.load_stamps()
        self.assertEqual({s.pool for s in stamps}, {"members"})
        r2 = ingest_member_stamp(
            self.store, self.state, actor="bai11",
            epoch=RESET - 50, gm_cum=4, gm_segments=segs)
        self.assertTrue(r2["duplicate"])
        r3 = ingest_member_stamp(
            self.store, self.state, actor="bai11",
            epoch=RESET - 40, gm_cum=10,
            gm_segments=[{"reset": RESET,
                          "counts": {"member|repo_read": 1}}])
        self.assertEqual(r3["gap"], 5)
        self.assertTrue(r3["errors"])

    def test_unregistered_quarantined(self):
        r = ingest_member_stamp(
            self.store, self.state, actor="bai1", epoch=RESET - 100,
            gm_cum=2,
            gm_segments=[{"reset": RESET, "counts": {
                "actions-token|repo_read": 2}}])
        self.assertEqual(r["quarantined"], 2)
        self.assertEqual(self.store.load_stamps(), [])

    def test_clerk_cumulative_diff_and_reading(self):
        doc = {"generated_at": RESET - 100,
               "gm": {"actor": "clerk", "cum": 5, "segments": {
                   f"{RESET}|clerk-pat|issues_pulls_read": 5,
                   f"{RESET}|actions-token|repo_write": 2}},
               "clerk_reading": {"at": RESET - 100, "reset": RESET,
                                 "used": 5, "remaining": 4995,
                                 "limit": 5000}}
        r, reading = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r["stamps"], 5)
        self.assertEqual(r["quarantined"], 2)
        self.assertIsNotNone(reading)
        r2, reading2 = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r2["stamps"], 0)
        self.assertIsNone(reading2)

    def test_crash_replay_idempotent(self):
        # Append done, save_state not yet: replay the same member
        # stamp and clerk doc with rolled-back state and a fresh
        # Store (new process). event_id dedupe must keep totals.
        segs = [{"reset": RESET,
                 "counts": {"member|repo_read": 3,
                            "actions-token|repo_read": 2}}]
        doc = {"generated_at": RESET - 100,
               "gm": {"actor": "clerk", "cum": 5, "segments": {
                   f"{RESET}|clerk-pat|issues_pulls_read": 5,
                   f"{RESET}|actions-token|repo_write": 2}},
               "clerk_reading": {"at": RESET - 100, "reset": RESET,
                                 "used": 5, "remaining": 4995,
                                 "limit": 5000}}
        before = copy.deepcopy(self.state)
        r = ingest_member_stamp(
            self.store, self.state, actor="bai11",
            epoch=RESET - 100, gm_cum=5, gm_segments=segs)
        self.assertEqual((r["stamps"], r["quarantined"]), (3, 2))
        r, _ = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual((r["stamps"], r["quarantined"]), (5, 2))
        stamps_before = self.store.load_stamps()
        quarantine_before = self.store.load_quarantine()
        replay_state = copy.deepcopy(before)
        store2 = Store(self.dir)
        r = ingest_member_stamp(
            store2, replay_state, actor="bai11",
            epoch=RESET - 100, gm_cum=5, gm_segments=segs)
        self.assertEqual((r["stamps"], r["quarantined"]), (0, 0))
        self.assertTrue(r["duplicate"])
        r, _ = ingest_clerk_doc(store2, replay_state, doc)
        self.assertEqual((r["stamps"], r["quarantined"]), (0, 0))
        self.assertTrue(r["duplicate"])
        self.assertEqual(store2.load_stamps(), stamps_before)
        self.assertEqual(store2.load_quarantine(), quarantine_before)
        self.assertEqual(
            sum(s.count for s in store2.load_stamps()), 8)
        # A later increment of the same size ending at a higher
        # cumulative endpoint is not a replay: it must land.
        doc2 = copy.deepcopy(doc)
        doc2["gm"]["segments"][
            f"{RESET}|clerk-pat|issues_pulls_read"] = 10
        r, _ = ingest_clerk_doc(store2, replay_state, doc2)
        self.assertEqual(r["stamps"], 5)
        self.assertEqual(
            sum(s.count for s in store2.load_stamps()), 13)

    def test_clerk_doc_actor_segments(self):
        # ops#872: reset|label|actor|category keys attribute to
        # patrol/world; legacy three-part keys stay clerk.
        doc = {"generated_at": RESET - 100,
               "gm": {"actor": "clerk", "cum": 9, "segments": {
                   f"{RESET}|clerk-pat|issues_pulls_read": 2,
                   f"{RESET}|clerk-pat|patrol|issues_pulls_read": 3,
                   f"{RESET}|clerk-pat|world|repo_read": 4}},
               "clerk_reading": None}
        r, _ = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r["stamps"], 9)
        by_actor = {}
        for st in self.store.load_stamps():
            by_actor[st.actor] = by_actor.get(st.actor, 0) + st.count
            self.assertEqual(st.pool, "clerk")
        self.assertEqual(by_actor,
                         {"clerk": 2, "patrol": 3, "world": 4})
        r2, _ = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r2["stamps"], 0)

    def test_pre_cutover_skipped(self):
        r = ingest_member_stamp(
            self.store, self.state, actor="bai2", epoch=100,
            gm_cum=1, gm_segments=[], cutover_epoch=200)
        self.assertTrue(r["duplicate"])


if __name__ == "__main__":
    unittest.main()
