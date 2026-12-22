"""Host-round wiring tests (by940528-sudo/muse-ops#810,
by940528-sudo/muse-ops#866, by940528-sudo/muse-ops#864).

Run: python3 -m unittest gitmonitor.test_run
Regression for the acceptance defect in ops#810 comment 7924060358:
run.py's host round fetched only cfg["repos"] through the default
channel, so the org repo never reached the published snapshot even
though the snapshot module tests passed. The host round must go
through snapshot.fetch_all_github_items with ORG_REPOS by default.
"""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from . import run
from .collector import Store
from .model import AttributionStamp, Reading
from .snapshot import ORG_REPOS

RESET = 1_800_000_000


class SnapshotItemsWiring(unittest.TestCase):
    def _capture(self, cfg):
        calls = []

        def fake_fetch_all(repos, org_repos=None, fetcher_factory=None):
            calls.append((list(repos), list(org_repos),
                          fetcher_factory))
            return ["item"]

        with mock.patch.object(run, "fetch_all_github_items",
                               fake_fetch_all):
            result = run._snapshot_items(cfg)
        return result, calls

    def test_host_round_joins_org_repos_by_default(self):
        # The deployed config shape from the defect report: personal
        # repos only, no org_repos key.
        result, calls = self._capture(
            {"repos": ["by940528-sudo/muse-ops",
                       "by940528-sudo/sword-world-2-5"]})
        self.assertEqual(result, ["item"])
        self.assertEqual(
            calls,
            [(["by940528-sudo/muse-ops",
               "by940528-sudo/sword-world-2-5"],
              list(ORG_REPOS), run.snapshot_fetcher)])

    def test_org_repos_override_and_disable(self):
        _, calls = self._capture(
            {"repos": ["by940528-sudo/muse-ops"],
             "org_repos": ["Example-Org/example"]})
        self.assertEqual(calls[0][1], ["Example-Org/example"])
        _, calls = self._capture(
            {"repos": ["by940528-sudo/muse-ops"], "org_repos": []})
        self.assertEqual(calls[0][1], [])

    def test_no_repos_at_all_is_none(self):
        result, calls = self._capture({"repos": [], "org_repos": []})
        self.assertIsNone(result)
        self.assertEqual(calls, [])


