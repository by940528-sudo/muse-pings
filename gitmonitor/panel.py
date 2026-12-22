"""Panel view derivation + alignment check (by940528-sudo/muse-ops#810).

Implementation step 4/5 (board row 6714), DESIGN.md section 6: the
panel page (panel.html, beside this module) reads only the published
payload. Every number the page shows for a switch combination --
curve, pie, counts, list -- is derived here from that one payload in
one pass, and the page's script mirrors this same derivation, so no
two places on the page can disagree (requirement 7).

Switches, three groups in one row (requirement 3): pool
(members/clerk; org is reserved/disabled per decide row 6915, is
not in the payload, and never enters either view), cycles (8/1, a slice of the window list,
default 8), dimension (actor/category, two cuts of the same stamps).
The unattributed residual is always its own pie slice and legend
entry, even when zero (requirement 5).

check_alignment() is the acceptance gate for step 4/5: it walks all
2x2x2 combinations of a real published payload and verifies curve,
pie, counts and list against each other and against the payload
fields. It reports problems; it never repairs numbers. Error-grade
violations never reach the page (publish gate, step 2/5); warning-
grade violations (ops#872 graded over-total) publish inside the
payload "warnings" list and the page renders that error-state
marker verbatim.
"""
from __future__ import annotations

import json
import sys

from .snapshot import block_depths, block_graph, check_block_graph

PAGE_POOLS = ("members", "clerk")  # org reserved: no payload, no view
CYCLES = (8, 1)
DIMENSIONS = ("actor", "category")
_DIM_FIELD = {"actor": "by_actor", "category": "by_category"}
UNATTRIBUTED = "unattributed"


def select_windows(payload, pool, cycles):
    """The last `cycles` windows of one pool: a slice, not a recompute."""
    if pool not in PAGE_POOLS:
        raise ValueError(f"pool {pool!r} is not a page pool {PAGE_POOLS}")
    if cycles not in CYCLES:
        raise ValueError(f"cycles {cycles!r} not in {CYCLES}")
    windows = payload["pools"][pool]["windows"]
    return windows[-cycles:] if windows else []


def view(payload, pool, cycles, dimension):
    """One switch combination, derived once from the payload.

    Curve: the selected windows' published segments verbatim (one
    joined line per window, shaped at publish time per ops#887).
    Pie: the
    dimension's attribution summed over the selected windows, plus
    the unattributed residual as its own always-present slice.
    Counts: totals summed from the same selected windows. List: the
    snapshot items and counts of the same payload (pool/cycle/
    dimension switches do not re-filter the list; its counts are the
    published counts, checked against the list itself).
    """
    if dimension not in DIMENSIONS:
        raise ValueError(f"dimension {dimension!r} not in {DIMENSIONS}")
    windows = select_windows(payload, pool, cycles)
    field = _DIM_FIELD[dimension]
    pie = {}
    for w in windows:
        for key, value in w[field].items():
            pie[key] = pie.get(key, 0) + value
    unattributed = sum(w["unattributed"] for w in windows)
    pie[UNATTRIBUTED] = unattributed  # always present, even when 0
    total = sum(w["total"] for w in windows)
    snapshot = payload.get("snapshot") or {"items": [], "counts": {}}
    return {
        "pool": pool,
        "cycles": cycles,
        "dimension": dimension,
        "generated_at": payload["generated_at"],
        "last_reading_at": payload["pools"][pool]["last_reading_at"],
        "windows": windows,
        "curve": [{"reset_at": w["reset_at"], "start": w["start"],
                   "total": w["total"], "segments": w["segments"]}
                  for w in windows],
        "pie": dict(sorted(pie.items())),
        "counts": {
            "windows": len(windows),
            "total": total,
            "attributed": total - unattributed,
            "unattributed": unattributed,
        },
        "list": snapshot["items"],
        "list_counts": snapshot["counts"],
        "warnings": payload.get("warnings") or [],
    }


def _check_snapshot(payload, problems):
    snap = payload.get("snapshot")
    if snap is None:
        return  # usage-only payload; list alignment is vacuous
    items = snap["items"]
    ids = {x["id"] for x in items}
    expected = {
        "open_issues": sum(1 for x in items if x["kind"] == "issue"),
        "open_pulls": sum(1 for x in items if x["kind"] == "pull"),
        "board_rows": sum(1 for x in items if x["kind"] == "board"),
        "blocked": sum(1 for x in items if x["blocked"]),
        "stale_issues": sum(1 for x in items if x["stale"]),
        "bai0_mentions": sum(1 for x in items if x["mentions_bai0"]),
    }
    for key, value in expected.items():
        if snap["counts"].get(key) != value:
            problems.append(
                f"snapshot count {key}={snap['counts'].get(key)} "
                f"!= list filter {value}")
    if snap["stale_issue_ids"] != [x["id"] for x in items if x["stale"]]:
        problems.append("stale_issue_ids != stale-flagged list items")
    if snap["bai0_mention_ids"] != [x["id"] for x in items
                                     if x["mentions_bai0"]]:
        problems.append("bai0_mention_ids != flagged list items")
    for x in items:
        if x["state"] != "open":
            problems.append(f"snapshot publishes non-open item {x['id']}")
        if x["blocked"] != bool(x["blocked_by"]):
            problems.append(f"{x['id']} blocked flag != blocked_by list")
        for bid in x["blocked_by"]:
            if bid not in ids:
                problems.append(
                    f"{x['id']} blocked_by {bid} not in top-level list "
                    f"(closed or unknown blocker must not block)")
    # Item-level blocked graph (snapshot.py canonical derivation):
    # no item in its own derived blocker set, no cycle. The page
    # renders exactly this graph, so a problem here is a problem
    # on the page.
    for v in check_block_graph(items):
        problems.append(f"snapshot block graph: {v.detail}")
    # Label/dot consistency: work_status "blocked" must be exactly
    # "blocked depth > 0" over the same graph. The page shows the
    # label only at depth 0 and the dot always, so a payload whose
    # label claims blocked at depth 0 (ops#858) renders a direct
    # contradiction; flag it here instead of on the user's phone.
    depths = block_depths(block_graph(items))
    for x in items:
        if x["kind"] in ("issue", "pull"):
            depth = depths.get(x["id"], 0)
            if (x["work_status"] == "blocked") != (depth > 0):
                problems.append(
                    f"{x['id']} work_status {x['work_status']!r} "
                    f"disagrees with blocked depth {depth}")


