"""Aggregation and publish gate (by940528-sudo/muse-ops#810).

Implements DESIGN.md sections 2, 4, 6 and 7 (implementation step 2/5,
board row 6712), on top of the collector's append-only store:

- Window aggregation: readings group by (pool, reset_at); a stamp joins
  the window of its own pool whose [reset_at-3600, reset_at) contains
  its ts. A stamp outside every known window of its pool is a
  violation, never moved across windows and never silently dropped.
- Curve segmentation, payload assembly and the invariant gate reuse
  invariants.py: the same check_windows() that the tests exercise is
  the publish criterion (DESIGN.md section 7). Category stamps outside
  the 8-class enum fixed by decide row 6709 are refused here.
- Atomic publish: the candidate payload is built and gated first,
  then always replaces the live payload, via a same-directory temp
  file, fsync and os.replace. The gate grades violations but never
  refuses the panel payload (ops#872 user ruling 2026-12-22):
  violations of either severity ride in the payload's top-level
  "warnings" list as the panel error-state marker, and an
  error-severity violation fails the round's exit code for
  team/agent consumers instead of freezing the owner's view.
- Bad-window deletion (user ruling 2026-12-22, ops#872): a window
  whose attribution exceeds its sampled total (unattributed < 0)
  is a broken measurement, not a presentable number. It is removed
  from the published payload whole -- the curve simply has no
  window there (a gap, never a zero and never a repaired figure) --
  and its full record is archived once per distinct value to
  dropped-bad-windows.jsonl in the data dir (a local audit trail,
  never published). The gate still grades the violation before
  the drop, so team/agent consumers keep the error signal.

Every number in the payload is derived once from the same window
aggregation (DESIGN.md section 6): curve segments, totals, both
attribution dimensions and the unattributed residual all read the one
aggregated Window, so no two places can disagree. Cycle selection
(8/1) is a slice of the published window list, not a second compute.
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field

from .collector import Store
from .snapshot import build_snapshot, check_block_graph
from .invariants import Violation, check_windows, curve_segments
from .model import (
    DEFAULT_WINDOW_TOLERANCE,
    POOLS,
    RESERVED_POOLS,
    WINDOW_SECONDS,
    Window,
)

SCHEMA_VERSION = 1


def build_windows(readings, stamps, cutover_epoch=0, now=None):
    """Group raw readings/stamps into aggregated windows per pool.

    Returns (windows_by_pool, violations). Readings and stamps before
    the cutover epoch are not read (DESIGN.md section 5: history is
    not migrated). Unknown pools and stamps outside every known window
    of their pool come back as violations for the gate to refuse on,
    rather than being dropped or guessed into a pool/window.
    A stamp_outside_window whose window has already closed grades
    warning, not error (by940528-sudo/muse-ops#908): no reading
    sampled live can still create that past window, so the orphan
    is permanent history -- re-failing every round's exit code on
    it forever would drown real failures exactly like the
    by-design quarantine of ops#866, while the payload warnings
    marker keeps it disclosed. A stamp whose window may still be
    created by a coming reading stays error. now=None (pure
    callers with no round clock) keeps every orphan error.
    """
    violations: list[Violation] = []
    ambiguous: dict = {}
    by_key: dict[tuple[str, int], Window] = {}
    for r in readings:
        if r.observed_at < cutover_epoch:
            continue
        if r.pool not in POOLS:
            # Includes reserved org (decide row 6915): a same-bucket
            # org reading must never publish as a second total.
            violations.append(Violation(
                "unknown_pool", r.pool, r.reset_at,
                f"reading for unregistered/reserved pool {r.pool!r}"
                + (" (reserved, decide row 6915)"
                   if r.pool in RESERVED_POOLS else "")))
            continue
        key = (r.pool, r.reset_at)
        if key not in by_key:
            by_key[key] = Window(pool=r.pool, reset_at=r.reset_at)
        by_key[key].readings.append(r)
    for s in stamps:
        if s.ts < cutover_epoch:
            continue
        if s.pool not in POOLS:
            violations.append(Violation(
                "unknown_pool", s.pool, None,
                f"stamp for unregistered/reserved pool {s.pool!r}"))
            continue
        # A stamp with a segment reset joins the window of the
        # counter it actually hit: GitHub core is at
        # least two counters with offset reset windows, and
        # assigning by flush ts mixes the second counter's calls
        # into the /rate_limit counter's window, where attribution
        # then exceeds that counter's total. Segment resets can
        # sit a second or two off the reading reset of the same
        # counter window, hence the tolerance match.
        target = None
        seg_reset = int(getattr(s, "segment_reset", 0) or 0)
        if seg_reset:
            best = None
            for (pool, reset_at), w in by_key.items():
                if pool != s.pool:
                    continue
                delta = abs(reset_at - seg_reset)
                if delta <= DEFAULT_WINDOW_TOLERANCE and (
                        best is None or delta < best[0]):
                    best = (delta, w)
            target = best[1] if best else None
        else:
            # Legacy stamp without a segment reset: ts cannot
            # identify the counter. The two counter grids are
            # both hourly and offset, so together they cover
            # every instant -- a ts always lies in one window
            # of EACH grid, whether or not readings for the
            # other grid were ever collected. The historical
            # residue is exactly that shape: before the second
            # counter was probed, only one grid has windows, so
            # a "single candidate" test assigns second-counter
            # calls to the first counter's window and merged
            # attribution exceeds the shared total. A missing
            # window is missing readings, not a missing
            # counter. Assign nothing; disclose instead of
            # fabricating attribution. Historical grading
            # mirrors stamp_outside_window: once every window
            # that could contain ts has closed, the stamp is
            # permanent history (warning); while its window
            # may still be live it stays error. now=None keeps
            # it error.
            historical = now is not None and \
                s.ts + WINDOW_SECONDS + DEFAULT_WINDOW_TOLERANCE <= now
            # One aggregated violation per (pool, severity):
            # the legacy residue is every pre-segment stamp in
            # the store, and one warning per stamp object would
            # flood the payload marker the panel renders. The
            # aggregate keeps the full count, stamp-object
            # count and ts span, so nothing is hidden.
            slot = ambiguous.setdefault(
                (s.pool, "warning" if historical else "error"),
                {"objects": 0, "count": 0, "first": s.ts,
                 "last": s.ts})
            slot["objects"] += 1
            slot["count"] += s.count
            slot["first"] = min(slot["first"], s.ts)
            slot["last"] = max(slot["last"], s.ts)
            continue
        if target is None:
            # The last window that could contain this stamp ends
            # at its segment reset, or within one window after
            # its ts. Once that end (plus tolerance) is past, no
            # live-sampled reading can create the window: the
            # orphan is historical and permanent (ops#908).
            window_end = seg_reset or s.ts + WINDOW_SECONDS
            historical = now is not None and \
                window_end + DEFAULT_WINDOW_TOLERANCE <= now
            violations.append(Violation(
                "stamp_outside_window", s.pool, None,
                f"stamp at {s.ts} (actor={s.actor} "
                f"category={s.category}) outside every known "
                f"{s.pool} window"
                + (" (historical orphan, window closed)"
                   if historical else ""),
                severity="warning" if historical else "error"))
            continue
        target.stamps.append(s)
    for (pool, severity), slot in sorted(ambiguous.items()):
        violations.append(Violation(
            "stamp_counter_ambiguous", pool, None,
            f"{slot['objects']} stamp(s) at "
            f"{slot['first']}..{slot['last']} "
            f"(count={slot['count']}) have no segment reset; "
            f"ts alone cannot identify which counter they "
            f"hit; not assigned to any window"
            + (" (historical, windows closed)"
               if severity == "warning" else ""),
            severity=severity))
    windows_by_pool: dict[str, list[Window]] = {p: [] for p in POOLS}
    for w in by_key.values():
        w.aggregate()
        windows_by_pool[w.pool].append(w)
    for pool in windows_by_pool:
        windows_by_pool[pool].sort(key=lambda w: w.reset_at)
    return windows_by_pool, violations


def _known_unattributed(windows_by_pool, pool):
    """reset_at -> same-window known gap for one pool (ops#872).

    The known attribution gap (patrol/world spending on the clerk
    token before it entered the ledger) surfaces as the other
    pool's positive unattributed residual. For each window of
    `pool`, sum the positive unattributed of other-pool windows
    whose [start, reset_at) interval overlaps it. No overlapping
    other-pool window means a known gap of zero.
    """
    known = {}
    others = [w for other in POOLS if other != pool
              for w in windows_by_pool.get(other, [])]
    for w in windows_by_pool.get(pool, []):
        amount = 0
        for o in others:
            if o.unattributed is None or o.unattributed <= 0:
                continue
            if o.start < w.reset_at and w.start < o.reset_at:
                amount += o.unattributed
        known[w.reset_at] = amount
    return known


MERGED_RESET_TOLERANCE = 5  # same counter, same reset moment


def _merged_over_total(windows_by_pool, now):
    """Same-reset windows across pools are one counter: their
    attribution sums against the maximum total, never the sum of
    totals. Per-pool checks cannot see this (each pool alone can
    sit under its total while the merged attribution exceeds the
    shared counter), so the publish gate checks the merged form
    the panel presents. A closed window grades warning (permanent
    history, disclosed in warnings); an open one grades error."""
    groups = []
    all_windows = [w for pool in POOLS
                   for w in windows_by_pool.get(pool, [])]
    for w in sorted(all_windows, key=lambda w: w.reset_at):
        if groups and w.reset_at - groups[-1][0].reset_at \
                <= MERGED_RESET_TOLERANCE:
            groups[-1].append(w)
        else:
            groups.append([w])
    violations = []
    for group in groups:
        if len({w.pool for w in group}) < 2:
            continue
        total = max(w.total or 0 for w in group)
        attributed = sum(sum(w.by_actor.values()) for w in group)
        if attributed > total:
            reset_at = group[0].reset_at
            historical = now is not None and reset_at <= now
            violations.append(Violation(
                "attribution_over_total", "merged", reset_at,
                f"merged by_actor sum {attributed} > total "
                f"{total} (over {attributed - total}, same "
                f"counter across pools "
                f"{sorted({w.pool for w in group})})",
                severity="warning" if historical else "error"))
    return violations


def gate(windows_by_pool, extra_violations=(),
         window_tolerance=DEFAULT_WINDOW_TOLERANCE, now=None):
    """All invariant violations across pools.

    Every violation is graded: warning-severity entries (graded
    attribution over-total within the known gap, ops#872) and
    error-severity entries alike are carried into the payload as
    the panel error-state marker. Severity decides the round's
    outcome for team/agent consumers (the run exit code), never
    whether the panel payload publishes (ops#872 user ruling
    2026-12-22: the gate guards consumers, not the owner's view).
    """
    violations = list(extra_violations)
    for pool in POOLS:
        violations.extend(check_windows(
            windows_by_pool.get(pool, []),
            window_tolerance=window_tolerance,
            known_unattributed=_known_unattributed(
                windows_by_pool, pool)))
    violations.extend(_merged_over_total(windows_by_pool, now))
    return violations


def _drop_bad_windows(windows_by_pool, data_dir, generated_at):
    """Delete broken windows (unattributed < 0) before publish.

    User ruling 2026-12-22 (ops#872): wrong values are deleted,
    not presented and not repaired. A window whose attribution
    exceeds its sampled total is removed from windows_by_pool in
    place -- whatever its gate grade: a warning-grade overage
    (covered by the known cross-pool gap) still leaves a negative
    residual, which no view can present; the grade survives in
    the violations/warnings for team/agent consumers. Its full
    record is appended to
    dropped-bad-windows.jsonl in the data dir, once per distinct
    (pool, reset_at, unattributed) -- a closed window is archived
    exactly once, a still-open window once per distinct bad value
    it takes. The archive is a local audit trail only; nothing of
    it enters the payload, and the dropped window leaves a gap
    in the curve (never a zero, never an interpolated figure).
    Returns the dropped windows.
    """
    archive_path = os.path.join(data_dir, "dropped-bad-windows.jsonl")
    seen = set()
    if os.path.exists(archive_path):
        with open(archive_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                seen.add((rec.get("pool"), rec.get("reset_at"),
                          rec.get("unattributed")))
    dropped = []
    for pool in POOLS:
        kept = []
        for w in windows_by_pool.get(pool, []):
            if w.unattributed is not None and w.unattributed < 0:
                dropped.append(w)
            else:
                kept.append(w)
        windows_by_pool[pool] = kept
    fresh = [w for w in dropped
             if (w.pool, w.reset_at, w.unattributed) not in seen]
    if fresh:
        with open(archive_path, "a", encoding="utf-8") as f:
            for w in fresh:
                f.write(json.dumps({
                    "archived_at": int(generated_at),
                    "pool": w.pool,
                    "reset_at": w.reset_at,
                    "start": w.start,
                    "total": w.total,
                    "unattributed": w.unattributed,
                    "by_actor": dict(sorted(w.by_actor.items())),
                    "by_category": dict(sorted(w.by_category.items())),
                }, ensure_ascii=False, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return dropped


def build_payload(windows_by_pool, generated_at, warnings=(),
                  last_reading_by_pool=None, collector_code=None):
    """Assemble the publish payload from aggregated windows.

    One derivation per fact (DESIGN.md section 6): each window entry
    carries total, both attribution dimensions, the unattributed
    residual and the curve segments of the same Window. Windows are
    in reset_at order; 8/1 cycle selection slices this list. A
    window is complete once its reset_at has been reached at
    generated_at; only complete windows get the flat tail extension
    of the ops#887 curve ruling.
    """
    pools = {}
    for pool in POOLS:
        windows = sorted(windows_by_pool.get(pool, []),
                         key=lambda w: w.reset_at)
        # Freshness is a fact about readings received, not about
        # windows that survived the bad-window drop: a pool whose
        # newest windows were all dropped must still report its
        # newest reading, or a live collector looks dead and the
        # real fault (the dropped windows) is misdiagnosed.
        last_reading_at = (last_reading_by_pool or {}).get(pool)
        if last_reading_at is None:
            last_reading_at = max(
                (r.observed_at for w in windows for r in w.readings),
                default=None)
        pools[pool] = {
            "last_reading_at": last_reading_at,
            "windows": [{
                "reset_at": w.reset_at,
                "start": w.start,
                "total": w.total,
                "unattributed": w.unattributed,
                "by_actor": dict(sorted(w.by_actor.items())),
                "by_category": dict(sorted(w.by_category.items())),
                "segments": [
                    [[t, used] for t, used in segment]
                    for segment in curve_segments(
                        w, complete=w.reset_at <= generated_at)
                ],
            } for w in windows],
        }
    payload = {
        "schema": SCHEMA_VERSION,
        "generated_at": int(generated_at),
        "pools": pools,
        # Panel error-state marker (ops#872): gate violations that
        # published anyway, severity preserved; empty when clean.
        "warnings": [{
            "code": v.code, "pool": v.pool,
            "reset_at": v.reset_at, "detail": v.detail,
            "severity": v.severity,
        } for v in warnings],
    }
    if collector_code is not None:
        # Which code produced this payload, and what the newest
        # merged code was at collection time. A host that never
        # updates its clone otherwise publishes fresh-looking
        # payloads from stale code indefinitely, and no consumer
        # can tell merged fixes from deployed ones.
        payload["collector_code"] = collector_code
    return payload


@dataclass
class PublishResult:
    published: bool
    out_path: str
    generated_at: int
    violations: list = field(default_factory=list)
    windows: dict = field(default_factory=dict)  # pool -> window count
    dropped: list = field(default_factory=list)  # bad windows deleted

    @property
    def ok(self):
        return self.published


def _atomic_write_json(path, payload):
    """Replace path with payload atomically (same-dir tmp + replace).

    The temp file lives beside the target so os.replace is a rename
    within one filesystem; fsync before and after makes the new
    payload durable before any reader can be pointed at it. A crash
    mid-write leaves the previous payload intact.
    """
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def publish(data_dir, out_path, *, generated_at=None, cutover_epoch=0,
            window_tolerance=DEFAULT_WINDOW_TOLERANCE,
            snapshot_items=None,
            collector_code=None):
    """Aggregate the store, gate it, and always publish.

    The gate grades violations but never refuses the panel payload
    (ops#872 user ruling 2026-12-22: refusal guards team/agent
    consumers, not the owner's panel). All violations are returned
    for the program log and embedded in the payload's "warnings"
    list as the panel error-state marker, severity preserved;
    error severity is what fails the round's exit code.
    """
    generated_at = int(time.time()) if generated_at is None \
        else int(generated_at)
    store = Store(data_dir)
    windows_by_pool, build_violations = build_windows(
        store.load_readings(), store.load_stamps(),
        cutover_epoch=cutover_epoch, now=generated_at)
    violations = gate(windows_by_pool, build_violations,
                      window_tolerance=window_tolerance,
                      now=generated_at)
    # Bad-window deletion (user ruling 2026-12-22, ops#872): the
    # gate has graded every window above; windows whose measurement
    # is broken (unattributed < 0) are now deleted from the publish
    # set and archived to the data dir. The violations stay on the
    # result and in the payload warnings -- deletion removes the
    # wrong numbers from the panel, not the error signal.
    last_reading_by_pool = {
        pool: max((r.observed_at
                   for w in windows_by_pool.get(pool, [])
                   for r in w.readings), default=None)
        for pool in POOLS}
    dropped = _drop_bad_windows(windows_by_pool, data_dir,
                                 generated_at)
    # Snapshot (DESIGN.md section 8) shares this gate and this
    # generated_at: a snapshot violation refuses the whole payload,
    # so the panel never sees usage and lists from different facts.
    snapshot = None
    if snapshot_items is not None:
        snapshot, snap_violations = build_snapshot(
            snapshot_items, generated_at)
        violations = violations + snap_violations
        if snapshot is not None:
            # Item-level blocked-graph invariant (snapshot.py):
            # no item in its own derived blocker set, no cycle.
            # Graded like every other violation -- the payload
            # still publishes with these in its warnings marker
            # and error severity fails the round's exit code; the
            # snapshot itself is NOT withheld, because the derived
            # graph the panel renders already excludes self-edges
            # by construction.
            violations = violations + check_block_graph(
                snapshot["items"])
    counts = {p: len(windows_by_pool[p]) for p in POOLS}
    # The panel payload always publishes (ops#872 user ruling
    # 2026-12-22): every violation, warning- and error-severity
    # alike, travels in the payload's "warnings" marker list, and
    # error severity fails the round's exit code for team/agent
    # consumers instead of freezing the owner's view.
    payload = build_payload(
        windows_by_pool, generated_at, warnings=violations,
        last_reading_by_pool=last_reading_by_pool,
        collector_code=collector_code)
    if snapshot is not None:
        payload["snapshot"] = snapshot
    _atomic_write_json(out_path, payload)
    return PublishResult(
        True, out_path, generated_at, violations, counts,
        dropped=[{"pool": w.pool, "reset_at": w.reset_at,
                  "unattributed": w.unattributed} for w in dropped])


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Git monitor aggregate + publish gate "
                    "(by940528-sudo/muse-ops#810).")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--cutover-epoch", type=int, default=0)
    parser.add_argument("--snapshot-json",
                        help="normalized snapshot items JSON file")
    args = parser.parse_args(argv)
    snapshot_items = None
    if args.snapshot_json:
        from .snapshot import load_items_file
        snapshot_items = load_items_file(args.snapshot_json)
    result = publish(args.data_dir, args.out,
                     cutover_epoch=args.cutover_epoch,
                     snapshot_items=snapshot_items)
    for v in result.violations:
        print(f"violation[{v.severity}] {v.code} pool={v.pool} "
              f"reset_at={v.reset_at}: {v.detail}",
              file=sys.stderr)
    print(json.dumps({
        "published": result.published,
        "out": result.out_path,
        "generated_at": result.generated_at,
        "windows": result.windows,
        "dropped": result.dropped,
        "violations": [
            {"code": v.code, "pool": v.pool,
             "reset_at": v.reset_at, "detail": v.detail,
             "severity": v.severity}
            for v in result.violations
        ],
    }, ensure_ascii=False, sort_keys=True))
    return 0 if not any(v.blocking for v in result.violations) else 1


if __name__ == "__main__":
    raise SystemExit(main())