class RebuildCursorPreseed(unittest.TestCase):
    """ops#864 review: state lost + stamps survive must not
    double-count into a permanent publish-gate wedge; stamps lost
    must still fully re-expand. run_round level, publish real;
    collector/config validation are covered by their own tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        self.out = os.path.join(self.tmp.name, "payload.json")
        self.store = Store(self.data)
        for pool, total in (("members", 55), ("clerk", 30)):
            self.store.append_reading(Reading(
                pool=pool, observed_at=RESET - 60, reset_at=RESET,
                limit=5000, remaining=5000 - total, used=total,
                run_id="t"))

    def tearDown(self):
        self.tmp.cleanup()

    def _round(self):
        stamp_text = (f"{RESET - 500}\ngm_cum: 40\n"
                      f"gm_segments: core@{RESET}:"
                      "member|repo_read=40\n")
        clerk_doc = {
            "generated_at": RESET - 500,
            "gm": {"segments":
                   {f"{RESET}|clerk-pat|repo_read": 30}},
            "clerk_reading": {"at": RESET - 60, "reset": RESET,
                              "limit": 5000, "remaining": 4970,
                              "used": 30}}

        def fake_git(clone, *args):
            stdout = ("stamps/bai1.txt\n"
                      if args[:1] == ("ls-tree",) else "")
            return types.SimpleNamespace(returncode=0,
                                         stdout=stdout)

        def fake_show(clone, ref_path):
            if ref_path.startswith("origin/stamps:"):
                return stamp_text
            if ref_path.startswith("origin/main:"):
                return json.dumps(clerk_doc)
            return None  # no world mirror in this fixture

        class FakeCollector:
            def __init__(self, store, cutover_epoch=0):
                pass

            def collect(self, fetcher, now=None, pools=()):
                return types.SimpleNamespace(run_id="t",
                                             errors=[])

        cfg = {"data_dir": self.data, "out_path": self.out,
               "clone": self.tmp.name, "repos": [],
               "org_repos": [], "mirror": False}
        with mock.patch.object(run, "validate_config",
                               lambda c: c), \
                mock.patch.object(run, "_git", fake_git), \
                mock.patch.object(run, "_show", fake_show), \
                mock.patch.object(run, "Collector", FakeCollector):
            return run.run_round(cfg, now=RESET)

    def test_state_lost_stamps_survive_no_double_count(self):
        # Surviving attribution already counts member 40/55 and
        # clerk 30/30; a newer-epoch stamp/doc re-expanding the
        # same counts would exceed both totals and wedge publish.
        self.store.append_stamp(AttributionStamp(
            ts=RESET - 1000, pool="members", actor="bai1",
            category="repo_read", count=40, event_id="e1"))
        self.store.append_stamp(AttributionStamp(
            ts=RESET - 1000, pool="clerk", actor="clerk",
            category="repo_read", count=30, event_id="e2"))
        # No ingest-state.json: cursor lost.
        result = self._round()
        self.assertTrue(result["published"], result)
        self.assertTrue(result["rebuild"]["cursors_preseeded"])
        self.assertEqual(len(self.store.load_stamps()), 2)
        with open(os.path.join(self.data, "ingest-state.json"),
                  encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(state["member_cum"], {"bai1": 40})
        self.assertEqual(
            state["clerk_segments"],
            {f"{RESET}|clerk-pat|repo_read": 30})

    def test_stamps_lost_full_reexpand_rebuilds(self):
        result = self._round()
        self.assertTrue(result["published"], result)
        self.assertFalse(result["rebuild"]["cursors_preseeded"])
        counts = sorted((s.actor, s.count)
                        for s in self.store.load_stamps())
        self.assertEqual(counts, [("bai1", 40), ("clerk", 30)])


QUARANTINE_ERROR = ("clerk: label 'actions-token' category "
                    "'repo_write' quarantined x2")


class ExitCodeSeparation(unittest.TestCase):
    """by940528-sudo/muse-ops#866 (merged from main): a by-design
    quarantine of the unregistered actions-token bucket must not
    fail the unit every round, while publish/mirror/snapshot
    failures still exit 1."""

    def _out(self, **kw):
        out = {"published": True, "violations": [],
               "errors": [QUARANTINE_ERROR], "failures": []}
        out.update(kw)
        return out

    def test_quarantine_only_round_exits_zero_errors_kept(self):
        out = self._out()
        self.assertEqual(run.exit_code(out), 0)
        self.assertEqual(out["errors"], [QUARANTINE_ERROR])

    def test_publish_failure_exits_one(self):
        self.assertEqual(
            run.exit_code(self._out(published=False)), 1)

    def test_violations_exit_one_even_when_published(self):
        out = self._out(violations=[{"code": "over_total",
                                      "pool": "clerk",
                                      "detail": "x"}])
        self.assertEqual(run.exit_code(out), 1)

    def test_warning_violations_published_exit_zero(self):
        # ops#872: warning-grade over-total publishes with marker
        # and must not fail the round.
        out = self._out(violations=[{
            "code": "attribution_over_total", "pool": "members",
            "detail": "x", "severity": "warning"}])
        self.assertEqual(run.exit_code(out), 0)

    def test_snapshot_and_mirror_failures_exit_one(self):
        for failure in ("snapshot fetch: RuntimeError: boom",
                        "world mirror write failed",
                        "rest-clerk parse: bad json",
                        "members: RuntimeError: fetch down"):
            out = self._out(errors=[QUARANTINE_ERROR, failure],
                            failures=[failure])
            self.assertEqual(run.exit_code(out), 1, failure)

    def test_pool_read_failures_classification(self):
        errors = ["members: no fixed credential configured",
                  "clerk: RuntimeError: down",
                  "event abc: unregistered credential bucket "
                  "'actions-token'",
                  "event def: category 'x' not in enum",
                  "event ghi: unclassified stamp (emission defect)"]
        self.assertEqual(
            run._pool_read_failures(errors, ("members", "clerk")),
            errors[:2])
        self.assertEqual(
            run._pool_read_failures(errors, ("members",)),
            errors[:1])

    def test_main_returns_exit_code_of_round(self):
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "cfg.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({}, f)
            with mock.patch.object(run, "run_round",
                                   return_value=self._out()):
                self.assertEqual(
                    run.main(["--config", cfg_path]), 0)
            failed = self._out(
                errors=[QUARANTINE_ERROR,
                        "world mirror write failed"],
                failures=["world mirror write failed"])
            with mock.patch.object(run, "run_round",
                                   return_value=failed):
                self.assertEqual(
                    run.main(["--config", cfg_path]), 1)


if __name__ == "__main__":
    unittest.main()
