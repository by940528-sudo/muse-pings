"""Collector for the Git monitor rewrite (by940528-sudo/muse-ops#810).

Implements DESIGN.md sections 1, 3 and 5 plus the emission-side category
derivation and exclusion rules fixed by decide row 6709
(by940528-sudo/muse-ops#810 comment 7915203308):

- Each pool is read directly with its one fixed credential
  (``GET /rate_limit``); readings are append-only and are the sole
  source of totals. A failed read logs an error and writes no sample.
- A call's pool is bound at request time by the credential actually
  used, via the explicit label -> pool registry. A call from an
  unregistered credential bucket enters no pool: it goes to the
  quarantine log and is reported as a program-side error.
- Attribution stamps are gathered from an append-only inbox that the
  emission side (``record_call``) writes at request time. Stamps
  outside every known window of their pool are quarantined, never
  moved across windows.
- History is not migrated: events before the cutover epoch are not
  collected.

Credential values never pass through this module: fixed credentials
are named by auth spec (``surrogate:<connection>`` / ``env:<name>``,
the existing gh.transport forms) and resolved by the transport.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import uuid
from dataclasses import asdict, dataclass, field

from .model import (
    CATEGORIES,
    EXCLUDED_CREDENTIAL_LABELS,
    POOLS,
    WINDOW_SECONDS,
    AttributionStamp,
    Reading,
)

_READ_METHODS = ("GET", "HEAD")
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

# Pool registry (DESIGN.md section 1): credential-bucket label -> pool.
# Labels are the credential identities the transport already binds at
# request time (gh.transport._auth_label); a new bucket must be
# registered here before its calls enter any pool. Anything else
# (e.g. actions-token) is unregistered and quarantined, not guessed.
# User ruling 2026-12-23 (ops#914): member and clerk-pat channels
# draw on the same account counters, so both bind to the single
# "account" pool. tssl-org is absent on purpose: the org channel
# is excluded from usage counting (EXCLUDED_CREDENTIAL_LABELS),
# not pooled and not quarantined as unregistered. Decide row 6915
# (tssl-org pooled into members) is void.
DEFAULT_POOL_BY_LABEL = {
    "member": "account",
    "clerk-pat": "account",
}

# One fixed credential for the single pool's authoritative
# /rate_limit read (DESIGN.md sections 2 and 5), named by auth spec
# only. Clerk-channel readings arriving by transport are extra
# samples of the same counters and join the same pool; the org
# credential is never direct-read for counting.
FIXED_CREDENTIALS = {
    "account": "surrogate:custom.github",
}


def derive_category(method, path):
    """Category for one call, from (method, path template) only.

    Deterministic per decide row 6709: query and leading slash are
    stripped, rules match in order, first hit wins. Never returns
    ``unclassified``; that reserved class is only for a derivation
    defect in the emission side itself (see record_call).
    """
    m = str(method or "").upper()
    p = urllib.parse.urlparse(str(path or "")).path.strip("/")
    segs = [s for s in p.split("/") if s]
    if m not in _READ_METHODS + _WRITE_METHODS or not segs:
        return "other"
    write = m in _WRITE_METHODS
    if segs[0] == "issues" or (
            len(segs) >= 4 and segs[0] == "repos"
            and segs[3] in ("issues", "pulls")):
        return "issues_pulls_write" if write else "issues_pulls_read"
    if segs[0] == "repos" or segs in (["user", "repos"],) or (
            len(segs) == 3 and segs[2] == "repos"
            and segs[0] in ("orgs", "users")):
        return "repo_write" if write else "repo_read"
    return "other_write" if write else "other_read"


def classify_call(method, path, status, resource=None):
    """Decide whether a finished call earns a counting stamp.

    Returns ("count", category), ("exclude", reason) or
    ("quarantine", reason). Only core-limit calls count (decide row
    6709): /rate_limit itself, /search and /graphql (separate limit
    buckets), non-core resources and 304s never earn a stamp; a call
    with no response is quarantined because whether it counted is
    unknown -- the residual absorbs it, attribution never exceeds the
    authoritative total on a guess.
    """
    if status is None or status == 0:
        return "quarantine", "no_response"
    p = urllib.parse.urlparse(str(path or "")).path.strip("/")
    segs = [s for s in p.split("/") if s]
    if segs[:1] == ["rate_limit"]:
        return "exclude", "rate_limit_read"
    if segs[:1] in (["search"], ["graphql"]):
        return "exclude", "separate_limit_bucket"
    if resource is not None and resource != "core":
        return "exclude", "non_core_resource"
    if status == 304:
        return "exclude", "not_modified_304"
    return "count", derive_category(method, path)


class Store:
    """Append-only JSONL files under one data directory.

    readings.jsonl / stamps.jsonl / quarantine.jsonl only ever grow;
    inbox.jsonl is written by the emission side and consumed by byte
    offset (state.json). Nothing is rewritten or deleted here, so a
    crash mid-round replays from the offset and dedupes by event_id.
    """

    def __init__(self, data_dir):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._ids_cache = {}  # name -> (file_size, {event_id})

    def _path(self, name):
        return os.path.join(self.data_dir, name)

    def _append(self, name, record):
        line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        with open(self._path(name), "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _load(self, name):
        path = self._path(name)
        if not os.path.exists(path):
            return []
        out = []
        with open(path, encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError as e:
                    raise ValueError(
                        f"{name}:{lineno} corrupt record: {e}") from e
        return out

    def append_reading(self, reading):
        self._append("readings.jsonl", asdict(reading))

    def _event_ids(self, name):
        """event_id set of a JSONL file, cached by file size so an
        external append (size change) forces a reload."""
        path = self._path(name)
        size = os.path.getsize(path) if os.path.exists(path) else 0
        cached = self._ids_cache.get(name)
        if cached is not None and cached[0] == size:
            return cached[1]
        ids = {r.get("event_id") for r in self._load(name)
               if isinstance(r, dict) and r.get("event_id")}
        self._ids_cache[name] = (size, ids)
        return ids

    def _append_deduped(self, name, record):
        """Append unless event_id already present (crash replay of
        ingest before save_state must not double-count). Empty event_id always appends. Returns appended."""
        event_id = record.get("event_id")
        if event_id and event_id in self._event_ids(name):
            return False
        self._append(name, record)
        if event_id:
            ids = self._event_ids(name)
            ids.add(event_id)
            self._ids_cache[name] = (
                os.path.getsize(self._path(name)), ids)
        return True

    def append_stamp(self, stamp):
        return self._append_deduped("stamps.jsonl", asdict(stamp))

    def append_quarantine(self, record):
        return self._append_deduped("quarantine.jsonl", record)

    def append_inbox(self, event):
        self._append("inbox.jsonl", event)

    def replace_stamps(self, stamps):
        """Rewrite stamps.jsonl (rebuild recovery only, ops#864).

        The store is append-only in normal operation; the one
        sanctioned rewrite is quarantine_orphan_stamps moving
        window-less stamps to quarantine after state loss, so
        stamp_outside_window cannot wedge publishing forever.
        Atomic via same-dir tmp + replace; ids cache invalidated.
        """
        tmp = self._path("stamps.jsonl.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for s in stamps:
                f.write(json.dumps(asdict(s), ensure_ascii=False,
                                   sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self._path("stamps.jsonl"))
        self._ids_cache.pop("stamps.jsonl", None)

    def load_readings(self):
        return [Reading(**r) for r in self._load("readings.jsonl")]

    def load_stamps(self):
        return [AttributionStamp(**s) for s in self._load("stamps.jsonl")]

    def load_quarantine(self):
        return self._load("quarantine.jsonl")

    def inbox_offset(self):
        try:
            with open(self._path("state.json"), encoding="utf-8") as f:
                return int(json.load(f).get("inbox_offset", 0))
        except (OSError, ValueError):
            return 0

    def read_inbox(self, offset):
        """(events, new_offset): complete lines from offset onwards.

        A trailing partial line (writer mid-append) is left for the
        next round; a corrupt complete line is a program error.
        """
        path = self._path("inbox.jsonl")
        if not os.path.exists(path):
            return [], offset
        with open(path, "rb") as f:
            f.seek(offset)
            raw = f.read()
        if not raw.endswith(b"\n"):
            raw = raw[: raw.rfind(b"\n") + 1]
        events = []
        for line in raw.decode("utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
        return events, offset + len(raw)

    def save_inbox_offset(self, offset):
        tmp = self._path("state.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"inbox_offset": offset}, f)
        os.replace(tmp, self._path("state.json"))


def record_call(store, *, ts, credential_label, actor, method, path,
                status, resource=None, event_id=None):
    """Emission side: bind one finished call to its pool and inbox it.

    Called at request time with the label of the credential actually
    used. Excluded calls (decide row 6709) write nothing. Everything
    else lands in the inbox for the collector to gather; the returned
    outcome already flags an unregistered bucket so the caller logs it
    immediately, and the collector quarantines it at gather time.
    """
    try:
        kind, value = classify_call(method, path, status, resource)
    except Exception:
        # Derivation defect: reserved unclassified stamp + alarm at
        # gather time, never silently folded into other (6709).
        kind, value = "count", "unclassified"
    if kind == "exclude":
        return {"outcome": "excluded", "reason": value}
    if credential_label in EXCLUDED_CREDENTIAL_LABELS:
        # Org channel: excluded from usage counting by ruling
        # (ops#914) -- no stamp, no inbox event, no error.
        return {"outcome": "excluded", "reason": "excluded_label"}
    event = {
        "event_id": event_id or uuid.uuid4().hex,
        "ts": int(ts),
        "credential_label": credential_label,
        "actor": actor,
        "method": str(method or "").upper(),
        "path": str(path or ""),
        "status": status,
        "resource": resource,
        "category": value if kind == "count" else None,
        "quarantine_reason": value if kind == "quarantine" else None,
    }
    store.append_inbox(event)
    return {"outcome": "inboxed", "event_id": event["event_id"],
            "category": event["category"],
            "quarantine_reason": event["quarantine_reason"]}


@dataclass
class CollectResult:
    run_id: str
    readings: list = field(default_factory=list)
    stamps: int = 0
    excluded: int = 0
    quarantined: int = 0
    skipped_pre_cutover: int = 0
    duplicates: int = 0
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


def _parse_rate_limit(pool, status, payload, observed_at, run_id):
    if status != 200:
        raise ValueError(f"{pool}: /rate_limit status {status}")
    if isinstance(payload, (bytes, str)):
        payload = json.loads(payload)
    core = (payload.get("resources") or {}).get("core") or {}
    fields = {}
    for name in ("limit", "remaining", "used", "reset"):
        value = core.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{pool}: core.{name} not an int: {value!r}")
        fields[name] = value
    reset_at = fields["reset"]
    if not (reset_at - WINDOW_SECONDS <= observed_at < reset_at):
        raise ValueError(
            f"{pool}: observed_at {observed_at} outside window "
            f"[{reset_at - WINDOW_SECONDS}, {reset_at})")
    return Reading(pool=pool, observed_at=observed_at, reset_at=reset_at,
                   limit=fields["limit"], remaining=fields["remaining"],
                   used=fields["used"], run_id=run_id, counter="a")


def _parse_counter_b(pool, probe, observed_at, run_id):
    fields = {}
    for name in ("limit", "remaining", "used", "reset"):
        value = probe.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(
                f"{pool}: counter_b.{name} not an int: {value!r}")
        fields[name] = value
    reset_at = fields["reset"]
    at = int(probe.get("at") or observed_at)
    if not (reset_at - WINDOW_SECONDS <= at < reset_at):
        raise ValueError(
            f"{pool}: counter_b at {at} outside window "
            f"[{reset_at - WINDOW_SECONDS}, {reset_at})")
    return Reading(pool=pool, observed_at=at, reset_at=reset_at,
                   limit=fields["limit"],
                   remaining=fields["remaining"],
                   used=fields["used"], run_id=run_id, counter="b")


class Collector:
    """One collection round: fixed-credential reads + stamp gathering."""

    def __init__(self, store, *, pool_by_label=None,
                 fixed_credentials=None, cutover_epoch=0):
        self.store = store
        self.pool_by_label = dict(
            DEFAULT_POOL_BY_LABEL if pool_by_label is None
            else pool_by_label)
        self.fixed_credentials = dict(
            FIXED_CREDENTIALS if fixed_credentials is None
            else fixed_credentials)
        self.cutover_epoch = int(cutover_epoch)
        for label, pool in self.pool_by_label.items():
            if pool not in POOLS:
                raise ValueError(f"label {label!r} maps to unknown "
                                 f"pool {pool!r}")
        for pool in self.fixed_credentials:
            if pool not in POOLS:
                raise ValueError(f"fixed credential for unknown pool "
                                 f"{pool!r}")

    def collect(self, fetcher, *, run_id=None, now=None, pools=POOLS,
                counter_b_probe=None):
        """Run one round. fetcher(auth_spec) -> (status, payload).
        counter_b_probe(auth_spec) -> reading dict or None reads the
        second core counter /rate_limit does not report;
        its reading joins the same append-only stream and forms its
        own offset-reset windows.

        A pool whose read fails records an error and writes no sample;
        the other pools still collect (DESIGN.md section 5). Stamp
        gathering then runs against every window known from readings,
        including this round's.
        """
        now = int(time.time()) if now is None else int(now)
        run_id = run_id or f"{now}-{uuid.uuid4().hex[:8]}"
        result = CollectResult(run_id=run_id)
        for pool in pools:
            auth = self.fixed_credentials.get(pool)
            if auth is None:
                result.errors.append(f"{pool}: no fixed credential "
                                     f"configured")
                continue
            try:
                status, payload = fetcher(auth)
                reading = _parse_rate_limit(pool, status, payload,
                                            now, run_id)
            except Exception as e:
                result.errors.append(f"{pool}: {type(e).__name__}: {e}")
                continue
            self.store.append_reading(reading)
            result.readings.append(reading)
            if counter_b_probe is not None:
                try:
                    probe = counter_b_probe(auth)
                    if probe:
                        reading_b = _parse_counter_b(
                            pool, probe, now, run_id)
                        self.store.append_reading(reading_b)
                        result.readings.append(reading_b)
                except Exception as e:
                    result.errors.append(
                        f"{pool}: counter_b {type(e).__name__}: {e}")
        self._gather(result)
        return result

    def _gather(self, result):
        offset = self.store.inbox_offset()
        events, new_offset = self.store.read_inbox(offset)
        if not events:
            if new_offset != offset:
                self.store.save_inbox_offset(new_offset)
            return
        seen = {s.event_id for s in self.store.load_stamps()
                if s.event_id}
        seen |= {q.get("event_id") for q in self.store.load_quarantine()
                 if not q.get("alarm_only")}
        windows = {}
        for r in self.store.load_readings():
            windows.setdefault(r.pool, set()).add(r.reset_at)
        for event in events:
            self._gather_one(event, windows, seen, result)
        self.store.save_inbox_offset(new_offset)

    def _quarantine(self, event, reason, result, alarm_only=False):
        if self.store.append_quarantine({
                "event_id": event.get("event_id"), "reason": reason,
                "alarm_only": alarm_only, "event": event}):
            result.quarantined += 1

    def _gather_one(self, event, windows, seen, result):
        event_id = event.get("event_id")
        if event_id in seen:
            result.duplicates += 1
            return
        seen.add(event_id)
        ts = event.get("ts")
        if not isinstance(ts, int) or isinstance(ts, bool):
            self._quarantine(event, "malformed_event", result)
            result.errors.append(f"event {event_id}: malformed ts")
            return
        if ts < self.cutover_epoch:
            result.skipped_pre_cutover += 1
            return
        if event.get("quarantine_reason"):
            self._quarantine(event, event["quarantine_reason"], result)
            return
        label = event.get("credential_label")
        if label in EXCLUDED_CREDENTIAL_LABELS:
            result.excluded += 1
            return
        pool = self.pool_by_label.get(label)
        if pool is None:
            # Unregistered bucket: no pool, no guessing (section 1).
            self._quarantine(event, "unregistered_credential", result)
            result.errors.append(
                f"event {event_id}: unregistered credential bucket "
                f"{label!r}")
            return
        category = event.get("category")
        if category not in CATEGORIES:
            self._quarantine(event, "unknown_category", result)
            result.errors.append(
                f"event {event_id}: category {category!r} not in enum")
            return
        if not any(reset - WINDOW_SECONDS <= ts < reset
                   for reset in windows.get(pool, ())):
            self._quarantine(event, "outside_known_window", result)
            return
        self.store.append_stamp(AttributionStamp(
            ts=ts, pool=pool, actor=str(event.get("actor") or ""),
            category=category, count=1, event_id=event_id or "",
            credential_label=str(label)))
        result.stamps += 1
        if category == "unclassified":
            # Stamp stands, alarm alongside: defect signal (6709).
            self._quarantine(event, "unclassified", result,
                             alarm_only=True)
            result.errors.append(
                f"event {event_id}: unclassified stamp (emission "
                f"defect)")


def default_fetcher(auth_spec):
    """GET /rate_limit through the existing transport, auth by spec.

    The explicit If-None-Match keeps the transport's ETag cache from
    answering a later round with a stale body: a reading must be the
    live value at observed_at, never a cached one.
    """
    from gh.transport import request_raw

    status, _headers, payload = request_raw(
        "GET", "/rate_limit", auth=auth_spec,
        headers={"If-None-Match": "gitmonitor-no-cache"})
    return status, payload


def default_counter_b_probe(auth_spec):
    """Second-counter reading via transport probe."""
    from gh.transport import probe_counter_b_reading

    label = "clerk-pat" if auth_spec == "env:CLERK_GH_TOKEN" \
        else "member"
    return probe_counter_b_reading(label, "collector",
                                   auth=auth_spec,
                                   auth_label=label)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Git monitor collector: one round "
                    "(by940528-sudo/muse-ops#810).")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--cutover-epoch", type=int, default=0)
    parser.add_argument("--pools", default=",".join(POOLS))
    args = parser.parse_args(argv)
    collector = Collector(Store(args.data_dir),
                          cutover_epoch=args.cutover_epoch)
    result = collector.collect(
        default_fetcher, counter_b_probe=default_counter_b_probe,
        pools=tuple(p for p in args.pools.split(",") if p))
    print(json.dumps({
        "run_id": result.run_id, "ok": result.ok,
        "readings": [asdict(r) for r in result.readings],
        "stamps": result.stamps, "quarantined": result.quarantined,
        "skipped_pre_cutover": result.skipped_pre_cutover,
        "duplicates": result.duplicates, "errors": result.errors,
    }, ensure_ascii=False, sort_keys=True))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
