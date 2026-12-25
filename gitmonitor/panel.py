"""Panel view derivation + alignment check (by940528-sudo/muse-ops#810,
merged-pool view by by940528-sudo/muse-ops#910).

Implementation step 4/5 (board row 6714), DESIGN.md section 6: the
panel page (panel.html, beside this module) reads only the published
payload. Every number the page shows for a switch combination --
curve, pie, counts, list -- is derived here from that one payload in
one pass, and the page's script mirrors this same derivation, so no
two places on the page can disagree (requirement 7).

Single-pool view (ops#914, superseding the ops#910 display
merge): the payload carries one "account" pool whose windows
were merged at aggregation -- same counter, samples unioned,
total the maximum, never added, org-channel stamps excluded.
Merged windows split into lanes by reset offset (normally two
lanes, one chart each, titled by the lane's latest reset
minute). Cycles "8" means windows resetting within the last 8
hours, "1" means each lane's current unreset window. One pie
covers every window in both charts; every published window
satisfies by_actor + unattributed = total with unattributed
>= 0, and the alignment check enforces exactly that. Legacy
pre-single-pool payloads (members/clerk, ops#913 read side) are
still rendered by merging the two legacy pools -- but only when
no "account" pool is present: account already contains both
sources, so reading legacy beside it would double-count. The
alignment check stays strict for published payloads (schema 2,
exactly {account}); the legacy path is view-only transition.
"""
from __future__ import annotations

import json
import sys

from .snapshot import (
    block_depths,
    block_graph,
    check_block_graph,
    check_title_consistency,
)

PAGE_POOLS = ("account",)  # single pool (ops#914); org never counted
LEGACY_PAGE_POOLS = ("members", "clerk")  # pre-913 payloads only


def _page_pools(payload):
    """Pool entries to render: account when present, else the
    legacy members/clerk pair (merged by merge_windows). Never
    both -- account already contains both sources, so reading
    legacy beside it would double-count attribution (ops#913)."""
    pools = payload.get("pools", {})
    if pools.get("account") is not None:
        return [pools["account"]]
    return [pools[p] for p in LEGACY_PAGE_POOLS
            if pools.get(p) is not None]
CYCLES = (8, 1)
DIMENSIONS = ("actor", "category")
_DIM_FIELD = {"actor": "by_actor", "category": "by_category"}
UNATTRIBUTED = "unattributed"
MERGE_RESET_TOLERANCE = 5  # seconds; same counter, same reset moment


def _add_into(a, b):
    out = dict(a)
    for key, value in b.items():
        out[key] = out.get(key, 0) + value
    return out


def merge_windows(windows, now):
    """Merge same-reset windows across pools (same counter).

    Samples union by timestamp keeping the maximum used (one
    counter read from two pools), replayed as a running maximum so
    the merged line never goes backwards; total is the maximum of
    the group, never the sum; attribution sums across pools (each
    stamp was bound to the credential actually used). The raw
    unattributed residual may go negative when attribution exceeds
    the sampled total -- kept raw here, clamped only at the pie.
    """
    groups = []
    for w in sorted(windows, key=lambda w: w["reset_at"]):
        if groups and w["reset_at"] - groups[-1][0]["reset_at"] \
                <= MERGE_RESET_TOLERANCE:
            groups[-1].append(w)
        else:
            groups.append([w])
    merged = []
    for group in groups:
        start, reset_at = group[0]["start"], group[0]["reset_at"]
        by_time = {}
        for w in group:
            for seg in w["segments"]:
                for t, used in seg:
                    if t <= start or t >= reset_at:
                        continue  # start point / padded end point
                    by_time[t] = max(used, by_time.get(t, 0))
        top = 0
        points = [[start, 0]]
        for t in sorted(by_time):
            top = max(top, by_time[t])
            points.append([t, top])
        if reset_at <= now:
            points.append([reset_at, top])
        total = max(w["total"] for w in group)
        by_actor, by_category = {}, {}
        for w in group:
            by_actor = _add_into(by_actor, w["by_actor"])
            by_category = _add_into(by_category, w["by_category"])
        identities = {w.get("counter") for w in group
                      if w.get("counter") in ("a", "b")}
        merged.append({
            "start": start, "reset_at": reset_at, "total": total,
            "counter": identities.pop() if len(identities) == 1
            else None,
            "by_actor": by_actor, "by_category": by_category,
            "segments": [points],
            "unattributed": total - sum(by_actor.values()),
        })
    return merged


