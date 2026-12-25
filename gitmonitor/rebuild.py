"""State-loss recovery for the Git monitor host (ops#864 item 4).

When the ingest state file or the store is lost/corrupted (the
2026-12-22 /var/lib loss), collection must rebuild from the
in-repo mirrors and start, not wedge: previously stamps whose
readings were lost hit stamp_outside_window forever with no
recovery path short of manual reconstruction.

Rebuild sources, both already in the repo:
- world branch metrics/gitmonitor.json (the published payload
  mirror): per-pool windows with reset_at/total give back a
  reading for every published window, so surviving stamps land
  in their windows again.
- stamps branch member stamps + metrics/rest-clerk.json: the
  ingest cursors (member_cum, clerk_segments) are re-derived
  from the latest values the writers themselves published.

Stamps that still have no window after mirror rebuild (never
published, e.g. collected in a window whose readings and payload
are both gone) are moved to quarantine with reason
orphan_stamp_rebuild -- preserved and disclosed, never silently
dropped -- so stamp_outside_window cannot remain a permanent
block. Rebuild only runs when loss is detected; a healthy store
is untouched.
"""
from __future__ import annotations

import json
import os

from .collector import Store
from .model import WINDOW_SECONDS, Reading, normalize_pool


def detect_state_loss(data_dir):
    """Reasons the local state needs rebuilding; [] means healthy.

    Loss signals: ingest-state.json missing/corrupt while store
    data exists (or data_dir itself is fresh but a mirror may
    exist -- caller decides), readings empty while stamps exist,
    stamps outside every known window of their pool.
    """
    reasons = []
    state_path = os.path.join(data_dir, "ingest-state.json")
    store = Store(data_dir)
    readings = store.load_readings()
    stamps = store.load_stamps()
    if not os.path.exists(state_path):
        # Also on a fresh/emptied data_dir: the mirror rebuild is
        # how a replaced VM recovers published windows (ops#864).
        reasons.append("ingest_state_missing")
    else:
        try:
            with open(state_path, encoding="utf-8") as f:
                if not isinstance(json.load(f), dict):
                    reasons.append("ingest_state_corrupt")
        except (OSError, ValueError):
            reasons.append("ingest_state_corrupt")
    if stamps and not readings:
        reasons.append("readings_missing_stamps_present")
    elif stamps:
        windows = {(normalize_pool(r.pool), r.reset_at)
                   for r in readings}
        for s in stamps:
            if not any(pool == normalize_pool(s.pool)
                       and reset - WINDOW_SECONDS <= s.ts < reset
                       for pool, reset in windows):
                reasons.append("stamp_outside_window")
                break
    return reasons


def rebuild_readings_from_mirror(store, payload):
    """Append a reading for each mirrored window the store lacks.

    The mirror carries window total (= max used) and reset_at;
    limit/remaining are not mirrored, so the rebuilt reading is
    marked run_id=rebuild:mirror with limit=total, remaining=0 --
    disclosed as rebuilt, never passed off as a direct read.
    observed_at is the pool's last_reading_at clamped into the
    window (reset_at-1 at the latest). Returns count appended.
    """
    if not isinstance(payload, dict):
        return 0
    existing = {(normalize_pool(r.pool), r.reset_at)
                for r in store.load_readings()}
    appended = 0
    # Legacy two-pool mirrors normalize into the single pool; the
    # same reset in both legacy pools is one counter, so keep
    # only the largest total per reset. An "account" pool is
    # authoritative (ops#913): when present, legacy pools beside
    # it are not read at all -- account already contains both
    # sources, and a stale legacy total must not outvote it.
    pools = payload.get("pools") or {}
    items = [("account", pools["account"])] \
        if pools.get("account") is not None else pools.items()
    best: dict[int, tuple] = {}
    for raw_pool, entry in items:
        pool = normalize_pool(raw_pool)
        if pool is None or not isinstance(entry, dict):
            continue
        last_reading_at = entry.get("last_reading_at")
        for window in entry.get("windows") or []:
            reset_at = window.get("reset_at")
            total = window.get("total")
            if not isinstance(reset_at, int) \
                    or not isinstance(total, int) \
                    or (pool, reset_at) in existing:
                continue
            observed = reset_at - 1
            if isinstance(last_reading_at, int) and \
                    reset_at - WINDOW_SECONDS <= last_reading_at \
                    < reset_at:
                observed = last_reading_at
            counter = window.get("counter")
            if counter not in ("a", "b"):
                counter = ""
            if reset_at not in best or total > best[reset_at][1]:
                best[reset_at] = (pool, total, observed, counter)
    for reset_at, (pool, total, observed, counter) in sorted(
            best.items()):
        if (pool, reset_at) in existing:
            continue
        store.append_reading(Reading(
            pool=pool, observed_at=observed, reset_at=reset_at,
            limit=total, remaining=0, used=total,
            run_id="rebuild:mirror", counter=counter))
        appended += 1
    return appended


def quarantine_orphan_stamps(store):
    """Move stamps with no known window to quarantine; return count.

    Only called from rebuild: this is the explicit recovery that
    keeps stamp_outside_window from being permanent. Records are
    preserved in quarantine.jsonl with the full stamp payload.
    """
    readings = store.load_readings()
    windows = {(normalize_pool(r.pool), r.reset_at)
               for r in readings}
    stamps = store.load_stamps()
    keep, orphans = [], []
    for s in stamps:
        if any(pool == normalize_pool(s.pool)
               and reset - WINDOW_SECONDS <= s.ts < reset
               for pool, reset in windows):
            keep.append(s)
        else:
            orphans.append(s)
    if not orphans:
        return 0
    for s in orphans:
        store.append_quarantine({
            "event_id": s.event_id
            or f"orphan:{s.pool}:{s.actor}:{s.ts}:{s.category}",
            "reason": "orphan_stamp_rebuild",
            "pool": s.pool, "actor": s.actor,
            "category": s.category, "count": s.count, "ts": s.ts,
            "credential_label": s.credential_label})
    store.replace_stamps(keep)
    return len(orphans)


def rebuild_ingest_state(member_stamps=(), clerk_doc=None,
                         existing=None):
    """Re-derive ingest cursors from writer-published values.

    member_stamps: iterable of (actor, gm_cum) latest values from
    the stamps branch. clerk_doc: metrics/rest-clerk.json dict.
    Existing cursors only ever move forward (max), so rebuilding
    over a partially surviving state cannot rewind dedupe.
    Unknown keys of an existing state are preserved (forward
    compatibility with ingest additions).
    """
    state = dict(existing or {})
    member_cum = dict(state.get("member_cum") or {})
    for actor, gm_cum in member_stamps:
        if isinstance(gm_cum, int):
            member_cum[actor] = max(int(member_cum.get(actor) or 0),
                                    gm_cum)
    state["member_cum"] = member_cum
    clerk_segments = dict(state.get("clerk_segments") or {})
    gm = (clerk_doc or {}).get("gm") or {}
    for key, cum in (gm.get("segments") or {}).items():
        if isinstance(cum, int):
            clerk_segments[key] = max(
                int(clerk_segments.get(key) or 0), cum)
    state["clerk_segments"] = clerk_segments
    for key, cursor in (("clerk_reading", "clerk_reading_at"),
                        ("clerk_reading_b", "clerk_reading_b_at")):
        state.setdefault(cursor, 0)
        reading = (clerk_doc or {}).get(key) or {}
        if isinstance(reading.get("at"), int):
            state[cursor] = max(
                int(state[cursor] or 0), reading["at"])
    return state
