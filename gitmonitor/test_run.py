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
import subprocess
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

            def collect(self, fetcher, now=None, pools=(), **kw):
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


class BoardItemsFailure(unittest.TestCase):
    """pings#396 re-review (board row 7781): board reads must fail
    loudly. _board_items returning an empty/partial set on a failed
    fetch, ls-tree or show would publish board_rows=0 / a false
    no_row with exit 0 -- the original defect in silent form."""

    def _git_result(self, returncode=0, stdout="", stderr="boom"):
        return types.SimpleNamespace(
            returncode=returncode, stdout=stdout, stderr=stderr)

    def test_missing_clone_raises_not_empty(self):
        with self.assertRaises(Exception):
            run._board_items({"clone": "/tmp/does-not-exist-7781"})

    def test_fetch_failure_raises_even_with_stale_ref(self):
        with mock.patch.object(
                run, "_git",
                return_value=self._git_result(returncode=128)):
            with self.assertRaises(RuntimeError):
                run._board_items({"clone": "/tmp/x"})

    def test_ls_tree_failure_raises(self):
        results = [self._git_result(returncode=0),
                   self._git_result(returncode=128)]
        with mock.patch.object(run, "_git", side_effect=results):
            with self.assertRaises(RuntimeError):
                run._board_items({"clone": "/tmp/x"})

    def test_one_row_show_failure_raises_not_dropped(self):
        results = [self._git_result(returncode=0),
                   self._git_result(
                       returncode=0, stdout="board/101.tsv\n")]
        with mock.patch.object(run, "_git", side_effect=results), \
                mock.patch.object(run, "_show", return_value=None):
            with self.assertRaises(RuntimeError):
                run._board_items({"clone": "/tmp/x"})

    def test_board_failure_lands_in_failures_and_exits_one(self):
        # Reuse the rebuild fixture's round machinery, with a
        # snapshot present so the board step is reached.
        case = RebuildCursorPreseed(
            methodName="test_stamps_lost_full_reexpand_rebuilds")
        case.setUp()
        try:
            with mock.patch.object(
                    run, "_board_items",
                    side_effect=RuntimeError("fetch down")), \
                    mock.patch.object(run, "_snapshot_items",
                                      lambda cfg: []):
                result = self._round_with(case)
            self.assertTrue(any(
                f.startswith("board fetch:")
                for f in result["failures"]), result)
            self.assertEqual(run.exit_code(result), 1)
        finally:
            case.tearDown()

    @staticmethod
    def _round_with(case):
        # Same fake git/show/collector wiring as
        # RebuildCursorPreseed._round, minus its cfg (repos empty
        # there, so the board step would be skipped).
        stamp_text = (f"{RESET - 500}\ngm_cum: 40\n")

        def fake_git(clone, *args):
            return types.SimpleNamespace(returncode=0, stdout="")

        def fake_show(clone, ref_path):
            return None

        class FakeCollector:
            def __init__(self, store, cutover_epoch=0):
                pass

            def collect(self, fetcher, now=None, pools=(), **kw):
                return types.SimpleNamespace(run_id="t", errors=[])

        cfg = {"data_dir": case.data, "out_path": case.out,
               "clone": case.tmp.name, "repos": ["x/y"],
               "org_repos": [], "mirror": False}
        with mock.patch.object(run, "validate_config",
                               lambda c: c), \
                mock.patch.object(run, "_git", fake_git), \
                mock.patch.object(run, "_show", fake_show), \
                mock.patch.object(run, "Collector", FakeCollector):
            return run.run_round(cfg, now=RESET)


QUARANTINE_ERROR = ("clerk: label 'actions-token' category "
                    "'repo_write' quarantined x2")



