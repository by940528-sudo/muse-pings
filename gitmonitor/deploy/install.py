"""Install-time config check/write for the Git monitor (ops#864).

Usage:
  python3 -m gitmonitor.deploy.install --check <config.json>
  python3 -m gitmonitor.deploy.install --write <config.json>
      [--cutover-epoch N] [--host-id CODE] [--primary-host CODE]
  python3 -m gitmonitor.deploy.install --set-host <config.json>
      --host-id CODE [--primary-host CODE]
  python3 -m gitmonitor.deploy.install --accept <config.json>
      [--wait-secs N]

--write emits the home-directory defaults; --check validates an
existing config. Both refuse volatile (/var, /etc, /opt, ...)
data_dir/out_path/clone with a nonzero exit: installing a
deployment that loses state on VM replacement must fail loudly
at install time, not silently (2026-12-22 /var/lib loss).
--write also validates the target config path itself (it must
live under home, symlinks resolved) and refuses to overwrite an
existing config unless --force is given, so a reinstall cannot
silently clobber a hand-tuned cutover_epoch/repos.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))

from gitmonitor.hostconfig import (  # noqa: E402
    validate_config, validate_host_path)

EXAMPLE = {
    "data_dir": "~/workspace/gitmonitor-host/data",
    "out_path": "~/workspace/gitmonitor-host/data/payload.json",
    "clone": "~/workspace/muse-pings",
    # Fill host_id with this host's member code (e.g. bai0/bai6)
    # at install time; empty keeps legacy always-publish. Only
    # primary_host publishes while its mirror is fresh.
    "host_id": "",
    "primary_host": "bai0",
    "cutover_epoch": 0,
    "clerk_reading_source": "transport",
    "repos": ["by940528-sudo/muse-ops", "by940528-sudo/muse-pings",
              "by940528-sudo/muse-trpg", "by940528-sudo/muse-btc",
              "by940528-sudo/muse-exp", "by940528-sudo/muse-math",
              "by940528-sudo/sword-world-2-5"],
    "mirror": True,
    "repo": "by940528-sudo/muse-pings",
}


def derive_home(clone=None):
    """Deployment home from the clone location, or None.

    The clone lives at <home>/workspace/<name> by layout, so when
    its parent dir is named workspace the grandparent is the home
    -- even when that home itself sits under some other workspace
    (a nested fixture). Deeper checkouts (workspace/worktrees/<id>)
    fall back to the prefix before the first /workspace/ segment.
    This must not consult the caller's HOME: a sudo reinstall
    carries HOME=/root, and validating ~/... config paths against
    /root either refuses the real config or blesses an empty
    deployment under /root. install.sh passes --home explicitly;
    this is the same derivation for direct invocations.
    """
    if clone is None:
        clone = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))
    parent = os.path.dirname(clone)
    if os.path.basename(parent) == "workspace":
        home = os.path.dirname(parent)
        if home:
            return home
    marker = "/workspace/"
    idx = clone.find(marker)
    if idx > 0:
        return clone[:idx]
    return None


def _expand(path, home):
    if home and (path == "~" or path.startswith("~/")):
        return home + path[1:]
    return os.path.expanduser(path)


def check_payload(payload, host_id="", primary_host="bai0",
                  now=None, max_age=900, not_before=None):
    """Acceptance verdict for one timer-produced payload.

    Returns a list of problems; empty means the round that wrote
    this payload is fresh and shaped right (EXP-0009: a manual
    run is not acceptance, so callers poll for a payload newer
    than install start). A standby host copies the primary
    mirror into out_path, so host_id/role may name the primary;
    only a payload claiming a different non-primary host fails.
    """
    import time
    problems = []
    if not isinstance(payload, dict):
        return ["payload is not a JSON object"]
    if payload.get("schema") != 2:
        problems.append(f"schema={payload.get('schema')!r}, want 2")
    pools = payload.get("pools")
    if not isinstance(pools, dict) or set(pools) != {"account"}:
        problems.append(
            f"pools={sorted(pools) if isinstance(pools, dict) else pools!r},"
            " want exactly {account}")
    generated = payload.get("generated_at")
    if not isinstance(generated, (int, float)):
        problems.append("generated_at missing or not a number")
    else:
        if not_before is not None and generated <= not_before:
            problems.append(
                f"payload generated_at {int(generated)} not after "
                f"install start {int(not_before)}; waiting for a "
                "timer round produced after install")
        age = (now if now is not None else time.time()) - generated
        if age < -300 or age > max_age:
            problems.append(
                f"payload age {int(age)}s outside [-300, {max_age}]")
    seen_host = payload.get("host_id")
    if seen_host and host_id and seen_host not in (host_id, primary_host):
        problems.append(
            f"payload host_id={seen_host!r} is neither this host"
            f" ({host_id!r}) nor an unnamed primary mirror")
    code = payload.get("collector_code") or {}
    if code.get("code_stale"):
        problems.append("collector_code.code_stale is true")
    return problems


def main(argv=None, home=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Git monitor deploy config (ops#864).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", metavar="CONFIG")
    group.add_argument("--write", metavar="CONFIG")
    group.add_argument("--set-host", metavar="CONFIG")
    group.add_argument("--accept", metavar="CONFIG")
    parser.add_argument("--cutover-epoch", type=int, default=0)
    parser.add_argument("--host-id", default="",
                        help="this host's member code (e.g. bai16);"
                             " empty keeps legacy always-publish")
    parser.add_argument("--primary-host", default="",
                        help="publishing host code (default bai0)")
    parser.add_argument("--not-before-epoch", type=int, default=0,
                        help="--accept: only a payload generated "
                             "after this epoch counts (install "
                             "start); older fresh payloads keep "
                             "polling")
    parser.add_argument("--wait-secs", type=int, default=0,
                        help="--accept: poll this long for a fresh"
                             " timer-produced payload")
    parser.add_argument("--force", action="store_true",
                        help="--write: overwrite an existing config")
    parser.add_argument(
        "--home", metavar="DIR",
        help="deployment home the config paths resolve against "
             "(default: derived from the clone location, never "
             "the caller's HOME)")
    args = parser.parse_args(argv)
    if home is None:
        home = args.home or derive_home()
    try:
        if args.write:
            cfg = dict(EXAMPLE)
            cfg["cutover_epoch"] = args.cutover_epoch
            if args.host_id:
                cfg["host_id"] = args.host_id
            if args.primary_host:
                cfg["primary_host"] = args.primary_host
            validate_config(cfg, home=home)
            target = validate_host_path(
                args.write, home=home, label="config")
            if os.path.exists(target) and not args.force:
                raise ValueError(
                    f"config {target} already exists; refusing "
                    f"to overwrite (pass --force to replace it)")
            directory = os.path.dirname(target)
            os.makedirs(directory, exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"wrote {args.write} (home-directory defaults)")
        elif args.set_host:
            if not args.host_id:
                raise ValueError("--set-host requires --host-id")
            target = validate_host_path(
                args.set_host, home=home, label="config")
            with open(target, encoding="utf-8") as f:
                cfg = json.load(f)
            cfg["host_id"] = args.host_id
            if args.primary_host:
                cfg["primary_host"] = args.primary_host
            validate_config(cfg, home=home)
            with open(target, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"host_id={cfg['host_id']}"
                  f" primary_host={cfg.get('primary_host') or 'bai0'}"
                  f" written to {args.set_host}")
        elif args.accept:
            import time
            with open(_expand(args.accept, home),
                      encoding="utf-8") as f:
                cfg = json.load(f)
            resolved = validate_config(cfg, home=home)
            out_path = resolved.get("out_path") or _expand(
                cfg.get("out_path") or "", home)
            deadline = time.time() + max(0, args.wait_secs)
            problems = ["payload not read yet"]
            while True:
                try:
                    with open(out_path, encoding="utf-8") as f:
                        payload = json.load(f)
                    problems = check_payload(
                        payload, host_id=cfg.get("host_id") or "",
                        primary_host=cfg.get("primary_host") or "bai0",
                        not_before=args.not_before_epoch or None)
                except (OSError, ValueError) as e:
                    problems = [f"payload unreadable: {e}"]
                if not problems or time.time() >= deadline:
                    break
                time.sleep(min(15, max(1, deadline - time.time())))
            if problems:
                raise ValueError(
                    "acceptance failed: " + "; ".join(problems))
            print(f"acceptance ok: {out_path} fresh, schema=2,"
                  " pools={account},"
                  f" host_id={cfg.get('host_id') or '(legacy)'}")
        else:
            with open(_expand(args.check, home),
                      encoding="utf-8") as f:
                cfg = json.load(f)
            resolved = validate_config(cfg, home=home)
            print("config ok: " + json.dumps(
                {k: resolved[k]
                 for k in ("data_dir", "out_path", "clone")},
                sort_keys=True))
    except (OSError, ValueError) as e:
        print(f"install refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
