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

    def test_pre_cutover_skipped(self):
        r = ingest_member_stamp(
            self.store, self.state, actor="bai2", epoch=100,
            gm_cum=1, gm_segments=[], cutover_epoch=200)
        self.assertTrue(r["duplicate"])


if __name__ == "__main__":
    unittest.main()
