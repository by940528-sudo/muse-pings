"""Collector tests (by940528-sudo/muse-ops#810, decide row 6709).

Synthetic fixtures plus one shape check against a real /rate_limit
body captured from the members pool. Run:
python3 -m unittest gitmonitor.test_collector
"""
import json
import os
import tempfile
import unittest

from .collector import (
    CATEGORIES,
    Collector,
    Store,
    classify_call,
    derive_category,
    record_call,
)

RESET = 1_800_000_000
NOW = RESET - 600  # inside [RESET-3600, RESET)


def rate_payload(used=42, reset=RESET, limit=5000):
    return {"resources": {"core": {
        "limit": limit, "remaining": limit - used, "used": used,
        "reset": reset}}}


def fetcher_by_auth(mapping):
    def fetch(auth):
        return mapping[auth]
    return fetch


ALL_OK = fetcher_by_auth({
    "surrogate:custom.github": (200, rate_payload(used=10)),
    "env:CLERK_GH_TOKEN": (200, rate_payload(used=20, limit=5000)),
    "surrogate:custom.github-tssl": (200, rate_payload(used=30)),
})


class DeriveCategoryTest(unittest.TestCase):
    def test_each_category_at_least_one(self):
        cases = [
            ("GET", "/repos/o/r/issues/1/comments",
             "issues_pulls_read"),
            ("POST", "repos/o/r/pulls/2/merge?x=1",
             "issues_pulls_write"),
            ("GET", "/issues", "issues_pulls_read"),
            ("PATCH", "/issues/3", "issues_pulls_write"),
            ("GET", "/repos/o/r/contents/a.py", "repo_read"),
            ("PUT", "/repos/o/r/git/refs/heads/main", "repo_write"),
            ("GET", "/orgs/o/repos", "repo_read"),
            ("GET", "/user/repos", "repo_read"),
            ("POST", "/users/u/repos", "repo_write"),
            ("GET", "/user", "other_read"),
            ("HEAD", "/notifications", "other_read"),
            ("DELETE", "/notifications/threads/1", "other_write"),
            ("OPTIONS", "/repos/o/r/issues", "other"),
            ("GET", "", "other"),
            ("GET", None, "other"),
        ]
        for method, path, expected in cases:
            with self.subTest(method=method, path=path):
                self.assertEqual(derive_category(method, path), expected)

    def test_derive_never_unclassified_and_enum_closed(self):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE",
                       "HEAD", "OPTIONS", ""):
            for path in ("/repos/o/r/issues", "/user", "", None):
                got = derive_category(method, path)
                self.assertIn(got, CATEGORIES)
                self.assertNotEqual(got, "unclassified")
        self.assertEqual(len(CATEGORIES), 8)


