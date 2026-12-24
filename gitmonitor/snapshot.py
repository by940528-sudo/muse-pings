"""Issue/PR/board snapshot production (by940528-sudo/muse-ops#810).

Implements DESIGN.md section 8 (implementation step 3/5, board row
6713): the current-state snapshot -- open issues, PRs, board rows and
blocked relations -- is derived once from one top-level item list and
published through the same gate and the same generated_at as the usage
payload (aggregate.publish).

Single-derivation rules (requirement 7):
- One status vocabulary: only an open blocker blocks; a closed item
  never constitutes a block, so blocked_by in the output lists open
  blockers only and ``blocked`` is len() of that same list.
- A blocked_by id missing from the input list is a data error: it
  comes back as a gate violation naming the item and the unknown
  blocker, never silently dropped (same ruling as derive_blocked).
- Top counts, filter lists, badges and nested references all read the
  one output list: counts are len() of filtered views computed in the
  same pass, nested blocked_by entries are ids resolved against the
  top-level list, and no second copy of any item's state is stored.

One extra metric (requirement 9) is a flag on the same items,
counted by filtering the same list:
- bai0 named: open board rows owned by bai0 only. An issue/PR whose
  title/body merely mentions bai0 (e.g. a conditional "需建表点名
  bai0" in every sub-issue) is not a naming -- obligations exist
  only as board rows, so counting mentions inflated the metric
  (user ruling 2026-12-24: count true namings only).

The stale-issues metric no longer lives here (retired 2026-12-23):
its board-row exclusion machinery let one expected-wait row silence
a whole issue and pinned the published count at 0 while hours-old
unblocked issues sat in the list. The count is now produced by the
host's hourly stale_series.py from the published list itself --
open issue, updated_at older than 2 hours, not blocked -- and the
panel chart reads that stored series (see DESIGN.md).

Item-level blocked graph (the panel's direct-blocker layer):
an issue/PR is blocked through its board rows -- its direct
blockers are its own open blocked_by plus the open blocked_by of
every open board row under its ref. Rows of the SAME issue gating
each other are that issue's internal sequencing, never the issue
blocking itself: a blocker that is the item itself, or a board
row under the item's own ref, is excluded from the item's blocker
set (direct_blockers below; the panel mirrors this one rule).
check_block_graph() verifies the derived graph as a publish-gate
invariant: no item in its own blocker set, and no cycle -- a
cycle in board data (rows gating each other in a loop) is a data
error the gate reports, never a state the panel renders.

The same graph is the single source for every blocked-flavoured
fact on the page: the dot depth is block_depths() over this
graph, the work_status "blocked" label is exactly "the item has
a direct blocker in this graph" (build_snapshot passes the set
into _work_status). The label and the dot therefore cannot
disagree -- panel.check_alignment re-verifies the equivalence
on the published payload as a gate check (ops#858: the label
said blocked from same-issue row gates while the depth was 0).

One title per issue, everywhere it appears: a board row's own
title is the row's work instruction (often a whole paragraph),
while the issue it points at carries the one-line issue title.
Publishing the row text as the item title made the same issue
render as a one-line title in the plain list and as a full-text
card wherever the row appeared nested (a blocker sub-item under
another issue). So a board row whose ref resolves to an open
issue/PR in the same snapshot publishes that issue's title
verbatim as ``title`` -- the one title every rendering of that
issue reads -- and keeps its own instruction text in
``row_title``. A row with no resolvable ref issue keeps its own
title in both fields. check_title_consistency() re-verifies the
published list so the two renderings cannot drift apart again.

Input items are normalized dicts: id (unique str, e.g.
"by940528-sudo/muse-ops#810" or "board:6713"), kind
("issue"/"pull"/"board"), repo, number, title, state
("open"/"closed"), updated_at (epoch seconds), blocked_by (list of
ids), owner, mentions_bai0 (bool), url. Closed items may be present
in the input so blocked relations can resolve; only open items are
published.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone

from .invariants import Violation

KINDS = ("issue", "pull", "board")
STATES = ("open", "closed")

# Panel short names (by940528-sudo/muse-ops#845): the org repo
# TSSL-ISI/sword-world-2-5-1 is sw2.5.1, distinct from the personal
# conversion repo's sw2.5. Board refs use the short form sw2.5.1#N;
# the snapshot id stays the full owner/repo#N so blocked_by ids and
# existing references do not change shape.
REPO_SHORT_NAMES = {
    "TSSL-ISI/sword-world-2-5-1": "sw2.5.1",
    "by940528-sudo/sword-world-2-5": "sw2.5",
}
# Repos only reachable through the org credential channel
# (surrogate:custom.github-tssl). Fetching them is read-only. Their
# Their API consumption is excluded from usage counting
# (ops#914, decide row 6915 void); fetching the issue/PR list
# for display is unaffected (see DESIGN.md sections 1 and 8).
ORG_REPOS = ("TSSL-ISI/sword-world-2-5-1",)
ORG_AUTH_SPEC = "surrogate:custom.github-tssl"


def repo_short_name(repo):
    if repo in REPO_SHORT_NAMES:
        return REPO_SHORT_NAMES[repo]
    # Personal-account repos show bare and short on the panel (the
    # pre-rewrite panel's convention): muse-<x> collapses to <x>,
    # any other personal repo to its bare name. Org repos not in
    # the table keep their full owner/name.
    owner, _, name = repo.partition("/")
    if owner == "by940528-sudo" and name:
        return name[5:] if name.startswith("muse-") else name
    return repo


def repo_ref(repo, number):
    return f"{repo_short_name(repo)}#{number}"

_BAI0_RE = re.compile(r"@bai0\b|点名\s*bai0|【bai0")


def mentions_bai0(*texts):
    """True when any text names bai0 (@bai0 / 点名 bai0 / 【bai0)."""
    return any(t and _BAI0_RE.search(t) for t in texts)


def _validate(items):
    violations = []
    seen = set()
    for it in items:
        iid = it.get("id")
        if not isinstance(iid, str) or not iid:
            violations.append(Violation(
                "snapshot_bad_item", "snapshot", None,
                f"item without a string id: {it!r}"))
            continue
        if iid in seen:
            violations.append(Violation(
                "snapshot_duplicate_id", "snapshot", None,
                f"duplicate item id {iid}"))
        seen.add(iid)
        if it.get("kind") not in KINDS:
            violations.append(Violation(
                "snapshot_bad_item", "snapshot", None,
                f"item {iid} kind {it.get('kind')!r} not in {KINDS}"))
        if it.get("state") not in STATES:
            violations.append(Violation(
                "snapshot_bad_item", "snapshot", None,
                f"item {iid} state {it.get('state')!r} not in {STATES}"))
        updated = it.get("updated_at")
        if not isinstance(updated, int) or isinstance(updated, bool):
            violations.append(Violation(
                "snapshot_bad_item", "snapshot", None,
                f"item {iid} updated_at {updated!r} is not epoch int"))
        for bid in it.get("blocked_by") or []:
            if bid == iid:
                violations.append(Violation(
                    "snapshot_self_blocked", "snapshot", None,
                    f"item {iid} blocked_by itself"))
    by_id = {it["id"]: it for it in items
             if isinstance(it.get("id"), str)}
    for it in items:
        for bid in it.get("blocked_by") or []:
            if bid not in by_id:
                violations.append(Violation(
                    "snapshot_unknown_blocker", "snapshot", None,
                    f"item {it.get('id')} blocked_by unknown item "
                    f"{bid}"))
    return violations


def _work_status(rows, direct_blockers=()):
    """Panel work status for one issue/PR from its board rows.

    Cancelled rows are not substantive (clerk rule) and never count.
    "blocked" is not re-derived here: it is exactly the item's
    canonical direct-blocker set (block_graph), passed in by
    build_snapshot -- cross-item blockers only, so an issue gated
    solely by its own rows is not blocked, and an issue with a
    live cross-item blocker is blocked even when one of its rows
    is marked doing (a stored row state never overrides an
    unresolved gate; the label and the page's depth dot read the
    same graph and cannot disagree). Owners of a blocked item
    are the owners of its open rows carrying a canonical blocker
    (a done row carrying the same gate names nobody: the rollup
    only reads open rows)
    (pool excluded, as before). Priority: blocked > doing >
    ready > awaiting_close > no_row.
    """
    live = [r for r in rows if r.get("board_state") != "cancelled"]
    if direct_blockers:
        gates = set(direct_blockers)
        owners = sorted({r.get("owner") for r in live
                         if r.get("board_state") != "done"
                         and r.get("owner") and r.get("owner") != "pool"
                         and gates.intersection(
                             r.get("blocked_by") or [])})
        return "blocked", owners
    doing = sorted({r.get("owner") for r in live
                    if r.get("board_state") == "doing" and r.get("owner")})
    if doing:
        return "doing", doing
    ready_owners = sorted({r.get("owner") for r in live
                           if r.get("board_state") == "ready"
                           and r.get("owner") and r.get("owner") != "pool"})
    if any(r.get("board_state") == "ready" for r in live):
        return "ready", ready_owners
    if live and all(r.get("board_state") == "done" for r in live):
        return "awaiting_close", []
    return "no_row", []


_SHORT_REPO_TO_FULL = {v: k for k, v in REPO_SHORT_NAMES.items()}
for _s in ("ops", "pings", "trpg", "btc", "exp", "math"):
    _SHORT_REPO_TO_FULL[_s] = f"by940528-sudo/muse-{_s}"
# Board refs use the repo registry's canonical short names
# (reporeg.py), which differ from the panel display names for the
# two sword-world repos: sw is by940528-sudo/sword-world-2-5
# (panel: sw2.5) and tssl is TSSL-ISI/sword-world-2-5-1 (panel:
# sw2.5.1). Without these, board rows for either repo parsed to
# repo="" and could never align with a snapshot item.
_SHORT_REPO_TO_FULL["sw"] = "by940528-sudo/sword-world-2-5"
_SHORT_REPO_TO_FULL["tssl"] = "TSSL-ISI/sword-world-2-5-1"
_REF_RE = re.compile(r"^(.+)#(\d+)$")


def board_item_from_tsv(row_id, text, known_ids):
    """Normalize one board/<id>.tsv (header + one row) to an item.

    blocked_by entries pointing at rows absent from the loaded set
    (already archived by the clerk) are dropped at this boundary:
    the panel must not die because the clerk archived a blocker.
    """
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if len(lines) < 2:
        return None
    header = lines[0].split("\t")
    row = dict(zip(header, lines[1].split("\t")))
    state = (row.get("state") or "").strip()
    ref = (row.get("ref") or "").strip()
    created = None
    m = re.search(r"created_at=(\d+)", row.get("meta") or "")
    if m:
        created = int(m.group(1))
    try:
        updated = int(row.get("updated") or 0)
    except ValueError:
        updated = 0
    if not updated:
        updated = created or 0
    blocked = []
    for tok in re.split(r"[,\s]+", (row.get("blocked_by") or "").strip()):
        if tok and f"board:{tok}" in known_ids:
            blocked.append(f"board:{tok}")
    repo, number = "", None
    rm = _REF_RE.match(ref)
    if rm and rm.group(1) in _SHORT_REPO_TO_FULL:
        repo = _SHORT_REPO_TO_FULL[rm.group(1)]
        number = int(rm.group(2))
    return {
        "id": f"board:{row_id}",
        "ref": ref or f"board:{row_id}",
        "kind": "board",
        "repo": repo,
        "number": number,
        "title": row.get("title") or "",
        "state": "closed" if state in ("done", "cancelled") else "open",
        "board_state": state,
        "created_at": created if created is not None else updated,
        "updated_at": updated,
        "blocked_by": blocked,
        "owner": (row.get("owner") or "").strip(),
        "mentions_bai0": mentions_bai0(row.get("title")),
        "url": "",
    }


def board_items_from_tsvs(tsvs):
    """{row_id: tsv_text} -> normalized board items."""
    known = {f"board:{rid}" for rid in tsvs}
    out = []
    for rid, text in tsvs.items():
        it = board_item_from_tsv(rid, text, known)
        if it:
            out.append(it)
    return out


def _canonical_ref(it):
    """Canonical panel ref for an item, alias-proof.

    Board rows carry the registry short name (sw#N / tssl#N) while
    issue/PR items carry the panel short name (sw2.5#N /
    sw2.5.1#N) for the same repo. build_snapshot already aligns
    the two via repo_ref(repo, number); the block graph must use
    the same key or alias-repo rows never roll up and same-issue
    self-edges survive. Items with a parsed repo/number go through
    repo_ref; a bare ref is normalized through the short-name
    table; anything else compares as-is.
    """
    if it.get("repo") and isinstance(it.get("number"), int):
        return repo_ref(it["repo"], it["number"])
    ref = it.get("ref") or ""
    m = _REF_RE.match(ref)
    if m and m.group(1) in _SHORT_REPO_TO_FULL:
        return repo_ref(_SHORT_REPO_TO_FULL[m.group(1)],
                        int(m.group(2)))
    return ref or it.get("id") or ""


def _rows_by_canonical_ref(items):
    """Board rows indexed by canonical ref (one key, no aliases)."""
    rows = {}
    for it in items:
        if it.get("kind") == "board" and it.get("ref"):
            rows.setdefault(_canonical_ref(it), []).append(it)
    return rows


def direct_blockers(item, by_id, rows_by_ref):
    """One item's direct blockers at the item level (ids, deduped).

    The canonical derivation the panel mirrors: an item's own open
    blocked_by, plus -- for an issue/PR -- the open blocked_by of
    every open board row under its ref (the item waits on its
    rows, its rows wait on these). A board row's blockers are its
    own blocked_by only: row-to-row gates are real sequencing.
    Excluded, for an issue/PR: a blocker that is the item itself
    or a board row under the item's own ref -- rows of one issue
    gating each other are internal sequencing, so an issue never
    appears in its own blocker set. ``rows_by_ref`` is keyed by
    _canonical_ref (block_graph and check_block_graph build it
    that way); the same-issue comparison is canonical too.
    """
    out = []
    seen = set()
    item_ref = _canonical_ref(item)

    def add(bid):
        target = by_id.get(bid)
        if target is None or target.get("state") != "open":
            return
        if bid in seen or bid == item.get("id"):
            return
        if item.get("kind") in ("issue", "pull") \
                and target.get("kind") == "board" \
                and _canonical_ref(target) == item_ref:
            return
        seen.add(bid)
        out.append(bid)

    for bid in item.get("blocked_by") or []:
        add(bid)
    if item.get("kind") in ("issue", "pull"):
        for row in rows_by_ref.get(item_ref, []):
            if row.get("state") != "open":
                continue
            for bid in row.get("blocked_by") or []:
                add(bid)
    return out


def block_graph(items):
    """id -> direct blocker ids for every item (one derivation)."""
    by_id = {it["id"]: it for it in items}
    rows_by_ref = _rows_by_canonical_ref(items)
    return {it["id"]: direct_blockers(it, by_id, rows_by_ref)
            for it in items}


def block_depths(graph):
    """id -> blocked depth over the canonical graph.

    0 with no direct blockers, else 1 + the deepest blocker's
    depth -- the one number the panel's dot color reads (green 0
    / yellow 1 / red >= 2) and the equivalence the work_status
    label must satisfy (blocked exactly when depth > 0).
    Memoized longest path; a back-edge on a cyclic graph (a data
    error check_block_graph reports) counts 0, so a bad graph
    degrades the number instead of hanging the round.
    """
    depths = {}
    visiting = set()

    def depth(node):
        if node in depths:
            return depths[node]
        if node in visiting:
            return 0
        visiting.add(node)
        blockers = graph.get(node) or []
        value = 0
        if blockers:
            value = 1 + max(depth(b) if b in graph else 0
                            for b in blockers)
        visiting.discard(node)
        depths[node] = value
        return value

    for node in graph:
        depth(node)
    return depths


def check_block_graph(items, graph=None):
    """Publish-gate invariant over the item-level blocked graph.

    Two properties, both error severity (the payload still
    publishes with the violations as its warnings marker; error
    severity is the team/agent-facing signal, per the ops#872
    grading):
    - No item appears in its own blocker set. Judged directly on
      the derived set (the blocker is the item itself, or a board
      row whose canonical ref equals the item's), so a derivation
      regression that invents a self-edge the raw fields never
      contained is still caught; the raw fields (the item's own
      blocked_by and its rows' blocked_by) are re-inspected as a
      redundant second pass.
    - The derived graph is acyclic. A cycle means board rows gate
      each other in a loop (possibly through an issue's rollup);
      the detail names one cycle path.
    ``graph`` may be supplied by tests to exercise the checker
    itself; production callers let it derive via block_graph().
    """
    violations = []
    by_id = {it["id"]: it for it in items}
    if graph is None:
        graph = block_graph(items)
    rows_by_ref = _rows_by_canonical_ref(items)
    for it in items:
        derived = set(graph.get(it["id"], []))
        item_ref = _canonical_ref(it)
        flagged = set()
        # Direct judgement on the derived set: a blocker that is
        # the item itself, or a board row of the same canonical
        # ref, is a self-block even when no raw field carries
        # that edge (a derivation regression inventing it must
        # not slip through because the raw pass finds nothing).
        for bid in derived:
            target = by_id.get(bid)
            if bid == it["id"] or (
                    target is not None
                    and it.get("kind") in ("issue", "pull")
                    and target.get("kind") == "board"
                    and _canonical_ref(target) == item_ref):
                flagged.add(bid)
                violations.append(Violation(
                    "snapshot_self_blocked", "snapshot", None,
                    f"item {it['id']} has itself in its derived "
                    f"blocker set via {bid}"))
        raw = list(it.get("blocked_by") or [])
        if it.get("kind") in ("issue", "pull"):
            for row in rows_by_ref.get(item_ref, []):
                if row.get("state") == "open":
                    raw.extend(row.get("blocked_by") or [])
        for bid in raw:
            if bid in flagged:
                continue
            target = by_id.get(bid)
            if target is None:
                continue
            self_edge = bid == it["id"] or (
                it.get("kind") in ("issue", "pull")
                and target.get("kind") == "board"
                and _canonical_ref(target) == item_ref)
            if self_edge and bid in derived:
                violations.append(Violation(
                    "snapshot_self_blocked", "snapshot", None,
                    f"item {it['id']} has itself in its derived "
                    f"blocker set via {bid}"))
    color = {}
    stack = []
    reported = set()

    def visit(node):
        color[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            if nxt not in graph:
                continue
            if color.get(nxt) == 1:
                cycle = stack[stack.index(nxt):]
                pivot = cycle.index(min(cycle))
                key = tuple(cycle[pivot:] + cycle[:pivot])
                if key not in reported:
                    reported.add(key)
                    violations.append(Violation(
                        "snapshot_blocked_cycle", "snapshot", None,
                        "blocked cycle: "
                        + " -> ".join(cycle + [nxt])))
            elif color.get(nxt, 0) == 0:
                visit(nxt)
        stack.pop()
        color[node] = 2

    for node in graph:
        if color.get(node, 0) == 0:
            visit(node)
    return violations


def _issue_titles(items):
    """(repo, number) and canonical ref -> title for open
    issue/PR items: the one title a board row under that ref
    publishes (see module docstring)."""
    by_key, by_ref = {}, {}
    for it in items:
        if it.get("kind") not in ("issue", "pull"):
            continue
        if it.get("state") != "open":
            continue
        title = it.get("title") or ""
        if it.get("repo") and isinstance(it.get("number"), int):
            by_key[(it["repo"], it["number"])] = title
        by_ref[_canonical_ref(it)] = title
    return by_key, by_ref


def _published_title(item, issue_titles):
    """(title, row_title) for one published item. Board rows
    resolving to an open issue/PR publish that issue's title
    verbatim; their own instruction text rides in row_title.
    Every other item publishes its own title, row_title empty
    (board rows without a resolvable ref: both fields own)."""
    own = item.get("title") or ""
    if item.get("kind") != "board":
        return own, ""
    by_key, by_ref = issue_titles
    resolved = None
    if item.get("repo") and isinstance(item.get("number"), int):
        resolved = by_key.get((item["repo"], item["number"]))
    if resolved is None:
        resolved = by_ref.get(_canonical_ref(item))
    if resolved is None:
        return own, own
    return resolved, own


def check_title_consistency(items):
    """Published-list invariant: every board row resolving to an
    open issue/PR in the same list carries that issue's title
    verbatim, so a nested rendering (blocker sub-item) and the
    plain list entry for the issue cannot disagree. Returns
    problem strings; empty means consistent."""
    issue_titles = _issue_titles(items)
    problems = []
    for it in items:
        if it.get("kind") != "board":
            continue
        title, _ = _published_title(
            {**it, "title": it.get("row_title") or it.get("title")},
            issue_titles)
        if (it.get("title") or "") != title:
            problems.append(
                f"{it.get('id')} title {it.get('title')!r} != "
                f"ref issue title {title!r} (nested and plain "
                f"renderings of one issue must agree verbatim)")
    return problems



def build_snapshot(items, generated_at):
    """(snapshot, violations); snapshot is None when violations exist.

    Everything published is filtered/counted from the one output item
    list in this single pass, so counts, badges, metric id lists and
    nested blocked_by ids cannot disagree with the list itself.
    """
    generated_at = int(generated_at)
    violations = _validate(items)
    if violations:
        return None, violations
    by_id = {it["id"]: it for it in items}
    rows_by_ref = {}
    for b in items:
        if b.get("kind") != "board":
            continue
        if b.get("ref"):
            rows_by_ref.setdefault(b["ref"], []).append(b)
        # Align on the same key the issue/PR side computes: board
        # refs carry the registry short name (sw#N / tssl#N) while
        # item_ref uses the panel short name (sw2.5#N / sw2.5.1#N),
        # so also index each board row under repo_ref(repo, number)
        # derived from its parsed repo/number. Same function, same
        # shape -- the two sides cannot drift apart again.
        if b.get("repo") and isinstance(b.get("number"), int):
            canonical = repo_ref(b["repo"], b["number"])
            if canonical != b.get("ref"):
                rows_by_ref.setdefault(canonical, []).append(b)
    # The one blocked graph for the whole snapshot: work_status
    # reads it, so the label and the page's dot can never diverge
    # again (ops#858).
    graph = block_graph(items)
    issue_titles = _issue_titles(items)
    out = []
    for it in items:
        if it["state"] != "open":
            continue  # closed items resolve blockers, never publish
        open_blockers = [bid for bid in it.get("blocked_by") or []
                         if by_id[bid]["state"] == "open"]
        # True naming only: a board row owned by bai0. Title/body
        # mentions on issues/PRs/rows do not count (see module doc).
        named_bai0 = (it["kind"] == "board"
                      and it.get("owner") == "bai0")
        item_ref = (repo_ref(it["repo"], it["number"])
                    if it.get("repo") and isinstance(
                        it.get("number"), int) else it["id"])
        work_status, work_owners = "", []
        if it["kind"] in ("issue", "pull"):
            work_status, work_owners = _work_status(
                rows_by_ref.get(item_ref, []),
                graph.get(it["id"], ()))
        title, row_title = _published_title(it, issue_titles)
        out.append({
            "id": it["id"],
            "ref": it.get("ref") or item_ref,
            "kind": it["kind"],
            "repo": it.get("repo") or "",
            "repo_short": repo_short_name(it.get("repo") or ""),
            "number": it.get("number"),
            "title": title,
            "row_title": row_title,
            "state": "open",
            "owner": it.get("owner") or "",
            "created_at": it.get("created_at"),
            "updated_at": it["updated_at"],
            "url": it.get("url") or "",
            "blocked_by": open_blockers,
            "blocked": bool(open_blockers),
            "mentions_bai0": named_bai0,
            "board_state": it.get("board_state") or "",
            "work_status": work_status,
            "work_owners": work_owners,
        })
    out.sort(key=lambda x: (x["kind"], x["repo"],
                            x["number"] if isinstance(
                                x["number"], int) else 0, x["id"]))
    bai0_ids = [x["id"] for x in out if x["mentions_bai0"]]
    snapshot = {
        "generated_at": generated_at,
        "items": out,
        "counts": {
            "open_issues": sum(1 for x in out if x["kind"] == "issue"),
            "open_pulls": sum(1 for x in out if x["kind"] == "pull"),
            "board_rows": sum(1 for x in out if x["kind"] == "board"),
            "blocked": sum(1 for x in out if x["blocked"]),
            "bai0_mentions": len(bai0_ids),
        },
        # Per-repo partition of the same output list (ops#845:
        # sw2.5.1 gets its own section; counts = filtered lengths,
        # never a second computation).
        "counts_by_repo": {
            repo: {
                "repo_short": repo_short_name(repo),
                "open_issues": sum(
                    1 for x in out
                    if x["repo"] == repo and x["kind"] == "issue"),
                "open_pulls": sum(
                    1 for x in out
                    if x["repo"] == repo and x["kind"] == "pull"),
            }
            for repo in sorted({x["repo"] for x in out if x["repo"]})
        },
        "bai0_mention_ids": bai0_ids,
    }
    return snapshot, []


def _parse_iso_epoch(text):
    dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def github_issue_item(repo, raw):
    """Normalize one GitHub issue/PR object into a snapshot item."""
    number = raw["number"]
    return {
        "id": f"{repo}#{number}",
        "ref": repo_ref(repo, number),
        "kind": "pull" if raw.get("pull_request") else "issue",
        "repo": repo,
        "number": number,
        "title": raw.get("title") or "",
        "state": raw.get("state") or "open",
        "created_at": _parse_iso_epoch(raw["created_at"]),
        "updated_at": _parse_iso_epoch(raw["updated_at"]),
        "blocked_by": [],
        "owner": (raw.get("user") or {}).get("login") or "",
        "mentions_bai0": mentions_bai0(raw.get("title"),
                                       raw.get("body")),
        "url": raw.get("html_url") or "",
    }


def fetch_github_items(fetcher, repos, fetchers_by_repo=None):
    """Open issues+PRs for each repo. fetcher(path)->(status, payload).

    The issues endpoint returns PRs too (pull_request key), so one
    paginated pass per repo yields both kinds from one list -- the
    same single-source rule as the snapshot itself. A failed page is
    a program-side error, never a silently truncated snapshot.
    fetchers_by_repo optionally routes individual repos (the org
    repo, ops#845) through their own credential channel; unlisted
    repos use the default fetcher. Read-only either way.
    """
    fetchers_by_repo = fetchers_by_repo or {}
    items = []
    for repo in repos:
        repo_fetcher = fetchers_by_repo.get(repo, fetcher)
        page = 1
        while True:
            path = (f"/repos/{repo}/issues?state=open"
                    f"&per_page=100&page={page}")
            status, payload = repo_fetcher(path)
            if status != 200:
                raise ValueError(f"{repo} issues page {page}: "
                                 f"status {status}")
            if isinstance(payload, (bytes, str)):
                payload = json.loads(payload)
            items.extend(github_issue_item(repo, raw) for raw in payload)
            if len(payload) < 100:
                break
            page += 1
    return items


def fetch_all_github_items(repos, org_repos=ORG_REPOS,
                           fetcher_factory=None):
    """Snapshot items for personal repos + org repos, one wiring.

    The single place that joins ORG_REPOS into the repo list and
    routes them through ORG_AUTH_SPEC: every entry point (this
    module's CLI, the host round in run.py) must call this instead
    of assembling fetch_github_items arguments itself -- assembling
    it per entry point is how the host round shipped without the
    org channel (ops#810 acceptance defect, comment 7924060358).
    Org repos already listed in ``repos`` are fetched once, still
    through the org channel. ``org_repos=()`` disables the channel.
    fetcher_factory(auth_spec) -> fetcher; default is
    default_fetcher (defined below, resolved at call time).
    """
    repos = list(repos or [])
    org_repos = list(org_repos or [])
    all_repos = repos + [r for r in org_repos if r not in repos]
    if not all_repos:
        return []
    factory = fetcher_factory or default_fetcher
    return fetch_github_items(
        factory(), all_repos,
        fetchers_by_repo={r: factory(ORG_AUTH_SPEC)
                          for r in org_repos})


def load_items_file(path):
    """Snapshot input items from a JSON file (list, or {items: [...]}).

    Board rows enter through this boundary as normalized items; the
    wiring that produces them from the live board lands with the
    cutover step (5/5), like record_call wiring in step 1/5.
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data["items"] if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError(f"{path}: items is not a list")
    return items


def default_fetcher(auth_spec="surrogate:custom.github"):
    """GET through the existing transport, auth by spec (no token here)."""
    from gh.transport import request_raw

    def fetch(path):
        status, _headers, payload = request_raw(
            "GET", path, auth=auth_spec,
            headers={"If-None-Match": "gitmonitor-no-cache"})
        return status, payload

    return fetch


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Git monitor snapshot (by940528-sudo/muse-ops#810 "
                    "DESIGN.md section 8). Prints the snapshot JSON; "
                    "violations go to stderr and exit is 1.")
    parser.add_argument("--repos", default="",
                        help="comma-separated owner/repo list")
    parser.add_argument(
        "--org-repos", default=",".join(ORG_REPOS),
        help="comma-separated org repos fetched read-only through "
             "the org credential channel (ops#845); empty disables")
    parser.add_argument("--items-json",
                        help="normalized items JSON (e.g. board rows)")
    parser.add_argument("--generated-at", type=int)
    args = parser.parse_args(argv)
    items = []
    repos = [r for r in args.repos.split(",") if r]
    org_repos = [r for r in args.org_repos.split(",") if r]
    if repos or org_repos:
        items.extend(fetch_all_github_items(repos, org_repos))
    if args.items_json:
        items.extend(load_items_file(args.items_json))
    generated_at = int(time.time()) if args.generated_at is None \
        else args.generated_at
    snapshot, violations = build_snapshot(items, generated_at)
    if violations:
        for v in violations:
            print(f"violation {v.code}: {v.detail}", file=sys.stderr)
        return 1
    print(json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
