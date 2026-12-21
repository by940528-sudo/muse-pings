"""Invariant checks and curve segmentation (by940528-sudo/muse-ops#810 req 6).

These pure functions are both the program-side test target and the publish
gate: the publisher calls check_windows() on the candidate payload and
refuses to publish when the returned violation list is non-empty. Error
detail stays in program logs; the frontend only ever receives clean data.
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import (
    DEFAULT_GAP_SECONDS,
    DEFAULT_WINDOW_TOLERANCE,
    WINDOW_SECONDS,
    Window,
)


@dataclass(frozen=True)
class Violation:
    code: str
    pool: str
    reset_at: int | None
    detail: str


def check_windows(
    windows: list[Window],
    window_tolerance: int = DEFAULT_WINDOW_TOLERANCE,
) -> list[Violation]:
    """Run every invariant over one pool's windows (any order).

    Main invariants (DESIGN.md section 7, items 1-4):
      window_length, used_not_monotonic, attribution_over_total,
      unattributed_negative.
    Consistency checks: pool_isolation, dimension_mismatch,
    total_not_max_used, sample_outside_window, unattributed_mismatch.
    Windows must already be aggregated (Window.aggregate()).
    """
    violations: list[Violation] = []
    if not windows:
        return violations
    pool = windows[0].pool
    ordered = sorted(windows, key=lambda w: w.reset_at)

    # 1. Window length: consecutive reset_at values about 3600s apart.
    for prev, cur in zip(ordered, ordered[1:]):
        length = cur.reset_at - prev.reset_at
        if abs(length - WINDOW_SECONDS) > window_tolerance:
            violations.append(Violation(
                "window_length", pool, cur.reset_at,
                f"reset interval {length}s deviates from "
                f"{WINDOW_SECONDS}s by more than {window_tolerance}s",
            ))

    for w in ordered:
        # Pool isolation: nothing from another pool inside this window.
        for r in w.readings:
            if r.pool != w.pool or r.reset_at != w.reset_at:
                violations.append(Violation(
                    "pool_isolation", w.pool, w.reset_at,
                    f"reading pool={r.pool} reset_at={r.reset_at} "
                    f"inside window pool={w.pool} reset_at={w.reset_at}",
                ))
            if not (w.start <= r.observed_at < w.reset_at):
                violations.append(Violation(
                    "sample_outside_window", w.pool, w.reset_at,
                    f"reading at {r.observed_at} outside "
                    f"[{w.start}, {w.reset_at})",
                ))
        for s in w.stamps:
            if s.pool != w.pool:
                violations.append(Violation(
                    "pool_isolation", w.pool, w.reset_at,
                    f"stamp pool={s.pool} inside window pool={w.pool}",
                ))
            if not (w.start <= s.ts < w.reset_at):
                violations.append(Violation(
                    "sample_outside_window", w.pool, w.reset_at,
                    f"stamp at {s.ts} outside [{w.start}, {w.reset_at})",
                ))

        # 2. Used is non-decreasing within the window; conflicting
        # readings at the same instant are a violation too.
        samples = sorted(w.readings, key=lambda r: r.observed_at)
        for a, b in zip(samples, samples[1:]):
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

        total = w.total if w.total is not None else 0
        expected_total = max((r.used for r in w.readings), default=0)
        if total != expected_total:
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

        # 3. Attribution never exceeds the authoritative total.
        for name, s in (("by_actor", actor_sum),
                        ("by_category", category_sum)):
            if s > total:
                violations.append(Violation(
                    "attribution_over_total", w.pool, w.reset_at,
                    f"{name} sum {s} > total {total}",
                ))

        # 4. Unattributed is a single, non-negative residual.
        if w.unattributed is not None:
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
    gap_seconds: int = DEFAULT_GAP_SECONDS,
) -> list[list[tuple[int, int]]]:
    """Curve points for one window (DESIGN.md section 2).

    The segment starts at (window start, 0); samples keep their real
    offsets. A gap longer than gap_seconds breaks the line into a new
    segment: no zero-fill, no carry-forward, no extrapolation.
    """
    samples = sorted(window.readings, key=lambda r: r.observed_at)
    if not samples:
        return []
    segments: list[list[tuple[int, int]]] = [[(window.start, 0)]]
    prev_at: int | None = None
    for r in samples:
        if prev_at is not None and r.observed_at - prev_at > gap_seconds:
            segments.append([])
        segments[-1].append((r.observed_at, r.used))
        prev_at = r.observed_at
    return segments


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
    """
    by_id = {it["id"]: it for it in items}
    blocked: dict[int, list[int]] = {}
    for it in items:
        blockers = [
            bid for bid in it.get("blocked_by", [])
            if bid in by_id and by_id[bid].get("state") != "closed"
        ]
        if blockers:
            blocked[it["id"]] = blockers
    return blocked
