"""Host config validation for the Git monitor deploy (ops#864).

2026-12-22 a second silent failure: state under /var/lib vanished
with the VM surface and collection wedged permanently. The deploy
package defaulted data_dir to the volatile zone and install never
checked. Now: defaults live under the home directory (the durable
surface), and validation refuses volatile locations loudly at
install/start time instead of silently installing a deployment
that loses state on VM replacement.
"""
from __future__ import annotations

import os

# Zones that do not survive VM replacement on this host surface.
VOLATILE_PREFIXES = ("/var", "/etc", "/opt", "/tmp", "/run", "/usr")

DEFAULT_DATA_DIR = "~/.local/share/gitmonitor"
DEFAULT_OUT_PATH = "~/.local/share/gitmonitor/payload.json"
DEFAULT_CLONE = "~/workspace/muse-pings"

# Config keys that must point at durable storage.
PATH_KEYS = ("data_dir", "out_path", "clone")


def _norm(path, home):
    expanded = str(path)
    if expanded == "~" or expanded.startswith("~/"):
        expanded = os.path.join(home, expanded[2:])
    return os.path.normpath(expanded)


def validate_config(cfg, home=None):
    """Return a normalized copy of cfg or raise ValueError.

    data_dir/out_path/clone default under home when absent; when
    present they must resolve under home and outside every volatile
    prefix. Relative paths are refused: a systemd unit's working
    directory is not a durable-storage promise.
    """
    home = os.path.normpath(home or os.path.expanduser("~"))
    out = dict(cfg or {})
    out.setdefault("data_dir", DEFAULT_DATA_DIR)
    out.setdefault("out_path", DEFAULT_OUT_PATH)
    out.setdefault("clone", DEFAULT_CLONE)
    for key in PATH_KEYS:
        raw = out[key]
        if not isinstance(raw, str) or not raw:
            raise ValueError(f"{key} must be a non-empty path string")
        if not (raw.startswith("/") or raw == "~"
                or raw.startswith("~/")):
            raise ValueError(
                f"{key}={raw!r} is relative; use an absolute path "
                f"under the home directory ({home})")
        resolved = _norm(raw, home)
        for prefix in VOLATILE_PREFIXES:
            if resolved == prefix or resolved.startswith(prefix + "/"):
                raise ValueError(
                    f"{key}={raw!r} resolves to {resolved}, inside "
                    f"volatile zone {prefix}: state there is lost "
                    f"on VM replacement (ops#864). Put it under "
                    f"the home directory ({home}).")
        if resolved != home and not resolved.startswith(home + "/"):
            raise ValueError(
                f"{key}={raw!r} resolves to {resolved}, outside "
                f"the home directory ({home}); the home directory "
                f"is the durable surface for this deploy (ops#864).")
        out[key] = resolved
    return out
