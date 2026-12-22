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
    block_depths,
    block_graph,
    board_items_from_tsvs,
    build_snapshot,
    check_block_graph,
    direct_blockers,
    fetch_all_github_items,
    fetch_github_items,
    github_issue_item,
    mentions_bai0,
    repo_ref,
    repo_short_name,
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

    def _board(self, row_id, ref="ops#1", blocked_by=None,
               board_state="ready", state="open", **kw):
        return item(f"board:{row_id}", kind="board", repo="",
                    number=None, ref=ref, state=state,
                    blocked_by=blocked_by or [],
                    board_state=board_state, **kw)

    def test_stale_excludes_gate_blocked_issue(self):
        # The issue's only live board row is held by an unresolved
        # blocked_by: legitimately waiting, not silently stale
        # (the F-series chain shape).
        items = [
            item("r#1", number=1, updated_ago=3 * HOUR),
            self._board(1, blocked_by=["board:2"]),
            self._board(2, ref="ops#2"),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        self.assertEqual(snap["stale_issue_ids"], [])
        self.assertEqual(snap["counts"]["stale_issues"], 0)

    def test_stale_counts_issue_with_one_free_row(self):
        # One gate-held row plus one free live row: not all rows
        # are held, so the issue still counts as stale.
        items = [
            item("r#1", number=1, updated_ago=3 * HOUR),
            self._board(1, blocked_by=["board:2"]),
            self._board(2, ref="ops#2"),
            self._board(3),
        ]
        snap, _ = build_snapshot(items, NOW)
        self.assertEqual(snap["stale_issue_ids"], ["r#1"])

    def test_stale_gate_lifts_when_blocker_row_done(self):
        items = [
            item("r#1", number=1, updated_ago=3 * HOUR),
            self._board(1, blocked_by=["board:2"]),
            self._board(2, ref="ops#2", board_state="done",
                        state="closed"),
        ]
        snap, _ = build_snapshot(items, NOW)
        self.assertEqual(snap["stale_issue_ids"], ["r#1"])

    def test_stale_excludes_expected_wait_until_expiry(self):
        items = [
            item("r#1", number=1, updated_ago=3 * HOUR),
            self._board(1, expected_wait_until=NOW + HOUR),
        ]
        snap, _ = build_snapshot(items, NOW)
        self.assertEqual(snap["stale_issue_ids"], [])
        items[1]["expected_wait_until"] = NOW - HOUR
        snap, _ = build_snapshot(items, NOW)
        self.assertEqual(snap["stale_issue_ids"], ["r#1"])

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
               "created_at": "2026-12-20T01:02:03Z",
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

    def test_created_at_carried(self):
        # The panel shows created + updated per row; created_at is
        # parsed from the API object and carried through the
        # snapshot untouched (never derived from updated_at).
        raw = {"number": 857, "title": "t", "body": "",
               "state": "open",
               "created_at": "2026-12-19T03:04:05Z",
               "updated_at": "2026-12-21T15:39:29Z",
               "html_url": "", "user": {"login": "x"}}
        it = github_issue_item("by940528-sudo/muse-ops", raw)
        self.assertEqual(it["created_at"], 1797649445)
        snap, violations = build_snapshot([it], NOW)
        self.assertEqual(violations, [])
        self.assertEqual(snap["items"][0]["created_at"], 1797649445)
        self.assertEqual(snap["items"][0]["updated_at"],
                         it["updated_at"])

    def test_fetch_paginates_and_fails_loud(self):
        page1 = [{"number": n, "title": "t", "body": "",
                  "state": "open",
                  "created_at": "2026-12-19T00:00:00Z",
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
            bad = publish(data, out, generated_at=NOW + 60,
                          snapshot_items=[
                              item("r#1", blocked_by=["r#404"])])
            # Same gate, same generated_at -- but the panel payload
            # still publishes with the violation as its marker
            # (ops#872 user ruling 2026-12-22).
            self.assertTrue(bad.published)
            self.assertEqual([v.code for v in bad.violations],
                             ["snapshot_unknown_blocker"])
            with open(out) as f:
                payload = json.load(f)
            self.assertEqual(payload["generated_at"], NOW + 60)
            self.assertEqual([w["code"] for w in payload["warnings"]],
                             ["snapshot_unknown_blocker"])


class BlockGraph(unittest.TestCase):
    """Item-level blocked graph (DESIGN.md section 8): an issue's
    direct blockers roll up through its board rows, but rows of the
    same issue gating each other are internal sequencing -- an
    issue never blocks itself (ops#848 regression, 2026-12-22)."""

    def _item(self, iid, kind="issue", ref="", blocked_by=(),
              state="open"):
        return {"id": iid, "kind": kind, "ref": ref, "state": state,
                "blocked_by": list(blocked_by)}

    def _graph(self, items):
        return block_graph(items)

    def test_same_issue_row_gate_is_not_a_self_block(self):
        # The ops#848 shape: row 7648 (doing) gated by row 7632 of
        # the SAME issue. Rolled up naively the issue blocks
        # itself; the canonical derivation excludes its own rows.
        issue = self._item("r#848", ref="ops#848")
        own_ready = self._item("board:7632", kind="board",
                               ref="ops#848")
        own_doing = self._item("board:7648", kind="board",
                               ref="ops#848",
                               blocked_by=["board:7632"])
        items = [issue, own_ready, own_doing]
        graph = self._graph(items)
        self.assertEqual(graph["r#848"], [])
        # The row-level gate itself is real and stays.
        self.assertEqual(graph["board:7648"], ["board:7632"])
        self.assertEqual(check_block_graph(items), [])

    def test_cross_issue_block_survives_rollup(self):
        issue_a = self._item("r#1", ref="ops#1")
        row_a = self._item("board:11", kind="board", ref="ops#1",
                           blocked_by=["board:22"])
        row_b = self._item("board:22", kind="board", ref="ops#2")
        issue_b = self._item("r#2", ref="ops#2")
        items = [issue_a, row_a, row_b, issue_b]
        graph = self._graph(items)
        self.assertEqual(graph["r#1"], ["board:22"])
        self.assertEqual(check_block_graph(items), [])

    def test_issue_own_blocked_by_other_issue_kept(self):
        items = [self._item("r#1", ref="ops#1", blocked_by=["r#2"]),
                 self._item("r#2", ref="ops#2")]
        self.assertEqual(self._graph(items)["r#1"], ["r#2"])
        self.assertEqual(check_block_graph(items), [])

    def test_closed_blocker_never_blocks(self):
        items = [self._item("r#1", ref="ops#1",
                            blocked_by=["board:22"]),
                 self._item("board:22", kind="board", ref="ops#2",
                            state="closed")]
        self.assertEqual(self._graph(items)["r#1"], [])

    def test_two_row_cycle_flagged(self):
        # Rows of two issues gating each other in a loop: the
        # derived graph cycles (row -> row, and each issue rolls
        # up to the other issue's row).
        items = [
            self._item("r#1", ref="ops#1"),
            self._item("board:11", kind="board", ref="ops#1",
                       blocked_by=["board:22"]),
            self._item("r#2", ref="ops#2"),
            self._item("board:22", kind="board", ref="ops#2",
                       blocked_by=["board:11"]),
        ]
        violations = check_block_graph(items)
        self.assertEqual([v.code for v in violations],
                         ["snapshot_blocked_cycle"])
        self.assertIn("board:11", violations[0].detail)
        self.assertIn("board:22", violations[0].detail)
        self.assertEqual(violations[0].severity, "error")

    def test_checker_flags_self_edge_in_supplied_graph(self):
        # The checker inspects the raw fields independently of the
        # derivation: a graph that (through a derivation
        # regression) lets a same-issue row into an issue's blocker
        # set is flagged, as is a literal self-loop.
        items = [
            self._item("r#848", ref="ops#848"),
            self._item("board:7632", kind="board", ref="ops#848"),
            self._item("board:7648", kind="board", ref="ops#848",
                       blocked_by=["board:7632"]),
        ]
        bad = block_graph(items)
        bad["r#848"] = ["board:7632"]
        violations = check_block_graph(items, graph=bad)
        self.assertEqual([v.code for v in violations],
                         ["snapshot_self_blocked"])
        bad2 = {"r#848": ["r#848"], "board:7632": [],
                "board:7648": ["board:7632"]}
        codes = [v.code for v in check_block_graph(items, graph=bad2)]
        self.assertIn("snapshot_self_blocked", codes)
        self.assertIn("snapshot_blocked_cycle", codes)

    def test_alias_ref_rollup_excludes_self_and_keeps_cross(self):
        # Alias shape (bai1 first review, PR #404): the issue
        # carries the panel ref sw2.5#94 while its board rows
        # carry the registry ref sw#94. The canonical key must
        # roll the rows up: the same-issue row gate is excluded
        # (no self-block) and the cross-issue row (sw#95) is kept.
        issue = self._item("by940528-sudo/sword-world-2-5#94",
                           ref="sw2.5#94")
        own_gate = self._item("board:201", kind="board", ref="sw#94",
                              blocked_by=["board:202"])
        own_row = self._item("board:202", kind="board", ref="sw#94")
        cross_row = self._item("board:203", kind="board", ref="sw#94",
                               blocked_by=["board:301"])
        other_row = self._item("board:301", kind="board", ref="sw#95")
        other = self._item("by940528-sudo/sword-world-2-5#95",
                           ref="sw2.5#95")
        items = [issue, own_gate, own_row, cross_row, other_row, other]
        graph = self._graph(items)
        self.assertEqual(graph[issue["id"]], ["board:301"])
        self.assertEqual(check_block_graph(items), [])

    def test_checker_flags_derived_same_ref_row_without_raw_edge(self):
        # The gate hole (bai1 first review, PR #404): the derived
        # set contains a same-ref board row although no raw
        # blocked_by anywhere carries that edge. The checker
        # judges the derived set directly, so it must still flag
        # snapshot_self_blocked -- here in alias form as well
        # (issue sw2.5#94, row sw#94).
        issue = self._item("by940528-sudo/sword-world-2-5#94",
                           ref="sw2.5#94")
        row = self._item("board:201", kind="board", ref="sw#94")
        items = [issue, row]
        bad = {issue["id"]: ["board:201"], "board:201": []}
        violations = check_block_graph(items, graph=bad)
        self.assertEqual([v.code for v in violations],
                         ["snapshot_self_blocked"])

    def test_gate_wiring_publishes_with_cycle_violation(self):
        # aggregate.publish: a blocked cycle in the snapshot items
        # rides in the payload warnings at error severity and the
        # snapshot still publishes (ops#872 grading).
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "data")
            out = os.path.join(d, "p.json")
            Store(data).append_reading(Reading(
                pool="members", observed_at=NOW - 60, reset_at=NOW,
                limit=5000, remaining=4900, used=100))
            items = [
                item("r#1"),
                item("board:11", kind="board", repo="", number=None,
                     ref="ops#1", board_state="doing",
                     blocked_by=["board:22"]),
                item("r#2", number=2),
                item("board:22", kind="board", repo="", number=None,
                     ref="ops#2", board_state="doing",
                     blocked_by=["board:11"]),
            ]
            result = publish(data, out, generated_at=NOW,
                             snapshot_items=items)
            self.assertTrue(result.published)
            codes = [(v.code, v.severity) for v in result.violations]
            self.assertIn(("snapshot_blocked_cycle", "error"), codes)
            with open(out) as f:
                payload = json.load(f)
            self.assertIn("snapshot", payload)
            self.assertIn("snapshot_blocked_cycle",
                          [w["code"] for w in payload["warnings"]])


class OrgRepo(unittest.TestCase):
    """ops#845: org repo sw2.5.1 read-only via its own channel."""

    def _raw(self, n, pull=False):
        raw = {"number": n, "title": "t", "body": "", "state": "open",
               "created_at": "2026-12-19T00:00:00Z",
               "updated_at": "2026-12-21T00:00:00Z",
               "html_url": "", "user": {"login": "x"}}
        if pull:
            raw["pull_request"] = {"url": "x"}
        return raw

    def test_repo_short_personal_repos(self):
        # Personal-account repos collapse to the short panel name:
        # muse-<x> -> <x>, other personal repos to their bare name;
        # org repos outside the table keep the full owner/name.
        self.assertEqual(
            repo_short_name("by940528-sudo/muse-ops"), "ops")
        self.assertEqual(
            repo_short_name("by940528-sudo/muse-pings"), "pings")
        self.assertEqual(
            repo_short_name("by940528-sudo/some-tool"), "some-tool")
        self.assertEqual(
            repo_short_name("TSSL-ISI/other-repo"),
            "TSSL-ISI/other-repo")
        self.assertEqual(repo_ref("by940528-sudo/muse-ops", 801),
                         "ops#801")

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
                         ["ops#1", "sw2.5.1#2", "pings#1"])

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


TSV_HEADER = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\t"
              "title\tupdated\tkind\tsrc\tdue\tholder\tmeta\tbranch\t"
              "next\two")


