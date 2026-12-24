"""Publish-health guard for the Git monitor host (ops#864).

Replaces the old team-quota-timer-guard hook logic that caused the
2026-12-22 panel freeze to go unreported for 39 minutes:

- Wake cooldown is per fault set, never global. A fault set that has
  not been seen before (or that cleared and came back) wakes
  immediately, whatever other fault sets are cooling down. The same
  fault set wakes again only after it has persisted REWAKE_SECONDS
  since the last wake for that set.
- Publish health is checked by a systemd timer running this module
  (gitmonitor/deploy/gitmonitor-guard.timer), not by the hook. The
  hook only watches unit liveness and turns the wake-request file
  this module writes into an agent wake. Reason for the split
  (ops#864 item 2, option B): on 2026-12-22 the hook was invoked for
  ~50 minutes with duration_ms=0 and never ran its script, so any
  check living only in the hook is blind exactly when the hook
  runtime is broken. A systemd timer is an independent execution
  surface; and the guard writes a heartbeat every run, so the hook
  (or anything else) can detect a dead guard timer via
  --check-heartbeat, and the guard can detect a dead collector via
  payload staleness. Each side watches the other; neither is the
  only witness of its own health.
- Payload age is never a sentinel. Missing / unparseable / future
  generated_at are explicit fault codes with age_min=None. The old
  guard reported age_min=-1 for a payload that existed and was
  fresh and force-ran a round on that misjudgement (ops#864 item
  5.1); here a negative age can only surface as payload_future,
  a named fault, never as a number a caller might compare wrong.

Wake-file protocol (guard-wake.json, one file shared by the timer
side and the hook --check-heartbeat side):
- Each wake is an entry {wake_id, source, at, faults, reason,
  detail} in the file's "wakes" list; top-level faults/at are the
  union/latest over entries. source is "payload" (timer) or
  "heartbeat" (hook). A new wake replaces only its own source's
  entry and preserves the other source's unconsumed entry, so the
  two writers never swallow each other. All read-merge-write and
  consume operations hold an flock on guard-wake.json.lock.
- A healthy cycle clears its own source's entry (deleting the
  file when no entry remains): a cleared fault leaves no stale
  wake behind. A cooldown cycle touches nothing: an unconsumed
  wake stays readable, and a consumed one is not recreated, so
  the same fault set never re-wakes inside its cooldown.
- The hook consumes with --consume-wake (or consume_wake()):
  under the lock the file is atomically renamed aside and read,
  so a wake written after the rename lands in a fresh file and
  is not deleted unseen. The hook must dedupe delivered wake_ids
  (source:at:fault-set) -- a writer that loaded the file just
  before a consume can re-merge an already-delivered entry, and
  dedupe by wake_id is what makes that harmless.

CLI exit codes: 0 = healthy, 3 = wake requested (wake file written)
or, with --consume-wake, a wake was consumed; 2 = faults present
but inside per-set cooldown (no wake); 1 = config refused.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import sys
import time

# Same fault set re-wakes after persisting this long since last wake.
REWAKE_SECONDS = 45 * 60
# Payload older than this is a publish failure (collector runs 5-min).
DEFAULT_MAX_AGE_SECONDS = 15 * 60
# generated_at this far in the future is clock skew, not a fault.
FUTURE_SKEW_SECONDS = 120
# Guard heartbeat older than this means the guard timer is dead
# (guard runs every 5 minutes; two missed cycles plus slack).
DEFAULT_HEARTBEAT_MAX_AGE_SECONDS = 12 * 60


def fault_key(faults):
    """Canonical identity of a fault set: sorted unique codes."""
    return "+".join(sorted(set(faults)))


def decide_wake(faults, state, now, rewake_seconds=REWAKE_SECONDS):
    """Per-fault-set cooldown decision. Pure; mutates and returns
    (wake, reason, state).

    state: {fault_key: {"first_seen": epoch, "last_wake": epoch,
    "last_seen": epoch}}. Sets not present in the current faults are
    dropped, so a fault that clears and recurs is a new set and
    wakes immediately. There is deliberately no global timestamp:
    one fault set's wake must never suppress another's (ops#864
    item 1; the old global 6h cooldown hid two later faults).
    """
    now = int(now)
    state = dict(state or {})
    if not faults:
        return False, "healthy", {}
    key = fault_key(faults)
    entry = state.get(key)
    # Keep only the current set: other sets have cleared (or changed
    # into this one, which is itself a new set and wakes below).
    state = {key: entry} if entry else {}
    if entry is None:
        state[key] = {"first_seen": now, "last_wake": now,
                      "last_seen": now}
        return True, "new_fault_set", state
    entry = dict(entry)
    entry["last_seen"] = now
    state[key] = entry
    if now - int(entry.get("last_wake") or 0) >= rewake_seconds:
        entry["last_wake"] = now
        return True, "fault_set_persisted", state
    return False, "cooldown_same_fault_set", state


def check_payload(payload_path, now,
                  max_age_seconds=DEFAULT_MAX_AGE_SECONDS):
    """Publish-health faults for the payload at payload_path.

    Returns {"faults": [codes], "age_min": float|None,
    "generated_at": int|None}. age_min is None whenever it cannot
    be computed honestly; it is never negative.
    """
    now = int(now)
    try:
        with open(payload_path, encoding="utf-8") as f:
            payload = json.load(f)
    except FileNotFoundError:
        return {"faults": ["payload_missing"], "age_min": None,
                "generated_at": None}
    except (OSError, ValueError):
        return {"faults": ["payload_unparseable"], "age_min": None,
                "generated_at": None}
    generated_at = payload.get("generated_at") \
        if isinstance(payload, dict) else None
    if not isinstance(generated_at, int) \
            or isinstance(generated_at, bool):
        return {"faults": ["payload_no_generated_at"],
                "age_min": None, "generated_at": None}
    age = now - generated_at
    if age < -FUTURE_SKEW_SECONDS:
        return {"faults": ["payload_future"], "age_min": None,
                "generated_at": generated_at}
    age = max(age, 0)
    faults = ["publish_stale"] if age > max_age_seconds else []
    # A payload that cannot name the code that produced it, or
    # whose producing code lags the newest merged code the host
    # itself fetched, is a deployment fault: merged fixes that
    # never reach the host must wake, not silently wait for an
    # acceptance read-back to notice missing behaviour.
    code = payload.get("collector_code") \
        if isinstance(payload, dict) else None
    if not isinstance(code, dict) or not code.get("head"):
        faults.append("collector_code_unknown")
    elif code.get("code_stale") is True:
        # Code-path divergence (ops#908): merged code the host
        # clone does not run, or dirty tracked code it runs
        # instead. Faults even when the shas match (dirty tree).
        faults.append("collector_code_stale")
    elif code.get("code_stale") is not False \
            and code.get("origin_main") \
            and code["head"] != code["origin_main"]:
        # Legacy payload (pre-ops#908 collector, or a round whose
        # code diff could not be computed): no code_stale verdict
        # to trust, so keep the sha comparison -- unknown must
        # not read as fresh. A payload with code_stale=False is
        # current code lagging origin/main only by clerk data
        # commits, which is steady state, not a fault.
        faults.append("collector_code_stale")
    return {"faults": faults, "age_min": age / 60.0,
            "generated_at": generated_at,
            "host_id": payload.get("host_id")
            if isinstance(payload, dict) else None}


def check_heartbeat(heartbeat_path, now,
                    max_age_seconds=DEFAULT_HEARTBEAT_MAX_AGE_SECONDS):
    """Faults if the guard itself has not run recently.

    This is the escalation path for ops#864 item 2: a guard that is
    invoked but never executes (duration_ms=0, no script log) leaves
    a stale heartbeat, which the hook side checks with the same
    per-set cooldown, so a dead guard wakes instead of silencing.
    """
    now = int(now)
    try:
        with open(heartbeat_path, encoding="utf-8") as f:
            beat = json.load(f)
        last_run = int(beat["last_run"])
    except FileNotFoundError:
        return {"faults": ["guard_heartbeat_missing"],
                "age_min": None, "last_run": None}
    except (OSError, ValueError, KeyError, TypeError):
        return {"faults": ["guard_heartbeat_unparseable"],
                "age_min": None, "last_run": None}
    age = now - last_run
    if age < -FUTURE_SKEW_SECONDS:
        return {"faults": ["guard_heartbeat_future"],
                "age_min": None, "last_run": last_run}
    age = max(age, 0)
    faults = ["guard_stale"] if age > max_age_seconds else []
    return {"faults": faults, "age_min": age / 60.0,
            "last_run": last_run}


def _atomic_write_json(path, obj):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


@contextlib.contextmanager
def _wake_lock(wake_path):
    """Serialize wake-file writers/consumer on one host (flock)."""
    directory = os.path.dirname(os.path.abspath(wake_path))
    os.makedirs(directory, exist_ok=True)
    fd = os.open(wake_path + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _wake_entries(wake_path):
    """Unconsumed wake entries in the file; [] when absent/bad.

    Tolerates the pre-protocol single-result shape (no "wakes"
    list) by treating it as one payload entry, so an upgrade does
    not drop a pending wake.
    """
    data = _load_json(wake_path, None)
    if not isinstance(data, dict):
        return []
    wakes = data.get("wakes")
    if isinstance(wakes, list):
        return [w for w in wakes if isinstance(w, dict)]
    if data.get("wake"):
        return [{"wake_id": "payload:%s:%s" % (
                    data.get("at"), fault_key(data.get("faults")
                                               or [])),
                 "source": "payload", "at": data.get("at"),
                 "faults": data.get("faults") or [],
                 "reason": data.get("reason"),
                 "detail": data.get("detail") or {}}]
    return []


def _write_wake_file(wake_path, entries):
    if not entries:
        try:
            os.unlink(wake_path)
        except FileNotFoundError:
            pass
        return
    faults = sorted({f for e in entries
                     for f in (e.get("faults") or [])})
    _atomic_write_json(wake_path, {
        "at": max(int(e.get("at") or 0) for e in entries),
        "faults": faults, "wake": True,
        "reason": entries[-1].get("reason"),
        "detail": entries[-1].get("detail") or {},
        "wakes": entries})


def _merge_wake(wake_path, entry):
    """Insert/replace this source's entry, keep the other's."""
    with _wake_lock(wake_path):
        entries = [e for e in _wake_entries(wake_path)
                   if e.get("source") != entry["source"]]
        entries.append(entry)
        _write_wake_file(wake_path, entries)


def _clear_wake(wake_path, source):
    """Healthy cycle: drop this source's entry only."""
    with _wake_lock(wake_path):
        entries = [e for e in _wake_entries(wake_path)
                   if e.get("source") != source]
        _write_wake_file(wake_path, entries)


