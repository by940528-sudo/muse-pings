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

CLI exit codes: 0 = healthy, 3 = wake requested (wake file written),
2 = faults present but inside per-set cooldown (no wake).
"""
from __future__ import annotations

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
    return {"faults": faults, "age_min": age / 60.0,
            "generated_at": generated_at}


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


def run_guard(*, payload_path=None, heartbeat_path=None,
              state_path, wake_path=None, now=None,
              max_age_seconds=DEFAULT_MAX_AGE_SECONDS,
              heartbeat_max_age_seconds=
              DEFAULT_HEARTBEAT_MAX_AGE_SECONDS,
              write_heartbeat=True):
    """One guard cycle. Returns the result dict (also the wake-file
    content when a wake is requested).

    With payload_path: publish-health check (systemd timer side);
    writes the heartbeat. With heartbeat_path only: guard-liveness
    check (hook side); must not write the heartbeat it checks.
    """
    now = int(time.time()) if now is None else int(now)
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
              "wake": wake, "reason": reason, "detail": detail}
    if write_heartbeat and heartbeat_path and payload_path:
        _atomic_write_json(heartbeat_path, {
            "last_run": now, "faults": result["faults"],
            "wake": wake, "reason": reason})
    if wake and wake_path:
        _atomic_write_json(wake_path, result)
    return result


def main(argv=None):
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
    parser.add_argument("--max-age-seconds", type=int,
                        default=DEFAULT_MAX_AGE_SECONDS)
    args = parser.parse_args(argv)
    cfg = {}
    if args.config:
        with open(args.config, encoding="utf-8") as f:
            cfg = json.load(f)
    data_dir = os.path.expanduser(cfg.get("data_dir") or ".")
    payload = args.payload or os.path.expanduser(
        cfg.get("out_path") or os.path.join(data_dir, "payload.json"))
    state = args.state or os.path.join(data_dir, "guard-state.json")
    wake_file = args.wake_file or os.path.join(
        data_dir, "guard-wake.json")
    heartbeat = args.heartbeat or os.path.join(
        data_dir, "guard-heartbeat.json")
    if args.check_heartbeat:
        result = run_guard(
            heartbeat_path=heartbeat,
            state_path=os.path.join(data_dir,
                                    "guard-hook-state.json"),
            wake_path=wake_file, write_heartbeat=False)
    else:
        result = run_guard(
            payload_path=payload, heartbeat_path=heartbeat,
            state_path=state, wake_path=wake_file,
            max_age_seconds=args.max_age_seconds)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    if result["wake"]:
        return 3
    return 2 if result["faults"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
