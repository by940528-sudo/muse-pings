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
        # tssl-org segment excluded from counting (ops#914):
        # 3 member stamps, 1 excluded, no error, no quarantine.
        self.assertEqual(r["stamps"], 3)
        self.assertEqual(r["excluded"], 1)
        self.assertEqual(r["errors"], [])
        stamps = self.store.load_stamps()
        self.assertEqual({s.pool for s in stamps}, {"account"})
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

    def test_member_repeated_counts_no_event_id_collision(self):
        # Regression for the withdrawn segment-table semantics
        # (PR #390 first head): the same segment key listed with
        # counts 8, then 1, then 8 again across three stamps is
        # three separate increments (gm_segments only ever carries
        # deltas since the writer's last stamp, reststamp.py).
        # Binding event_id to the segment's listed value made the
        # third expansion collide with the first and Store dedupe
        # swallowed it (net 1 instead of 17); binding it to the
        # gm_cum endpoint keeps all three.
        def stamp(cum, count, epoch):
            return ingest_member_stamp(
                self.store, self.state, actor="bai8", epoch=epoch,
                gm_cum=cum,
                gm_segments=[{"reset": RESET,
                              "counts": {"member|repo_write": count}}])
        self.assertEqual(stamp(8, 8, RESET - 100)["stamps"], 8)
        self.assertEqual(stamp(9, 1, RESET - 50)["stamps"], 1)
        r = stamp(17, 8, RESET - 10)
        self.assertEqual(r["stamps"], 8)
        self.assertEqual(r["gap"], 0)
        self.assertEqual(
            sum(s.count for s in self.store.load_stamps()), 17)

    def test_bai11_real_stamp_sequence(self):
        # Real consecutive stamp versions of bai11 from the stamps
        # branch (2026-12-21/22), verbatim. The same segment keys
        # recur across stamps with different counts -- increments,
        # not revisions of a rolling tail: every version's segment
        # total equals its gm_cum delta (first version: gap 5, the
        # counts that entered gm_cum before gm_segments existed).
        # Segment-table semantics misreads v2's re-listed keys as
        # revisions (fabricates a -4 correction, positive sum 37
        # instead of 54).
        versions = [
            (1797880830, 67, [
                {"reset": 1797880542, "counts": {
                    "member|issues_pulls_write": 6,
                    "member|repo_write": 35}},
                {"reset": 1797881443, "counts": {
                    "member|issues_pulls_read": 14}},
                {"reset": 1797884145, "counts": {
                    "member|issues_pulls_write": 2,
                    "member|repo_write": 5}}]),
            (1797882246, 121, [
                {"reset": 1797881443, "counts": {
                    "member|issues_pulls_read": 10,
                    "member|repo_read": 1}},
                {"reset": 1797884145, "counts": {
                    "member|issues_pulls_read": 1,
                    "member|issues_pulls_write": 5,
                    "member|repo_write": 36}},
                {"reset": 1797885059, "counts": {
                    "member|issues_pulls_read": 1}}]),
            (1797883691, 153, [
                {"reset": 1797884145, "counts": {
                    "member|issues_pulls_write": 2,
                    "member|repo_read": 1,
                    "member|repo_write": 26}},
                {"reset": 1797885059, "counts": {
                    "member|issues_pulls_read": 3}}]),
        ]
        expect = [(62, 5), (54, 0), (32, 0)]
        for (epoch, cum, segs), (stamps_n, gap) in zip(versions,
                                                       expect):
            r = ingest_member_stamp(
                self.store, self.state, actor="bai11", epoch=epoch,
                gm_cum=cum, gm_segments=segs)
            self.assertEqual((r["stamps"], r["gap"]), (stamps_n, gap))
        # 62 + 54 + 32 landed; 148 + disclosed gap 5 == final cum.
        self.assertEqual(
            sum(s.count for s in self.store.load_stamps()), 148)
        self.assertTrue(all(
            s.count > 0 for s in self.store.load_stamps()))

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
        r, readings = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r["stamps"], 5)
        self.assertEqual(r["quarantined"], 2)
        self.assertEqual(len(readings), 1)
        r2, readings2 = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r2["stamps"], 0)
        self.assertEqual(readings2, [])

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
            self.assertEqual(st.pool, "account")
        self.assertEqual(by_actor,
                         {"clerk": 2, "patrol": 3, "world": 4})
        r2, _ = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r2["stamps"], 0)

    def test_clerk_doc_dual_counter(self):
        # Segment reset rides on the stamp and the second
        # counter's reading returns alongside the /rate_limit one.
        doc = {"generated_at": RESET - 100,
               "gm": {"actor": "clerk", "cum": 9, "segments": {
                   f"{RESET}|clerk-pat|world|repo_read": 4,
                   f"{RESET + 935}|clerk-pat|world|"
                   "issues_pulls_read": 5}},
               "clerk_reading": {"at": RESET - 100, "reset": RESET,
                                 "used": 4, "remaining": 4996,
                                 "limit": 5000},
               "clerk_reading_b": {"at": RESET - 90,
                                   "reset": RESET + 935,
                                   "used": 5, "remaining": 4995,
                                   "limit": 5000}}
        r, readings = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual(r["stamps"], 9)
        self.assertEqual([x["reset"] for x in readings],
                         [RESET, RESET + 935])
        self.assertEqual([x["counter"] for x in readings],
                         ["a", "b"])
        seg = {s.segment_reset: s.count
               for s in self.store.load_stamps()}
        self.assertEqual(seg, {RESET: 4, RESET + 935: 5})
        r2, readings2 = ingest_clerk_doc(self.store, self.state, doc)
        self.assertEqual((r2["stamps"], readings2), (0, []))

    def test_pre_cutover_skipped(self):
        r = ingest_member_stamp(
            self.store, self.state, actor="bai2", epoch=100,
            gm_cum=1, gm_segments=[], cutover_epoch=200)
        self.assertTrue(r["duplicate"])


if __name__ == "__main__":
    unittest.main()