def consume_wake(wake_path):
    """Hook side: atomically take the pending wakes, or [].

    Renames the file aside under the lock before reading, so a
    wake merged after the rename starts a fresh file instead of
    being deleted unseen. Caller dedupes by wake_id.
    """
    with _wake_lock(wake_path):
        if not os.path.exists(wake_path):
            return []
        taken = "%s.consumed-%d" % (wake_path, os.getpid())
        os.replace(wake_path, taken)
    try:
        return _wake_entries(taken)
    finally:
        try:
            os.unlink(taken)
        except FileNotFoundError:
            pass


def run_guard(*, payload_path=None, heartbeat_path=None,
              state_path, wake_path=None, now=None, role=None,
              max_age_seconds=DEFAULT_MAX_AGE_SECONDS,
              heartbeat_max_age_seconds=
              DEFAULT_HEARTBEAT_MAX_AGE_SECONDS,
              write_heartbeat=True, source=None):
    """One guard cycle. Returns the result dict.

    With payload_path: publish-health check (systemd timer side,
    source="payload"); writes the heartbeat. With heartbeat_path
    only: guard-liveness check (hook side, source="heartbeat");
    must not write the heartbeat it checks. Wake-file handling
    follows the protocol in the module docstring: wake merges
    this source's entry, healthy clears it, cooldown leaves the
    file untouched.
    """
    now = int(time.time()) if now is None else int(now)
    if source is None:
        source = "payload" if payload_path else "heartbeat"
    faults, detail = [], {}
    if payload_path:
        detail["payload"] = check_payload(
            payload_path, now, max_age_seconds)
        faults += detail["payload"]["faults"]
    if heartbeat_path and not payload_path:
        detail["heartbeat"] = check_heartbeat(
            heartbeat_path, now, heartbeat_max_age_seconds)
        faults += detail["heartbeat"]["faults"]
    state = _load_json(state_path, {})
    if not isinstance(state, dict):
        state = {}
    wake, reason, state = decide_wake(faults, state, now)
    _atomic_write_json(state_path, state)
    result = {"at": now, "faults": sorted(set(faults)),
              "wake": wake, "reason": reason, "detail": detail,
              "source": source, "role": role}
    if wake:
        result["wake_id"] = "%s:%d:%s" % (
            source, now, fault_key(result["faults"]))
    if write_heartbeat and heartbeat_path and payload_path:
        _atomic_write_json(heartbeat_path, {
            "last_run": now, "faults": result["faults"],
            "wake": wake, "reason": reason, "role": role})
    if wake_path:
        if wake:
            _merge_wake(wake_path, {
                "wake_id": result["wake_id"], "source": source,
                "at": now, "faults": result["faults"],
                "reason": reason, "detail": detail})
        elif not faults:
            _clear_wake(wake_path, source)
        # Cooldown: leave any unconsumed wake readable and never
        # recreate a consumed one for the same fault set.
    return result


