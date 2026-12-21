"""Host-round wiring tests (by940528-sudo/muse-ops#810).

Run: python3 -m unittest gitmonitor.test_run
Regression for the acceptance defect in ops#810 comment 7924060358:
run.py's host round fetched only cfg["repos"] through the default
channel, so the org repo never reached the published snapshot even
though the snapshot module tests passed. The host round must go
through snapshot.fetch_all_github_items with ORG_REPOS by default.
"""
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


if __name__ == "__main__":
    unittest.main()
