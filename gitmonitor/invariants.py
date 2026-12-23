"""Invariant checks and curve segmentation (by940528-sudo/muse-ops#810 req 6).

These pure functions are both the program-side test target and the
publish gate: the publisher calls check_windows() on the candidate
payload and grades every violation. Grading never refuses the panel
payload (ops#872 user ruling 2026-12-22: the gate guards team/agent
consumers, not the owner's view); error severity fails the round's
exit code, and all violations travel in the payload as the panel
error-state marker.
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import (
    CATEGORIES,
    DEFAULT_WINDOW_TOLERANCE,
    SOURCE_POOLS,
    WINDOW_SECONDS,
    Window,
)


@dataclass(frozen=True)
class Violation:
    code: str
    pool: str
    reset_at: int | None
    detail: str
    # "error" fails the round for team/agent consumers; "warning"
    # does not. Neither blocks the panel payload itself (user
    # ruling 2026-12-22). Every code is error-severity except the
    # historical gradings: stamp_outside_window /
    # stamp_counter_ambiguous whose window has closed for good
    # (ops#908) and, graded by the publish gate, attribution
    # over-total on a closed account window (ops#913) --
    # permanent history must not fail every round.
    severity: str = "error"

    @property
    def blocking(self) -> bool:
        # Round-failing (consumer-facing), not publish-blocking.
        return self.severity != "warning"


def check_windows(
    windows: list[Window],
    window_tolerance: int = DEFAULT_WINDOW_TOLERANCE,
) -> list[Violation]:
    """Run every invariant over the account windows (any order).

    Main invariants (DESIGN.md section 7, items 1-4):
      window_length, used_not_monotonic, attribution_over_total,
      unattributed_negative.
    Consistency checks: pool_isolation, dimension_mismatch,
    total_not_max_used, sample_outside_window, unattributed_mismatch,
    not_aggregated.
    Windows must already be aggregated (Window.aggregate()); a window
    whose total or unattributed is still None is refused, never read
    as zero. Whole missing windows are allowed: a reset interval of
    about k*3600s (integer k >= 1) is conforming, k >= 2 meaning the
    intervening windows are simply absent.

    One account, one counter (ops#913): windows are account
    windows; readings/stamps inside keep source labels
    (members/clerk/account-rebuilt). Attribution is judged once,
    summed across sources against the single total -- there is
    no per-source total and no other pool's residual to grade
    an overage against (the ops#872 known-gap grading retired
    with the two-pool model). Historical grading of a closed
    window's overage is the publish gate's job (it owns the
    round clock); here over-total is always error-severity.
    """
    violations: list[Violation] = []
    if not windows:
        return violations
    pool = windows[0].pool
    ordered = sorted(windows, key=lambda w: w.reset_at)

    # 1. Window length: each counter grid's reset_at values about
    # k*3600s apart for some integer k >= 1; k >= 2 is whole
    # missing windows, which stay absent rather than being
    # fabricated (DESIGN.md 2). GitHub core is at least two
    # counters with offset reset windows, so grids
    # interleave: for each window the next reset at least one
    # window later must sit a whole number of windows away, while
    # a nearer reset is the other counter's grid, not a short
    # window.
    resets = [w.reset_at for w in ordered]
    for i, prev in enumerate(resets):
        for cur in resets[i + 1:]:
            length = cur - prev
            if length < WINDOW_SECONDS - window_tolerance:
                continue
            k = round(length / WINDOW_SECONDS)
            if k < 1 or abs(length - k * WINDOW_SECONDS) \
                    > window_tolerance:
                violations.append(Violation(
                    "window_length", pool, cur,
                    f"reset interval {length}s is not within "
                    f"{window_tolerance}s of a whole number of "
                    f"{WINDOW_SECONDS}s windows",
                ))
            break

    for w in ordered:
        # Source isolation: only registered source labels inside
        # an account window, and a reading's own reset must be
        # this window's reset (within the same-counter cluster
        # tolerance). Members/clerk sources mixing in one window
        # is the model, not a violation (ops#913).
        for r in w.readings:
            if r.pool not in SOURCE_POOLS or \
                    abs(r.reset_at - w.reset_at) > 5:
                violations.append(Violation(
                    "pool_isolation", w.pool, w.reset_at,
                    f"reading pool={r.pool} reset_at={r.reset_at} "
                    f"inside window pool={w.pool} reset_at={w.reset_at}",
                ))
            if not (r.reset_at - WINDOW_SECONDS <= r.observed_at
                    < r.reset_at):
                violations.append(Violation(
                    "sample_outside_window", w.pool, w.reset_at,
                    f"reading at {r.observed_at} outside "
                    f"[{r.reset_at - WINDOW_SECONDS}, {r.reset_at})",
                ))
        for s in w.stamps:
            if s.pool not in SOURCE_POOLS:
                violations.append(Violation(
                    "pool_isolation", w.pool, w.reset_at,
                    f"stamp pool={s.pool} inside window pool={w.pool}",
                ))
            # Segment-reset stamps are clamped to their segment
            # window, which can sit a second or two off the
            # reading window of the same counter.
            if not (w.start - window_tolerance <= s.ts
                    < w.reset_at + window_tolerance):
                violations.append(Violation(
                    "sample_outside_window", w.pool, w.reset_at,
                    f"stamp at {s.ts} outside [{w.start}, {w.reset_at})",
                ))
            # Category enum (decide row 6709): a stamp outside the
            # 8-class enum is refused, never given an invented slice.
            if s.category not in CATEGORIES:
                violations.append(Violation(
                    "unknown_category", w.pool, w.reset_at,
                    f"stamp category {s.category!r} not in enum",
                ))

        # 2. Used is non-decreasing within the window per source;
        # conflicting readings at the same instant are a violation
        # too. Across sources the same counter is sampled at
        # slightly different real instants than their timestamps
        # claim (clerk reading time is job time), so a cross-source
        # step backwards is sampling skew, presented running-max
        # (panel v2 caliber), not a counter decrease.
        samples = sorted(w.readings,
                         key=lambda r: (r.pool, r.observed_at))
        for a, b in zip(samples, samples[1:]):
            if a.pool != b.pool:
                continue
            if b.used < a.used:
                violations.append(Violation(
                    "used_not_monotonic", w.pool, w.reset_at,
                    f"used {a.used} at {a.observed_at} then "
                    f"{b.used} at {b.observed_at}",
                ))
            elif b.observed_at == a.observed_at and b.used != a.used:
                violations.append(Violation(
                    "used_not_monotonic", w.pool, w.reset_at,
                    f"conflicting used {a.used}/{b.used} "
                    f"at {a.observed_at}",
                ))

        # Publish gate refuses unaggregated windows: None total or
        # unattributed is a violation, never silently read as zero.
        if w.total is None or w.unattributed is None:
            missing = [name for name, value in
                       (("total", w.total),
                        ("unattributed", w.unattributed))
                       if value is None]
            violations.append(Violation(
                "not_aggregated", w.pool, w.reset_at,
                f"window not aggregated: {', '.join(missing)} is None",
            ))

        total = w.total
        expected_total = max((r.used for r in w.readings), default=0)
        if total is not None and total != expected_total:
            violations.append(Violation(
                "total_not_max_used", w.pool, w.reset_at,
                f"total {total} != max used {expected_total}",
            ))

        actor_sum = sum(w.by_actor.values())
        category_sum = sum(w.by_category.values())
        if actor_sum != category_sum:
            violations.append(Violation(
                "dimension_mismatch", w.pool, w.reset_at,
                f"by_actor sum {actor_sum} != by_category sum "
                f"{category_sum}",
            ))

        # Both dimensions must equal a recomputation from the stamps,
        # key for key: equal sums with swapped keys are still refused.
        expected_actor: dict[str, int] = {}
        expected_category: dict[str, int] = {}
        for s in w.stamps:
            expected_actor[s.actor] = (
                expected_actor.get(s.actor, 0) + s.count)
            expected_category[s.category] = (
                expected_category.get(s.category, 0) + s.count)
        for name, got, expected in (
                ("by_actor", w.by_actor, expected_actor),
                ("by_category", w.by_category, expected_category)):
            if got != expected:
                violations.append(Violation(
                    "dimension_mismatch", w.pool, w.reset_at,
                    f"{name} {got} != recomputed from stamps {expected}",
                ))

        # 3. Attribution over the authoritative total: zero
        # tolerance here; the gate downgrades a closed window's
        # overage to historical warning (ops#913).
        if total is not None:
            for name, s in (("by_actor", actor_sum),
                            ("by_category", category_sum)):
                if s > total:
                    violations.append(Violation(
                        "attribution_over_total", w.pool, w.reset_at,
                        f"{name} sum {s} > total {total} "
                        f"(over {s - total})",
                    ))

        # 4. Unattributed is a single residual; negative is the
        # same overage as item 3 seen from the residual side and
        # is graded with it by the gate. A negative residual with
        # no actor overage is a tampered/inconsistent window (the
        # mismatch check below also fires).
        if w.unattributed is not None and total is not None:
            if w.unattributed < 0:
                violations.append(Violation(
                    "unattributed_negative", w.pool, w.reset_at,
                    f"unattributed {w.unattributed} < 0",
                ))
            if w.unattributed != total - actor_sum:
                violations.append(Violation(
                    "unattributed_mismatch", w.pool, w.reset_at,
                    f"unattributed {w.unattributed} != total - "
                    f"attribution {total - actor_sum}",
                ))
    return violations


def curve_segments(
    window: Window,
    *,
    complete: bool = False,
) -> list[list[tuple[int, int]]]:
    """Curve points for one window (DESIGN.md section 2).

    Remaining quota is a state quantity, not an event count (user
    ruling 2026-12-22, ops#887): the window's line is ONE segment --
    the origin (window start, 0) and every sample at its real
    offset, joined straight across any sampling gap, the
    start-to-first-sample gap included. The 750s break rule of
    decide row 6709 no longer applies to this curve. A completed
    window (complete=True) extends its last sampled value
    horizontally to the window end (reset_at, last used), so the
    finished line runs the full span; the current window stops at
    its latest sample and is never extrapolated into the future.
    A window with no samples has no line at all.
    """
    if not window.readings:
        return []
    # Sample union across sources, running maximum (panel v2
    # caliber, ops#910/#913): one counter sampled by two
    # credentials, same-instant samples keep the max, and the
    # line never goes backwards on cross-source timestamp skew.
    by_time: dict[int, int] = {}
    for r in window.readings:
        if window.start < r.observed_at < window.reset_at:
            by_time[r.observed_at] = max(
                r.used, by_time.get(r.observed_at, 0))
    points = [(window.start, 0)]
    top = 0
    for t in sorted(by_time):
        top = max(top, by_time[t])
        points.append((t, top))
    if complete and points[-1][0] < window.reset_at:
        points.append((window.reset_at, points[-1][1]))
    return [points]


def select_windows(windows: list[Window], cycles: int) -> list[Window]:
    """Most recent `cycles` windows by reset_at (8 or 1, DESIGN.md 2).

    Range is by cycle count, never by hours; missing windows stay absent.
    """
    if cycles not in (1, 8):
        raise ValueError(f"cycles must be 1 or 8, got {cycles}")
    return sorted(windows, key=lambda w: w.reset_at)[-cycles:]


def derive_blocked(items: list[dict]) -> dict[int, list[int]]:
    """Blocked-by map from the single top-level item list (DESIGN.md 8).

    Only open blockers block; a closed item never constitutes a block.
    Counts elsewhere are len() of filtered views of this same list.
    A blocked_by id missing from the list is a data error and raises
    ValueError naming the item and the unknown blocker: unknown
    blockers are never silently dropped.
    """
    by_id = {it["id"]: it for it in items}
    blocked: dict[int, list[int]] = {}
    for it in items:
        blockers = []
        for bid in it.get("blocked_by", []):
            if bid not in by_id:
                raise ValueError(
                    f"item {it['id']} blocked_by unknown item {bid}")
            if by_id[bid].get("state") != "closed":
                blockers.append(bid)
        if blockers:
            blocked[it["id"]] = blockers
    return blocked
