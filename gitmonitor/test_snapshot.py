"""Snapshot production tests (by940528-sudo/muse-ops#810 DESIGN.md 8).

Run: python3 -m unittest gitmonitor.test_snapshot
Covers single derivation (counts/badges/nested ids all read the one
output list), closed blockers never block, unknown blockers refuse,
and the stale-issue / bai0-mention metrics as filters of that list.
"""
import json
import os
import tempfile
import unittest

from .aggregate import publish
from .collector import Store
from .model import Reading
from .snapshot import (
    ORG_AUTH_SPEC,
    ORG_REPOS,
    build_snapshot,
    fetch_all_github_items,
    fetch_github_items,
    github_issue_item,
    mentions_bai0,
    repo_ref,
)

NOW = 1_800_000_000
HOUR = 3600


def item(iid, kind="issue", state="open", updated_ago=600, **kw):
    base = {
        "id": iid, "kind": kind, "repo": "by940528-sudo/muse-ops",
        "number": 1, "title": "t", "state": state,
        "updated_at": NOW - updated_ago, "blocked_by": [],
        "owner": "", "mentions_bai0": False, "url": "",
    }
    base.update(kw)
    return base


class Derivation(unittest.TestCase):
    def test_counts_and_nested_ids_read_the_one_list(self):
        items = [
            item("r#1", number=1),
            item("r#2", kind="pull", number=2),
            item("board:10", kind="board", repo="", number=10,
                 owner="bai10", blocked_by=["board:11", "r#3"]),
            item("board:11", kind="board", repo="", number=11,
                 owner="pool"),
            item("r#3", number=3, state="closed"),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        self.assertEqual([x["id"] for x in snap["items"]],
                         ["board:10", "board:11", "r#1", "r#2"])
        row = {x["id"]: x for x in snap["items"]}["board:10"]
        self.assertEqual(row["blocked_by"], ["board:11"])
        self.assertTrue(row["blocked"])
        self.assertEqual(snap["counts"], {
            "open_issues": 1, "open_pulls": 1, "board_rows": 2,
            "blocked": 1, "stale_issues": 0, "bai0_mentions": 0})
        for x in snap["items"]:
            self.assertEqual(x["blocked"], bool(x["blocked_by"]))
            for bid in x["blocked_by"]:
                self.assertIn(bid, [y["id"] for y in snap["items"]])

    def test_unknown_blocker_refused_not_dropped(self):
        snap, violations = build_snapshot(
            [item("r#1", blocked_by=["r#404"])], NOW)
        self.assertIsNone(snap)
        self.assertEqual([v.code for v in violations],
                         ["snapshot_unknown_blocker"])
        self.assertIn("r#404", violations[0].detail)

    def test_duplicate_self_block_and_bad_fields_refused(self):
        snap, violations = build_snapshot(
            [item("r#1"), item("r#1"),
             item("r#2", blocked_by=["r#2"]),
             item("r#3", kind="epic"),
             item("r#4", updated_at="soon")], NOW)
        self.assertIsNone(snap)
        codes = [v.code for v in violations]
        self.assertIn("snapshot_duplicate_id", codes)
        self.assertIn("snapshot_self_blocked", codes)
        self.assertEqual(codes.count("snapshot_bad_item"), 2)

    def test_empty_snapshot_is_clean(self):
        snap, violations = build_snapshot([], NOW)
        self.assertEqual(violations, [])
        self.assertEqual(snap["items"], [])
        self.assertEqual(sum(snap["counts"].values()), 0)


class Metrics(unittest.TestCase):
    def test_stale_open_unblocked_issue_over_threshold(self):
        items = [
            item("r#1", number=1, updated_ago=3 * HOUR),
            item("r#2", number=2, updated_ago=2 * HOUR),
            item("r#3", number=3, updated_ago=9 * HOUR,
                 blocked_by=["r#1"]),
            item("r#4", kind="pull", number=4, updated_ago=9 * HOUR),
            item("r#5", number=5, state="closed", updated_ago=9 * HOUR),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        self.assertEqual(snap["stale_issue_ids"], ["r#1"])
        self.assertEqual(snap["counts"]["stale_issues"], 1)
        self.assertEqual(
            snap["stale_issue_ids"],
            [x["id"] for x in snap["items"] if x["stale"]])

    def test_stale_threshold_is_a_parameter(self):
        items = [item("r#1", updated_ago=90 * 60)]
        snap, _ = build_snapshot(items, NOW, stale_seconds=HOUR)
        self.assertEqual(snap["stale_issue_ids"], ["r#1"])
        snap, _ = build_snapshot(items, NOW)
        self.assertEqual(snap["stale_issue_ids"], [])

    def test_bai0_mentions_from_flag_and_board_owner(self):
        items = [
            item("r#1", number=1, mentions_bai0=True),
            item("board:10", kind="board", repo="", number=10,
                 owner="bai0"),
            item("board:11", kind="board", repo="", number=11,
                 owner="bai10"),
            item("r#2", number=2, state="closed", mentions_bai0=True),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        self.assertEqual(sorted(snap["bai0_mention_ids"]),
                         ["board:10", "r#1"])
        self.assertEqual(snap["counts"]["bai0_mentions"], 2)

    def test_mentions_bai0_text_forms(self):
        self.assertTrue(mentions_bai0("请 @bai0 转达"))
        self.assertTrue(mentions_bai0("点名 bai0 处理"))
        self.assertTrue(mentions_bai0("【bai0 指派】"))
        self.assertFalse(mentions_bai0("@bai10 不是 bai0"))
        self.assertFalse(mentions_bai0("bai0 只是被提到"))
        self.assertFalse(mentions_bai0(None, ""))


class FetchAndPublish(unittest.TestCase):
    def test_github_item_normalization(self):
        raw = {"number": 810, "title": "[重写] 请 @bai0 看",
               "body": "", "state": "open",
               "updated_at": "2026-12-21T15:39:29Z",
               "html_url": "https://example.invalid/810",
               "user": {"login": "by940528-sudo"}}
        it = github_issue_item("by940528-sudo/muse-ops", raw)
        self.assertEqual(it["id"], "by940528-sudo/muse-ops#810")
        self.assertEqual(it["kind"], "issue")
        self.assertTrue(it["mentions_bai0"])
        raw["pull_request"] = {"url": "x"}
        self.assertEqual(
            github_issue_item("by940528-sudo/muse-ops", raw)["kind"],
            "pull")

    def test_fetch_paginates_and_fails_loud(self):
        page1 = [{"number": n, "title": "t", "body": "",
                  "state": "open",
                  "updated_at": "2026-12-21T00:00:00Z",
                  "html_url": "", "user": {"login": "x"}}
                 for n in range(100)]
        pages = {1: (200, page1), 2: (200, page1[:1])}
        items = fetch_github_items(
            lambda path: pages[int(path.rsplit("page=", 1)[1])],
            ["o/r"])
        self.assertEqual(len(items), 101)
        with self.assertRaises(ValueError):
            fetch_github_items(lambda path: (403, {}), ["o/r"])

    def _seed(self, data_dir):
        store = Store(data_dir)
        store.append_reading(Reading(
            pool="members", observed_at=NOW - 60, reset_at=NOW,
            limit=5000, remaining=4900, used=100, run_id="t"))

    def test_publish_shares_gate_and_generated_at(self):
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "data")
            out = os.path.join(d, "p.json")
            self._seed(data)
            result = publish(data, out, generated_at=NOW,
                             snapshot_items=[item("r#1")])
            self.assertTrue(result.published)
            with open(out) as f:
                payload = json.load(f)
            self.assertEqual(payload["generated_at"], NOW)
            self.assertEqual(payload["snapshot"]["generated_at"], NOW)
            self.assertEqual(
                payload["snapshot"]["counts"]["open_issues"], 1)
            with open(out, "rb") as f:
                before = f.read()
            bad = publish(data, out, generated_at=NOW + 60,
                          snapshot_items=[
                              item("r#1", blocked_by=["r#404"])])
            self.assertFalse(bad.published)
            self.assertEqual([v.code for v in bad.violations],
                             ["snapshot_unknown_blocker"])
            with open(out, "rb") as f:
                self.assertEqual(f.read(), before)


class OrgRepo(unittest.TestCase):
    """ops#845: org repo sw2.5.1 read-only via its own channel."""

    def _raw(self, n, pull=False):
        raw = {"number": n, "title": "t", "body": "", "state": "open",
               "updated_at": "2026-12-21T00:00:00Z",
               "html_url": "", "user": {"login": "x"}}
        if pull:
            raw["pull_request"] = {"url": "x"}
        return raw

    def test_short_name_ref_distinct_from_personal_repo(self):
        self.assertEqual(
            repo_ref("TSSL-ISI/sword-world-2-5-1", 7), "sw2.5.1#7")
        self.assertEqual(
            repo_ref("by940528-sudo/sword-world-2-5", 7), "sw2.5#7")
        it = github_issue_item(ORG_REPOS[0], self._raw(7, pull=True))
        self.assertEqual(it["id"], "TSSL-ISI/sword-world-2-5-1#7")
        self.assertEqual(it["ref"], "sw2.5.1#7")
        self.assertEqual(it["kind"], "pull")

    def test_fetch_routes_org_repo_to_its_own_fetcher(self):
        seen = []

        def make(tag, raws):
            def fetch(path):
                seen.append((tag, path))
                return 200, raws
            return fetch

        items = fetch_github_items(
            make("default", [self._raw(1)]),
            ["by940528-sudo/muse-ops", ORG_REPOS[0],
             "by940528-sudo/muse-pings"],
            fetchers_by_repo={ORG_REPOS[0]: make(
                "org", [self._raw(2, pull=True)])})
        self.assertEqual(
            [(tag, path.split("/")[2]) for tag, path in seen],
            [("default", "by940528-sudo"),
             ("org", "TSSL-ISI"),
             ("default", "by940528-sudo")])
        self.assertEqual([x["ref"] for x in items],
                         ["by940528-sudo/muse-ops#1", "sw2.5.1#2",
                          "by940528-sudo/muse-pings#1"])

    def test_counts_by_repo_partition_the_one_list(self):
        org = ORG_REPOS[0]
        items = [
            item(f"{org}#1", repo=org, number=1),
            item(f"{org}#2", kind="pull", repo=org, number=2),
            item("by940528-sudo/muse-ops#3", number=3),
            item("board:10", kind="board", repo="", number=10),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        self.assertEqual(snap["counts_by_repo"][org], {
            "repo_short": "sw2.5.1",
            "open_issues": 1, "open_pulls": 1})
        self.assertEqual(
            sum(c["open_issues"] + c["open_pulls"]
                for c in snap["counts_by_repo"].values()),
            snap["counts"]["open_issues"]
            + snap["counts"]["open_pulls"])
        row = {x["id"]: x for x in snap["items"]}[f"{org}#2"]
        self.assertEqual(row["ref"], "sw2.5.1#2")
        self.assertEqual(row["repo_short"], "sw2.5.1")


    def test_fetch_all_joins_and_routes_org_repos(self):
        # Shared wiring every entry point must use (host round
        # included): org repos are appended and fetched through
        # ORG_AUTH_SPEC, personal repos through the default spec.
        seen = []

        def factory(auth_spec="surrogate:custom.github"):
            def fetch(path):
                seen.append((auth_spec, path))
                return 200, [self._raw(1)]
            return fetch

        items = fetch_all_github_items(
            ["by940528-sudo/muse-ops"], fetcher_factory=factory)
        self.assertEqual(
            [(spec, path.split("/")[2]) for spec, path in seen],
            [("surrogate:custom.github", "by940528-sudo"),
             (ORG_AUTH_SPEC, "TSSL-ISI")])
        self.assertEqual([x["repo"] for x in items],
                         ["by940528-sudo/muse-ops", ORG_REPOS[0]])

    def test_fetch_all_org_repo_listed_once_and_disable(self):
        seen = []

        def factory(auth_spec="surrogate:custom.github"):
            def fetch(path):
                seen.append((auth_spec, path))
                return 200, []
            return fetch

        # Already in repos: fetched once, still via the org channel.
        fetch_all_github_items([ORG_REPOS[0]],
                               fetcher_factory=factory)
        self.assertEqual([(spec, path.split("/")[2])
                          for spec, path in seen],
                         [(ORG_AUTH_SPEC, "TSSL-ISI")])
        seen.clear()
        fetch_all_github_items(["by940528-sudo/muse-ops"],
                               org_repos=(), fetcher_factory=factory)
        self.assertEqual([(spec, path.split("/")[2])
                          for spec, path in seen],
                         [("surrogate:custom.github", "by940528-sudo")])
        self.assertEqual(fetch_all_github_items(
            [], org_repos=(), fetcher_factory=factory), [])


if __name__ == "__main__":
    unittest.main()
