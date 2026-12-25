"""Transport ingest for the Git monitor (ops#810 decide row 6994).

Member stamps arrive as gm_segments/gm_cum lines on the existing
stamps branch; clerk counts arrive as the gm segment of
metrics/rest-clerk.json (cumulative); segment keys may carry a
per-process actor (reset|label|actor|category: clerk /
patrol / world share one token and one ledger), legacy
reset|label|category keys read as actor=clerk. Both expand to
AttributionStamp(count=N); dedupe is by (actor, gm_cum) for members
and by cumulative segment diff for clerk. Unregistered credential
labels are quarantined, never pooled. Pre-cutover data is skipped.
Crash replay (append done, save_state not yet) re-ingests the same
stamp/doc with state rolled back: event_id binds the cumulative
endpoint (member gm_cum / clerk segment cum) so the replay expands
to identical event_ids and Store.append_* dedupes by event_id.
"""
from __future__ import annotations

import hashlib
import json
import os

from .collector import DEFAULT_POOL_BY_LABEL, Store
from .model import (CATEGORIES, EXCLUDED_CREDENTIAL_LABELS,
                    WINDOW_SECONDS, AttributionStamp)


def _state_path(data_dir):
    return os.path.join(data_dir, "ingest-state.json")


def load_state(data_dir):
    try:
        with open(_state_path(data_dir), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("member_cum", {})
            d.setdefault("clerk_segments", {})
            d.setdefault("clerk_reading_at", 0)
            d.setdefault("clerk_reading_b_at", 0)
            return d
    except (OSError, ValueError):
        pass
    return {"member_cum": {}, "clerk_segments": {},
            "clerk_reading_at": 0, "clerk_reading_b_at": 0}


def save_state(data_dir, state):
    tmp = _state_path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, _state_path(data_dir))


def _ts(flush_ts, reset):
    return max(reset - WINDOW_SECONDS, min(int(flush_ts), reset - 1))


def _expand(store, result, *, actor, flush_ts, segments, cutover,
            pool_by_label):
    """segments: [(reset, label, category, count, cum)] -> stamps.

    cum is the cumulative endpoint this increment ends at; binding
    it into event_id makes a crash replay reproduce the same id
    (Store dedupes) while a later increment of the same size at
    the same flush_ts still gets a fresh id."""
    for reset, label, category, count, cum in segments:
        if count <= 0 or reset - WINDOW_SECONDS < cutover \
                and flush_ts < cutover:
            continue
        if label in EXCLUDED_CREDENTIAL_LABELS:
            # Org channel counts never enter usage attribution
            # (ops#914): not stamped, not quarantined, no error.
            # The member gm_cum gap check upstream still sees the
            # segment total, so exclusion cannot mask a gap.
            result["excluded"] = result.get("excluded", 0) + count
            continue
        pool = pool_by_label.get(label)
        event_id = hashlib.sha256(
            f"{actor}|{reset}|{label}|{category}|{flush_ts}"
            f"|{count}|{cum}".encode()).hexdigest()
        if pool is None or category not in CATEGORIES:
            if not store.append_quarantine({
                    "event_id": event_id,
                    "reason": "unregistered_credential"
                    if pool is None else "unknown_category",
                    "actor": actor, "label": label,
                    "category": category, "count": count}):
                result["duplicate"] = True
                continue
            result["quarantined"] += count
            result["errors"].append(
                f"{actor}: label {label!r} category {category!r} "
                f"quarantined x{count}")
            continue
        if not store.append_stamp(AttributionStamp(
                ts=_ts(flush_ts, reset), pool=pool, actor=actor,
                category=category, count=count, event_id=event_id,
                credential_label=label, segment_reset=int(reset))):
            result["duplicate"] = True
            continue
        result["stamps"] += count


def _parse_segment_rest(rest, default_actor):
    """label|category (legacy) or label|actor|category -> triple."""
    parts = rest.split("|")
    if len(parts) == 3:
        return parts[0], parts[1] or default_actor, parts[2]
    if len(parts) == 2:
        return parts[0], default_actor, parts[1]
    return parts[0], default_actor, "|".join(parts[1:])


