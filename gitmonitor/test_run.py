"""Host-round wiring tests (by940528-sudo/muse-ops#810,
by940528-sudo/muse-ops#866).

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
import unittest
from unittest import mock

from . import run
from .snapshot import ORG_REPOS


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


QUARANTINE_ERROR = ("clerk: label 'actions-token' category "
                    "'repo_write' quarantined x2")


class ExitCodeSeparation(unittest.TestCase):
    """by940528-sudo/muse-ops#866: a by-design quarantine of the
    unregistered actions-token bucket must not fail the unit every
    round, while publish/mirror/snapshot failures still exit 1.
    The quarantine itself (unregistered bucket never pooled) is
    pinned in test_ingest.test_unregistered_quarantined and
    test_collector.test_unregistered_bucket_quarantined_and_reported.
    """

    def _out(self, **kw):
        out = {"published": True, "violations": [],
               "errors": [QUARANTINE_ERROR], "failures": []}
        out.update(kw)
        return out

    def test_quarantine_only_round_exits_zero_errors_kept(self):
        out = self._out()
        self.assertEqual(run.exit_code(out), 0)
        # Data-quality signal stays visible, not swallowed.
        self.assertEqual(out["errors"], [QUARANTINE_ERROR])

    def test_publish_failure_exits_one(self):
        self.assertEqual(
            run.exit_code(self._out(published=False)), 1)

    def test_violations_exit_one_even_when_published(self):
        out = self._out(violations=[{"code": "over_total",
                                      "pool": "clerk",
                                      "detail": "x"}])
        self.assertEqual(run.exit_code(out), 1)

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
        # Transport mode collects members only; a clerk-prefixed
        # collector error cannot occur and is not claimed.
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