def check_alignment(payload):
    """All-combination alignment problems; empty list means aligned.

    For every pool x cycles x dimension: pie slices (incl. the
    unattributed slice) sum to the count total; attributed +
    unattributed = total; each curve window's segment maximum equals
    that window's published total and its first point is the window
    start at 0; the 1-cycle view is exactly the last window of the
    8-cycle view; actor and category pies attribute the same sum.
    """
    problems = []
    if payload.get("schema") != 1:
        problems.append(f"schema {payload.get('schema')!r} != 1")
    for pool in PAGE_POOLS:
        if pool not in payload.get("pools", {}):
            problems.append(f"payload missing page pool {pool}")
            continue
        views = {(c, d): view(payload, pool, c, d)
                 for c in CYCLES for d in DIMENSIONS}
        for (cycles, dim), v in sorted(views.items()):
            tag = f"{pool}/{cycles}/{dim}"
            if sum(v["pie"].values()) != v["counts"]["total"]:
                problems.append(
                    f"{tag} pie sum {sum(v['pie'].values())} "
                    f"!= total {v['counts']['total']}")
            if UNATTRIBUTED not in v["pie"]:
                problems.append(f"{tag} pie missing unattributed slice")
            if (v["counts"]["attributed"]
                    + v["counts"]["unattributed"]
                    != v["counts"]["total"]):
                problems.append(f"{tag} attributed+unattributed != total")
            if v["counts"]["unattributed"] < 0 and not any(
                    w.get("pool") == pool
                    and w.get("code") in ("attribution_over_total",
                                          "unattributed_negative")
                    for w in payload.get("warnings") or []):
                # Negative residual is publishable only with its
                # gate marker in the payload (ops#872); an unmarked
                # negative is a silent inconsistency.
                problems.append(f"{tag} unattributed negative")
            for line in v["curve"]:
                points = [p for seg in line["segments"] for p in seg]
                if not points or points[0] != [line["start"], 0]:
                    problems.append(
                        f"{tag} window {line['reset_at']} curve does "
                        f"not start at (start, 0)")
                if points and max(p[1] for p in points) != line["total"]:
                    problems.append(
                        f"{tag} window {line['reset_at']} curve max "
                        f"!= total {line['total']}")
                for seg in line["segments"]:
                    ts = [p[0] for p in seg]
                    if ts != sorted(ts):
                        problems.append(
                            f"{tag} window {line['reset_at']} segment "
                            f"not time-ordered")
        for dim in DIMENSIONS:
            one, eight = views[(1, dim)], views[(8, dim)]
            if eight["windows"] and (
                    one["windows"] != eight["windows"][-1:]):
                problems.append(
                    f"{pool}/{dim} 1-cycle view is not the last "
                    f"window of the 8-cycle view")
        for cycles in CYCLES:
            a = views[(cycles, "actor")]["counts"]["attributed"]
            c = views[(cycles, "category")]["counts"]["attributed"]
            if a != c:
                problems.append(
                    f"{pool}/{cycles} actor attributed {a} "
                    f"!= category attributed {c}")
    _check_snapshot(payload, problems)
    return problems


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Git monitor panel alignment check "
                    "(by940528-sudo/muse-ops#810 step 4/5).")
    parser.add_argument("--payload", required=True,
                        help="published payload JSON file")
    args = parser.parse_args(argv)
    with open(args.payload, encoding="utf-8") as f:
        payload = json.load(f)
    problems = check_alignment(payload)
    table = []
    for pool in PAGE_POOLS:
        for cycles in CYCLES:
            for dim in DIMENSIONS:
                v = view(payload, pool, cycles, dim)
                table.append({
                    "pool": pool, "cycles": cycles, "dimension": dim,
                    "windows": v["counts"]["windows"],
                    "total": v["counts"]["total"],
                    "attributed": v["counts"]["attributed"],
                    "unattributed": v["counts"]["unattributed"],
                    "pie_slices": len(v["pie"]),
                    "list_items": len(v["list"]),
                })
    print(json.dumps({"aligned": not problems, "problems": problems,
                      "combinations": table},
                     ensure_ascii=False, sort_keys=True))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