def assign_lanes(windows):
    """Split merged windows into non-overlapping reset lanes.

    A window joins the lane whose last reset it starts at/after
    (60s slack), preferring the lane whose reset minute-of-hour is
    closest to its own; otherwise it opens a new lane. Input must
    be sorted by reset_at (merge_windows output is).
    """
    def dist(a, b):
        d = abs(a - b) % 3600
        return min(d, 3600 - d)

    last = []
    out = []
    for w in windows:
        lane = -1
        for i, r in enumerate(last):
            if w["start"] >= r - 60 and (
                    lane < 0
                    or dist(r, w["reset_at"]) < dist(last[lane],
                                                      w["reset_at"])):
                lane = i
        if lane < 0:
            lane = len(last)
            last.append(w["reset_at"])
        else:
            last[lane] = w["reset_at"]
        out.append({**w, "lane": lane})
    return out


def select_windows(payload, cycles):
    """Merged, laned windows for one cycles setting.

    "8" = reset within the last 8 hours; "1" = each lane's current
    unreset window. `now` is the payload generation time, so the
    view is a pure function of the payload.
    """
    if cycles not in CYCLES:
        raise ValueError(f"cycles {cycles!r} not in {CYCLES}")
    now = payload.get("generated_at") or 0
    pools = _page_pools(payload)
    all_windows = assign_lanes(merge_windows(
        [w for p in pools for w in p["windows"]], now))
    start_from = now - 8 * 3600 if cycles == 8 else now
    return [w for w in all_windows if w["reset_at"] > start_from]