def ingest_member_stamp(store, state, *, actor, epoch, gm_cum,
                        gm_segments, cutover_epoch=0,
                        pool_by_label=None):
    """One member stamp. gm_segments from reststamp.parse_gm_segments.
    Returns result dict; state mutated only on acceptance."""
    result = {"stamps": 0, "quarantined": 0, "errors": [],
              "duplicate": False, "gap": 0, "excluded": 0}
    if gm_cum is None or epoch < cutover_epoch:
        result["duplicate"] = True
        return result
    seen = int(state["member_cum"].get(actor) or 0)
    if gm_cum <= seen:
        result["duplicate"] = True
        return result
    segments = []
    total = 0
    for seg in gm_segments or []:
        for key, count in (seg.get("counts") or {}).items():
            # Stamp actor is authoritative for members; an actor
            # segment in the key (clerk-side shape) is ignored.
            label, _actor, category = _parse_segment_rest(key, actor)
            segments.append((int(seg["reset"]), label, category,
                             int(count), gm_cum))
            total += int(count)
    if gm_cum - seen > total:
        # Missed intermediate stamps: disclose, never fabricate the
        # category composition of the gap.
        result["gap"] = gm_cum - seen - total
        result["errors"].append(
            f"{actor}: gm_cum gap {result['gap']} "
            f"(seen {seen} -> {gm_cum}, segments {total})")
    _expand(store, result, actor=actor, flush_ts=epoch,
            segments=segments, cutover=cutover_epoch,
            pool_by_label=pool_by_label or DEFAULT_POOL_BY_LABEL)
    state["member_cum"][actor] = gm_cum
    return result


def ingest_clerk_doc(store, state, doc, *, cutover_epoch=0,
                     pool_by_label=None):
    """rest-clerk.json new schema: gm cumulative segments diffed
    against state; returns (result, [clerk_reading, ...]) with the
    /rate_limit counter reading and, when present, the second
    counter's reading (clerk_reading_b)."""
    result = {"stamps": 0, "quarantined": 0, "errors": [],
              "duplicate": False, "gap": 0, "excluded": 0}
    gm = (doc or {}).get("gm") or {}
    flush_ts = int((doc or {}).get("generated_at") or 0)
    if flush_ts < cutover_epoch:
        result["duplicate"] = True
        return result, []
    by_actor = {}
    new_state = dict(state["clerk_segments"])
    for key, cum in sorted((gm.get("segments") or {}).items()):
        reset_s, _, rest = key.partition("|")
        label, seg_actor, category = _parse_segment_rest(
            rest, "clerk")
        prev = int(state["clerk_segments"].get(key) or 0)
        if int(cum) > prev:
            by_actor.setdefault(seg_actor, []).append(
                (int(reset_s), label, category,
                 int(cum) - prev, int(cum)))
        new_state[key] = max(prev, int(cum))
    for seg_actor in sorted(by_actor):
        _expand(store, result, actor=seg_actor, flush_ts=flush_ts,
                segments=by_actor[seg_actor],
                cutover=cutover_epoch,
                pool_by_label=pool_by_label or DEFAULT_POOL_BY_LABEL)
    state["clerk_segments"] = new_state
    readings = []
    for key, cursor, counter in (
            ("clerk_reading", "clerk_reading_at", "a"),
            ("clerk_reading_b", "clerk_reading_b_at", "b")):
        reading = (doc or {}).get(key)
        if reading and int(reading.get("at") or 0) > int(
                state.get(cursor) or 0):
            state[cursor] = int(reading["at"])
            # Identity by transport key: clerk_reading is the
            # /rate_limit counter (a), clerk_reading_b the issues
            # probe counter (b) -- recorded here because the
            # reading dict itself does not carry it.
            readings.append({**reading, "counter": counter})
    return result, readings