class ClassifyCallTest(unittest.TestCase):
    def test_exclusions(self):
        self.assertEqual(
            classify_call("GET", "/rate_limit", 200),
            ("exclude", "rate_limit_read"))
        self.assertEqual(
            classify_call("GET", "/search/code?q=x", 200),
            ("exclude", "separate_limit_bucket"))
        self.assertEqual(
            classify_call("POST", "/graphql", 200),
            ("exclude", "separate_limit_bucket"))
        self.assertEqual(
            classify_call("GET", "/repos/o/r/issues", 200,
                          resource="search"),
            ("exclude", "non_core_resource"))
        self.assertEqual(
            classify_call("GET", "/repos/o/r/issues", 304),
            ("exclude", "not_modified_304"))

    def test_no_response_quarantined_not_counted(self):
        self.assertEqual(
            classify_call("POST", "/repos/o/r/issues", None),
            ("quarantine", "no_response"))
        self.assertEqual(
            classify_call("POST", "/repos/o/r/issues", 0),
            ("quarantine", "no_response"))

    def test_core_counts_even_on_http_error(self):
        self.assertEqual(
            classify_call("POST", "/repos/o/r/issues", 422,
                          resource="core"),
            ("count", "issues_pulls_write"))


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)
        self.collector = Collector(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def emit(self, **kw):
        base = dict(ts=NOW - 60, credential_label="member",
                    actor="bai10", method="GET",
                    path="/repos/o/r/issues/1", status=200)
        base.update(kw)
        return record_call(self.store, **base)

    def test_enabled_pools_fixed_credentials_append_readings(self):
        # Single pool (ops#914): only the member channel is
        # direct-read; neither the clerk nor the tssl credential
        # is called for counting (ALL_OK would answer if asked).
        seen_auth = []

        def fetch(auth):
            seen_auth.append(auth)
            return ALL_OK(auth)

        result = self.collector.collect(fetch, run_id="run-1", now=NOW)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(seen_auth, ["surrogate:custom.github"])
        readings = self.store.load_readings()
        self.assertEqual(
            [(r.pool, r.used, r.run_id) for r in readings],
            [("account", 10, "run-1")])
        # Append-only: a second round adds, never rewrites.
        self.collector.collect(ALL_OK, run_id="run-2", now=NOW + 300)
        self.assertEqual(len(self.store.load_readings()), 2)

    def test_reserved_org_pool_produces_no_reading(self):
        seen_auth = []

        def fetch(auth):
            seen_auth.append(auth)
            return ALL_OK(auth)

        result = self.collector.collect(
            fetch, now=NOW, pools=("org",))
        self.assertFalse(result.ok)
        self.assertEqual(seen_auth, [])
        self.assertEqual(result.readings, [])
        self.assertEqual(self.store.load_readings(), [])
        # Nor can org be re-enabled by configuration alone: mapping a
        # label or a fixed credential to the reserved pool is refused
        # until the DESIGN section 1 enablement gate changes POOLS.
        with self.assertRaises(ValueError):
            Collector(self.store,
                      pool_by_label={"tssl-org": "org"})
        with self.assertRaises(ValueError):
            Collector(self.store, fixed_credentials={
                "org": "surrogate:custom.github-tssl"})

    def test_counter_b_probe_adds_second_counter_reading(self):
        # The counter /rate_limit does not report gets its
        # own reading and offset-reset window per pool.
        def probe(auth):
            return {"used": 77, "remaining": 4923,
                    "reset": RESET + 935, "limit": 5000,
                    "at": NOW}
        result = self.collector.collect(
            ALL_OK, now=NOW, pools=("account",),
            counter_b_probe=probe)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(
            [(r.reset_at, r.used) for r in result.readings],
            [(RESET, 10), (RESET + 935, 77)])
        self.assertEqual(len(self.store.load_readings()), 2)
        # Identity recorded at read time (a=/rate_limit,
        # b=issues probe) and survives the store round-trip:
        # reset phase drifts, so this is what splits the sets.
        self.assertEqual([r.counter for r in result.readings],
                         ["a", "b"])
        self.assertEqual(
            [r.counter for r in self.store.load_readings()],
            ["a", "b"])

    def test_failed_pool_read_writes_no_sample(self):
        fetch = fetcher_by_auth({
            "surrogate:custom.github": (401, {"message": "bad"}),
        })
        result = self.collector.collect(fetch, now=NOW)
        self.assertFalse(result.ok)
        self.assertEqual(result.readings, [])
        self.assertEqual(self.store.load_readings(), [])

    def test_malformed_or_stale_reading_rejected(self):
        for payload in ({"resources": {"core": {"used": "x"}}},
                        rate_payload(reset=NOW - 10),
                        rate_payload(reset=NOW + 7200)):
            fetch = fetcher_by_auth({
                "surrogate:custom.github": (200, payload)})
            result = self.collector.collect(
                fetch, now=NOW, pools=("account",))
            self.assertFalse(result.ok)
            self.assertEqual(result.readings, [])
        self.assertEqual(self.store.load_readings(), [])

    def test_stamp_gathering_binds_pool_by_credential_label(self):
        self.emit(actor="bai10")
        self.emit(credential_label="clerk-pat", actor="clerk",
                  method="POST", path="/repos/o/r/issues/1/comments")
        self.emit(credential_label="tssl-org", actor="org",
                  path="/repos/o/r/contents/x")
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertTrue(result.ok, result.errors)
        stamps = self.store.load_stamps()
        # member and clerk-pat bind to the single account pool;
        # tssl-org is excluded from counting (ops#914): no stamp,
        # no quarantine, no error.
        self.assertEqual(
            [(s.pool, s.actor, s.category) for s in stamps],
            [("account", "bai10", "issues_pulls_read"),
             ("account", "clerk", "issues_pulls_write")])
        self.assertEqual(self.store.load_quarantine(), [])

    def test_unregistered_bucket_quarantined_and_reported(self):
        self.emit(credential_label="actions-token", actor="ci")
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertFalse(result.ok)
        self.assertEqual(self.store.load_stamps(), [])
        quarantine = self.store.load_quarantine()
        self.assertEqual([q["reason"] for q in quarantine],
                         ["unregistered_credential"])

    def test_excluded_calls_never_inboxed(self):
        for kw in (dict(path="/rate_limit"),
                   dict(path="/search/code"),
                   dict(status=304)):
            self.assertEqual(self.emit(**kw)["outcome"], "excluded")
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertEqual((result.stamps, result.quarantined), (0, 0))

    def test_no_response_and_outside_window_quarantined(self):
        self.emit(status=None)
        self.emit(ts=RESET - 7200)  # before every known window
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertEqual(result.stamps, 0)
        self.assertEqual(
            [q["reason"] for q in self.store.load_quarantine()],
            ["no_response", "outside_known_window"])

    def test_pre_cutover_not_collected(self):
        collector = Collector(self.store, cutover_epoch=NOW - 30)
        self.emit(ts=NOW - 60)
        result = collector.collect(ALL_OK, now=NOW)
        self.assertEqual(result.skipped_pre_cutover, 1)
        self.assertEqual(self.store.load_stamps(), [])

    def test_replay_dedupes_by_event_id(self):
        self.emit(event_id="evt-1")
        first = self.collector.collect(ALL_OK, now=NOW)
        self.assertEqual(first.stamps, 1)
        # Simulate a crash before the offset was saved: rewind it and
        # gather again; the stamp must not double.
        self.store.save_inbox_offset(0)
        second = self.collector.collect(ALL_OK, now=NOW)
        self.assertEqual((second.stamps, second.duplicates), (0, 1))
        self.assertEqual(len(self.store.load_stamps()), 1)

    def test_unclassified_stamp_stands_with_alarm(self):
        self.store.append_inbox({
            "event_id": "evt-u", "ts": NOW - 60,
            "credential_label": "member", "actor": "bai10",
            "method": "GET", "path": "/user", "status": 200,
            "resource": None, "category": "unclassified",
            "quarantine_reason": None})
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertFalse(result.ok)
        self.assertEqual([s.category for s in self.store.load_stamps()],
                         ["unclassified"])
        self.assertEqual(
            [(q["reason"], q["alarm_only"])
             for q in self.store.load_quarantine()],
            [("unclassified", True)])

    def test_unknown_category_quarantined(self):
        self.store.append_inbox({
            "event_id": "evt-x", "ts": NOW - 60,
            "credential_label": "member", "actor": "bai10",
            "method": "GET", "path": "/user", "status": 200,
            "resource": None, "category": "invented",
            "quarantine_reason": None})
        result = self.collector.collect(ALL_OK, now=NOW)
        self.assertFalse(result.ok)
        self.assertEqual(self.store.load_stamps(), [])
        self.assertEqual(self.store.load_quarantine()[0]["reason"],
                         "unknown_category")

    def test_registry_validation(self):
        with self.assertRaises(ValueError):
            Collector(self.store, pool_by_label={"x": "nope"})
        with self.assertRaises(ValueError):
            Collector(self.store, fixed_credentials={"nope": "env:X"})


class RealShapeTest(unittest.TestCase):
    def test_real_rate_limit_body_shape(self):
        # Shape captured from a live members-pool /rate_limit read:
        # resources.core carries limit/remaining/used/reset ints.
        body = json.dumps({"resources": {"core": {
            "limit": 5000, "remaining": 4990, "used": 10,
            "reset": RESET}}, "rate": {
            "limit": 5000, "remaining": 4990, "used": 10,
            "reset": RESET}})
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            result = Collector(store).collect(
                fetcher_by_auth(
                    {"surrogate:custom.github": (200, body)}),
                now=NOW, pools=("account",))
            self.assertTrue(result.ok, result.errors)
            self.assertEqual(store.load_readings()[0].used, 10)
            self.assertTrue(os.path.exists(
                os.path.join(tmp, "readings.jsonl")))


if __name__ == "__main__":
    unittest.main()