def view(payload, cycles, dimension):
    """One switch combination, derived once from the payload.

    Curve: one lane group per reset lane, each window's merged
    segment verbatim. Pie: the dimension's attribution summed over
    every selected window in both lanes, plus the unattributed
    residual (clamped at zero per window) as its own
    always-present slice. Counts sum the same selected windows.
    List: the snapshot items and counts of the same payload.
    """
    if dimension not in DIMENSIONS:
        raise ValueError(f"dimension {dimension!r} not in {DIMENSIONS}")
    windows = select_windows(payload, cycles)
    field = _DIM_FIELD[dimension]
    pie = {}
    for w in windows:
        for key, value in w[field].items():
            pie[key] = pie.get(key, 0) + value
    attributed = sum(pie.values())
    unattributed = sum(max(0, w["unattributed"]) for w in windows)
    pie[UNATTRIBUTED] = unattributed  # always present, even when 0
    total = sum(w["total"] for w in windows)
    lanes = []
    for lane in sorted({w["lane"] for w in windows}):
        lane_windows = [w for w in windows if w["lane"] == lane]
        lanes.append({
            "lane": lane,
            "reset_at": lane_windows[-1]["reset_at"],
            "windows": lane_windows,
            "curve": [{"reset_at": w["reset_at"], "start": w["start"],
                       "total": w["total"], "segments": w["segments"]}
                      for w in lane_windows],
        })
    pools = _page_pools(payload)
    snapshot = payload.get("snapshot") or {"items": [], "counts": {}}
    return {
        "cycles": cycles,
        "dimension": dimension,
        "generated_at": payload["generated_at"],
        "last_reading_at": max(
            (p["last_reading_at"] for p in pools), default=None),
        "windows": windows,
        "lanes": lanes,
        "pie": dict(sorted(pie.items())),
        "counts": {
            "windows": len(windows),
            "total": total,
            "attributed": attributed,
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
        "bai0_mentions": sum(1 for x in items if x["mentions_bai0"]),
    }
    for key, value in expected.items():
        if snap["counts"].get(key) != value:
            problems.append(
                f"snapshot count {key}={snap['counts'].get(key)} "
                f"!= list filter {value}")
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
    for v in check_block_graph(items):
        problems.append(f"snapshot block graph: {v.detail}")
    for problem in check_title_consistency(items):
        problems.append(f"snapshot title consistency: {problem}")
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

    For every cycles x dimension over the merged view: pie slices
    (incl. the clamped unattributed slice) sum to attributed +
    unattributed; counts total is the sum of merged window totals;
    each curve window starts at (start, 0), is time-ordered and
    its segment maximum equals the window total; a merged window
    with negative raw unattributed needs the payload warnings gate
    marker. The 8 setting holds only windows resetting within the
    last 8 hours, the 1 setting at most one unreset window per
    lane and a subset of the 8 setting; actor and category pies
    attribute the same sum.
    """
    problems = []
    if payload.get("schema") != 2:
        problems.append(f"schema {payload.get('schema')!r} != 2")
    for pool in PAGE_POOLS:
        if pool not in payload.get("pools", {}):
            problems.append(f"payload missing page pool {pool}")
    extra = set(payload.get("pools", {})) - set(PAGE_POOLS)
    if extra:
        problems.append(
            f"payload carries non-single pools {sorted(extra)}")
    for pool in PAGE_POOLS:
        for w in payload.get("pools", {}).get(pool, {}).get(
                "windows", []):
            if sum(w["by_actor"].values()) + w["unattributed"] \
                    != w["total"]:
                problems.append(
                    f"window {w['reset_at']} by_actor sum + "
                    f"unattributed != total {w['total']}")
            if w["unattributed"] < 0:
                problems.append(
                    f"window {w['reset_at']} unattributed "
                    f"{w['unattributed']} < 0 published")
    if problems:
        return problems
    now = payload.get("generated_at") or 0
    views = {(c, d): view(payload, c, d)
             for c in CYCLES for d in DIMENSIONS}
    for (cycles, dim), v in sorted(views.items()):
        tag = f"{cycles}/{dim}"
        if sum(v["pie"].values()) != (
                v["counts"]["attributed"]
                + v["counts"]["unattributed"]):
            problems.append(
                f"{tag} pie sum {sum(v['pie'].values())} != "
                f"attributed+unattributed "
                f"{v['counts']['attributed'] + v['counts']['unattributed']}")
        if UNATTRIBUTED not in v["pie"]:
            problems.append(f"{tag} pie missing unattributed slice")
        if v["counts"]["total"] != sum(
                w["total"] for w in v["windows"]):
            problems.append(f"{tag} counts total != window totals")
        over = [w for w in v["windows"] if w["unattributed"] < 0]
        if over and not any(
                w.get("code") in ("attribution_over_total",
                                  "unattributed_negative")
                for w in payload.get("warnings") or []):
            problems.append(
                f"{tag} unattributed negative on merged window(s) "
                f"{[w['reset_at'] for w in over]} without gate marker")
        for lane in v["lanes"]:
            for line in lane["curve"]:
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
    eight = views[(8, "actor")]["windows"]
    one = views[(1, "actor")]["windows"]
    if any(w["reset_at"] <= now - 8 * 3600 for w in eight):
        problems.append("8 view holds a window resetting over "
                        "8 hours ago")
    if any(w["reset_at"] <= now for w in one):
        problems.append("1 view holds an already-reset window")
    lanes_one = [w["lane"] for w in one]
    if len(lanes_one) != len(set(lanes_one)):
        problems.append("1 view holds two windows of one lane")
    eight_keys = {(w["lane"], w["reset_at"]) for w in eight}
    if any((w["lane"], w["reset_at"]) not in eight_keys for w in one):
        problems.append("1 view window missing from 8 view")
    for cycles in CYCLES:
        a = views[(cycles, "actor")]["counts"]["attributed"]
        c = views[(cycles, "category")]["counts"]["attributed"]
        if a != c:
            problems.append(
                f"{cycles} actor attributed {a} "
                f"!= category attributed {c}")
    _check_snapshot(payload, problems)
    return problems


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Git monitor panel alignment check "
                    "(by940528-sudo/muse-ops#810 step 4/5, "
                    "merged view by940528-sudo/muse-ops#910).")
    parser.add_argument("--payload", required=True,
                        help="published payload JSON file")
    args = parser.parse_args(argv)
    with open(args.payload, encoding="utf-8") as f:
        payload = json.load(f)
    problems = check_alignment(payload)
    table = []
    for cycles in CYCLES:
        for dim in DIMENSIONS:
            v = view(payload, cycles, dim)
            table.append({
                "cycles": cycles, "dimension": dim,
                "windows": v["counts"]["windows"],
                "lanes": len(v["lanes"]),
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