def main(argv=None, home=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Git monitor publish-health guard (ops#864). "
                    "Exit 0 healthy, 3 wake requested, "
                    "2 faults in per-set cooldown.")
    parser.add_argument("--config",
                        help="host config JSON (data_dir/out_path)")
    parser.add_argument("--payload", help="payload path override")
    parser.add_argument("--state", help="cooldown state path")
    parser.add_argument("--wake-file", help="wake-request output")
    parser.add_argument("--heartbeat", help="heartbeat path")
    parser.add_argument("--check-heartbeat", action="store_true",
                        help="hook side: check guard liveness only")
    parser.add_argument("--consume-wake", action="store_true",
                        help="hook side: atomically take pending "
                             "wakes from the wake file and print "
                             "them (exit 3 if any, else 0)")
    parser.add_argument("--max-age-seconds", type=int,
                        default=DEFAULT_MAX_AGE_SECONDS)
    args = parser.parse_args(argv)
    cfg = {}
    if args.config:
        # Same durable-storage refusal as install/collection
        # (ops#864): a guard writing state/wake files into a
        # volatile zone would lose them on VM replacement.
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        from gitmonitor.hostconfig import validate_config
        try:
            with open(os.path.expanduser(args.config),
                      encoding="utf-8") as f:
                cfg = validate_config(json.load(f), home=home)
        except (OSError, ValueError) as e:
            print(f"guard refused: {e}", file=sys.stderr)
            return 1
    # Primary/standby role (ops#1008): a standby host's out_path
    # carries the primary mirror payload, so freshness checks pass
    # without this host publishing; the heartbeat records the role
    # so a standby round is never mistaken for a dead publisher.
    host_id = cfg.get("host_id") or ""
    role = "standby" if host_id and host_id != (
        cfg.get("primary_host") or "bai0") else "primary"
    data_dir = cfg.get("data_dir") or "."
    # CLI overrides may carry the ~/... form too (ops#1008 class);
    # cfg values are already resolved by validate_config.
    payload = os.path.expanduser(args.payload) if args.payload \
        else cfg.get("out_path") or os.path.join(
            data_dir, "payload.json")
    state = os.path.expanduser(args.state) if args.state \
        else os.path.join(data_dir, "guard-state.json")
    wake_file = os.path.expanduser(args.wake_file) \
        if args.wake_file else os.path.join(
            data_dir, "guard-wake.json")
    heartbeat = os.path.expanduser(args.heartbeat) \
        if args.heartbeat else os.path.join(
            data_dir, "guard-heartbeat.json")
    if args.consume_wake:
        entries = consume_wake(wake_file)
        print(json.dumps({"wakes": entries}, ensure_ascii=False,
                         sort_keys=True))
        return 3 if entries else 0
    if args.check_heartbeat:
        result = run_guard(
            heartbeat_path=heartbeat,
            state_path=os.path.join(data_dir,
                                    "guard-hook-state.json"),
            wake_path=wake_file, write_heartbeat=False, role=role)
    else:
        result = run_guard(
            payload_path=payload, heartbeat_path=heartbeat,
            state_path=state, wake_path=wake_file,
            max_age_seconds=args.max_age_seconds, role=role)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    if result["wake"]:
        return 3
    return 2 if result["faults"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