class PrimaryStandby(unittest.TestCase):
    """ops#1008: only the primary host publishes while its mirror
    is fresh; standby collects, takes over on a stale mirror, and
    stands down again when the primary returns."""

    CFG = {"host_id": "bai6", "primary_host": "bai0"}

    def test_primary_fresh_standby_skips(self):
        mirror = {"host_id": "bai0", "generated_at": RESET - 300}
        self.assertEqual(run.decide_role(self.CFG, mirror, RESET),
                         ("standby", "primary_mirror_fresh"))

    def test_primary_stale_takeover(self):
        mirror = {"host_id": "bai0",
                  "generated_at": RESET - run.PRIMARY_FRESH_SECONDS - 1}
        self.assertEqual(run.decide_role(self.CFG, mirror, RESET)[0],
                         "primary")

    def test_legacy_no_host_id_fresh_skips(self):
        # bai0 not yet upgraded: fresh host_id-less mirror is the
        # legacy primary; bai6 upgrading first stops the overwrite.
        mirror = {"generated_at": RESET - 60}
        self.assertEqual(run.decide_role(self.CFG, mirror, RESET)[0],
                         "standby")

    def test_legacy_no_host_id_stale_takeover(self):
        mirror = {"generated_at": RESET - 3600}
        self.assertEqual(run.decide_role(self.CFG, mirror, RESET)[0],
                         "primary")
        self.assertEqual(run.decide_role(self.CFG, None, RESET)[0],
                         "primary")

    def test_primary_returns_standby_stands_down(self):
        # Took over earlier (own fresh mirror: keep publishing),
        # then the primary's fresh mirror reappears: stand down.
        own = {"host_id": "bai6", "generated_at": RESET - 300}
        self.assertEqual(run.decide_role(self.CFG, own, RESET)[0],
                         "primary")
        back = {"host_id": "bai0", "generated_at": RESET - 60}
        self.assertEqual(run.decide_role(self.CFG, back, RESET)[0],
                         "standby")

    def test_configured_primary_and_legacy_always_publish(self):
        fresh = {"host_id": "bai6", "generated_at": RESET}
        self.assertEqual(run.decide_role(
            {"host_id": "bai0", "primary_host": "bai0"},
            fresh, RESET)[0], "primary")
        self.assertEqual(run.decide_role({}, fresh, RESET)[0],
                         "primary")

    def test_standby_round_writes_mirror_and_exits_zero(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = os.path.join(tmp.name, "payload.json")
        mirror = {"host_id": "bai0", "generated_at": RESET - 120,
                  "schema": 2, "pools": {}}
        mirror_text = json.dumps(mirror)

        def fake_git(clone, *args):
            return types.SimpleNamespace(returncode=0, stdout="")

        class FakeCollector:
            def __init__(self, store, cutover_epoch=0):
                pass

            def collect(self, fetcher, now=None, pools=(), **kw):
                return types.SimpleNamespace(run_id="t", errors=[])

        cfg = {"data_dir": tmp.name, "out_path": out,
               "clone": tmp.name, "repos": [], "org_repos": [],
               "mirror": True, "host_id": "bai6",
               "primary_host": "bai0"}
        with mock.patch.object(run, "validate_config",
                               lambda c: c), \
                mock.patch.object(run, "_git", fake_git), \
                mock.patch.object(run, "_show",
                                  lambda c, r: mirror_text), \
                mock.patch.object(run, "Collector", FakeCollector):
            result = run.run_round(cfg, now=RESET)
        self.assertTrue(result["standby"], result)
        self.assertFalse(result["published"])
        self.assertFalse(result["mirrored"])
        self.assertEqual(result["mirror_host_id"], "bai0")
        self.assertEqual(run.exit_code(result), 0)
        with open(out, encoding="utf-8") as f:
            self.assertEqual(json.load(f), mirror)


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



class CollectorCodeStaleness(unittest.TestCase):
    """ops#908: clerk data commits to main must not fault
    collector_code_stale; a real code change (or dirty tracked
    code in the executing working tree) still must. Real git
    repo: the diff/status parsing is the mechanism under test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self._git("init", "-q")
        self._git("config", "user.email", "t@example.invalid")
        self._git("config", "user.name", "t")
        os.makedirs(os.path.join(self.repo, "gitmonitor"))
        os.makedirs(os.path.join(self.repo, "metrics"))
        self._write("gitmonitor/run.py", "v1\n")
        self._write("metrics/rest-clerk.json", "{}\n")
        self._write("metrics/last-full-scan.json", "{}\n")
        self._commit("base")
        self.base = self._rev("HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args):
        subprocess.run(["git", "-C", self.repo, *args],
                       check=True, capture_output=True, text=True)

    def _write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w",
                  encoding="utf-8") as f:
            f.write(text)

    def _commit(self, msg):
        self._git("add", "-A")
        self._git("commit", "-q", "-m", msg)

    def _rev(self, ref):
        return subprocess.run(
            ["git", "-C", self.repo, "rev-parse", ref],
            check=True, capture_output=True,
            text=True).stdout.strip()

    def _advance_origin(self, rel, text, msg):
        # Commit on top of origin/main, move origin/main there,
        # then return the working tree to the base HEAD: the
        # host clone that nobody pulls.
        origin = self._rev("refs/remotes/origin/main") \
            if os.path.exists(os.path.join(
                self.repo, ".git/refs/remotes/origin/main")) \
            else self.base
        self._git("checkout", "-q", origin)
        self._write(rel, text)
        self._commit(msg)
        self._git("update-ref", "refs/remotes/origin/main",
                  self._rev("HEAD"))
        self._git("checkout", "-q", self.base)

    def test_clerk_data_commits_never_stale(self):
        # Several clerk rounds in a row: HEAD lags origin/main
        # further each time, code identity never changes.
        for i in range(3):
            self._advance_origin(
                "metrics/rest-clerk.json", f'{{"n": {i}}}\n',
                f"[clerk] gm segments {i}")
            code = run._collector_code(self.repo)
            self.assertNotEqual(code["head"],
                                code["origin_main"])
            self.assertFalse(code["code_stale"], code)
            self.assertEqual(code["code_changed_paths"], [])

    def test_code_change_still_stale(self):
        self._advance_origin("metrics/rest-clerk.json",
                             '{"n": 1}\n', "[clerk] gm")
        self._advance_origin("gitmonitor/run.py", "v2\n",
                             "code fix")
        code = run._collector_code(self.repo)
        self.assertTrue(code["code_stale"], code)
        self.assertEqual(code["code_changed_paths"],
                         ["gitmonitor/run.py"])

    def test_dirty_tracked_code_stale_data_dirty_not(self):
        self._advance_origin("metrics/rest-clerk.json",
                             '{"n": 1}\n', "[clerk] gm")
        self._write("metrics/rest-clerk.json", '{"local": 1}\n')
        self.assertFalse(
            run._collector_code(self.repo)["code_stale"])
        self._write("gitmonitor/run.py", "local edit\n")
        code = run._collector_code(self.repo)
        self.assertTrue(code["code_stale"], code)
        self.assertEqual(code["dirty_code_paths"],
                         ["gitmonitor/run.py"])

if __name__ == "__main__":
    unittest.main()
