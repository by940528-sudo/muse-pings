"""Install-time config check/write for the Git monitor (ops#864).

Usage:
  python3 -m gitmonitor.deploy.install --check <config.json>
  python3 -m gitmonitor.deploy.install --write <config.json>
      [--cutover-epoch N]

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
    "cutover_epoch": 0,
    "clerk_reading_source": "transport",
    "repos": ["by940528-sudo/muse-ops", "by940528-sudo/muse-pings",
              "by940528-sudo/muse-trpg", "by940528-sudo/muse-btc",
              "by940528-sudo/muse-exp", "by940528-sudo/muse-math",
              "by940528-sudo/sword-world-2-5"],
    "mirror": True,
    "repo": "by940528-sudo/muse-pings",
}


def main(argv=None, home=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Git monitor deploy config (ops#864).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", metavar="CONFIG")
    group.add_argument("--write", metavar="CONFIG")
    parser.add_argument("--cutover-epoch", type=int, default=0)
    parser.add_argument("--force", action="store_true",
                        help="--write: overwrite an existing config")
    args = parser.parse_args(argv)
    try:
        if args.write:
            cfg = dict(EXAMPLE)
            cfg["cutover_epoch"] = args.cutover_epoch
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
        else:
            with open(os.path.expanduser(args.check),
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