def tsv(row_id, owner, state, ref, blocked_by="", updated=NOW - 300,
        created=NOW - 9000, title="row title"):
    row = [str(row_id), owner, state, blocked_by, "", "1", ref, title,
           str(updated), "work", "", "", "",
           f"created_at={created}", "", "", ""]
    return TSV_HEADER + "\n" + "\t".join(row) + "\n"


class BoardWiring(unittest.TestCase):
    def test_tsv_expected_wait_until_parsed_from_meta(self):
        row = [str(101), "bai5", "ready", "", "", "1", "ops#801",
               "row title", str(NOW - 300), "work", "", "", "",
               f"created_at={NOW - 9000};"
               f"expected_wait_until={NOW + 3600}",
               "", "", ""]
        items = board_items_from_tsvs(
            {"101": TSV_HEADER + "\n" + "\t".join(row) + "\n"})
        self.assertEqual(items[0]["expected_wait_until"], NOW + 3600)
        items = board_items_from_tsvs(
            {"101": tsv(101, "bai5", "ready", "ops#801")})
        self.assertIsNone(items[0]["expected_wait_until"])

    def test_tsv_normalization_and_archived_blocker_dropped(self):
        items = board_items_from_tsvs({
            "101": tsv(101, "bai5", "doing", "ops#801",
                       blocked_by="102 999"),
            "102": tsv(102, "pool", "ready", "ops#802"),
        })
        by_id = {x["id"]: x for x in items}
        row = by_id["board:101"]
        self.assertEqual(row["state"], "open")
        self.assertEqual(row["board_state"], "doing")
        self.assertEqual(row["repo"], "by940528-sudo/muse-ops")
        self.assertEqual(row["number"], 801)
        self.assertEqual(row["created_at"], NOW - 9000)
        # 999 is not in the loaded set (archived): dropped, not fatal.
        self.assertEqual(row["blocked_by"], ["board:102"])

    def _status(self, items, ref="ops#1"):
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        got = {x["ref"]: x for x in snap["items"]}
        return got[ref]["work_status"], got[ref]["work_owners"]

    def _issue(self, number=1):
        return item(f"by940528-sudo/muse-ops#{number}",
                    number=number)

    def _board(self, row_id, state, owner="pool", ref="ops#1",
               blocked_by=None):
        return item(f"board:{row_id}", kind="board", repo="",
                    number=None, ref=ref, owner=owner,
                    state="closed" if state in ("done", "cancelled")
                    else "open",
                    board_state=state, blocked_by=blocked_by or [])

    def test_doing_names_the_worker(self):
        ws, wo = self._status([self._issue(),
                               self._board(1, "doing", owner="bai5")])
        self.assertEqual((ws, wo), ("doing", ["bai5"]))

    def test_ready_blocked_awaiting_close_no_row(self):
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "ready")])[0],
                         "ready")
        self.assertEqual(self._status(
            [self._issue(), self._board(1, "doing", owner="bai5"),
             self._board(2, "ready")])[0], "doing")
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "done")])[0],
                         "awaiting_close")
        self.assertEqual(self._status([self._issue()])[0], "no_row")
        # Cancelled rows are not substantive: they establish nothing.
        self.assertEqual(self._status([self._issue(),
                                       self._board(1, "cancelled")])[0],
                         "no_row")

    def test_sw_and_tssl_board_refs_align_with_snapshot_items(self):
        # Board refs use the registry short names sw / tssl
        # (reporeg.py); snapshot item refs use the panel names
        # sw2.5 / sw2.5.1. Both repos must still derive status.
        for ref, repo in (
                ("sw#94", "by940528-sudo/sword-world-2-5"),
                ("tssl#94", "TSSL-ISI/sword-world-2-5-1")):
            boards = board_items_from_tsvs(
                {"201": tsv(201, "bai5", "doing", ref)})
            self.assertEqual(boards[0]["repo"], repo, ref)
            self.assertEqual(boards[0]["number"], 94, ref)
            gh = item(f"{repo}#94", repo=repo, number=94)
            snap, violations = build_snapshot([gh] + boards, NOW)
            self.assertEqual(violations, [], ref)
            got = {x["id"]: x for x in snap["items"]}[f"{repo}#94"]
            self.assertEqual(
                (got["work_status"], got["work_owners"]),
                ("doing", ["bai5"]), ref)

    def test_blocked_row_with_open_blocker(self):
        ws, _ = self._status([
            self._issue(),
            self._board(1, "blocked", blocked_by=["board:2"]),
            item("board:2", kind="board", repo="", number=None,
                 ref="ops#9", owner="bai5", board_state="doing"),
        ])
        self.assertEqual(ws, "blocked")

    def test_same_issue_gate_is_not_blocked(self):
        # ops#858 shape (2026-12-22): row 7950 gated by row 7949 of
        # the SAME issue is internal sequencing -- the old
        # _work_status said "blocked" while the canonical depth
        # was 0, so the card showed 被阻塞 next to a green dot.
        ws, wo = self._status([
            self._issue(),
            self._board(1, "ready", owner="bai0"),
            self._board(2, "ready", owner="bai8",
                        blocked_by=["board:1"]),
        ])
        self.assertEqual((ws, wo), ("ready", []))

    def test_cross_issue_gate_outranks_doing(self):
        # ops#866 shape: a doing row carrying an unresolved
        # cross-issue gate -- the stored row state never overrides
        # the gate, so label and depth agree (blocked, depth 1).
        ws, wo = self._status([
            self._issue(),
            self._board(1, "doing", owner="bai5",
                        blocked_by=["board:9"]),
            self._board(9, "ready", ref="ops#9"),
        ])
        self.assertEqual((ws, wo), ("blocked", ["bai5"]))

    def test_done_row_owner_not_named_blocked(self):
        # bai15 review of PR #405: a done row carrying the same
        # gate as the open row that blocks the issue must not
        # name its owner as a blocked owner -- the canonical
        # rollup only reads open rows.
        ws, wo = self._status([
            self._issue(),
            self._board(1, "doing", owner="bai5",
                        blocked_by=["board:9"]),
            self._board(2, "done", owner="bai7",
                        blocked_by=["board:9"]),
            self._board(9, "ready", ref="ops#9"),
        ])
        self.assertEqual((ws, wo), ("blocked", ["bai5"]))

    def test_done_blocker_row_does_not_block(self):
        # Only an open blocker blocks: a gate whose target row is
        # done resolves nothing and blocks nothing.
        ws, _ = self._status([
            self._issue(),
            self._board(1, "ready", blocked_by=["board:2"]),
            self._board(2, "done", ref="ops#9"),
        ])
        self.assertEqual(ws, "ready")

    def test_tssl_row_gate_blocks_issue(self):
        # Board refs use the registry name (tssl#N), snapshot items
        # the panel name (sw2.5.1#N): the canonical graph must
        # still roll a cross-issue row gate up to the org issue.
        boards = board_items_from_tsvs({
            "201": tsv(201, "bai5", "ready", "tssl#94",
                       blocked_by="202"),
            "202": tsv(202, "bai6", "ready", "tssl#95"),
        })
        gh = item("TSSL-ISI/sword-world-2-5-1#94",
                  repo="TSSL-ISI/sword-world-2-5-1", number=94)
        snap, violations = build_snapshot([gh] + boards, NOW)
        self.assertEqual(violations, [])
        got = {x["id"]: x for x in snap["items"]}[
            "TSSL-ISI/sword-world-2-5-1#94"]
        self.assertEqual(got["work_status"], "blocked")

    def test_work_status_blocked_iff_depth_positive(self):
        # Consistency invariant (ops#858): for every issue/PR the
        # label fact and the dot fact are the same fact --
        # work_status == "blocked" exactly when the canonical
        # blocked depth is > 0.
        items = [
            self._issue(1),
            self._board(11, "doing", owner="bai5", ref="ops#1"),
            self._issue(2),
            self._board(21, "ready", ref="ops#2"),
            self._board(22, "ready", owner="bai8", ref="ops#2",
                        blocked_by=["board:21"]),
            self._issue(3),
            self._board(31, "doing", owner="bai5", ref="ops#3",
                        blocked_by=["board:9"]),
            self._board(9, "ready", ref="ops#9"),
            item("by940528-sudo/muse-ops#4", number=4,
                 blocked_by=["by940528-sudo/muse-ops#1"]),
            self._issue(5),
            self._issue(6),
            self._board(61, "ready", ref="ops#6",
                        blocked_by=["board:62"]),
            self._board(62, "done", ref="ops#9"),
        ]
        snap, violations = build_snapshot(items, NOW)
        self.assertEqual(violations, [])
        depths = block_depths(block_graph(items))
        for x in snap["items"]:
            if x["kind"] in ("issue", "pull"):
                self.assertEqual(
                    x["work_status"] == "blocked",
                    depths.get(x["id"], 0) > 0,
                    f"{x['id']}: work_status={x['work_status']} "
                    f"depth={depths.get(x['id'], 0)}")



if __name__ == "__main__":
    unittest.main()
