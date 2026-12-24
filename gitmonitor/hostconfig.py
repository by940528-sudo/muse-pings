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
    # realpath, not normpath: a symlink inside home pointing at
    # /var must not bypass the volatile-zone refusal. Existing
    # components resolve; a not-yet-created tail is kept as-is.
    return os.path.realpath(expanded)


def validate_host_path(path, home=None, label="path"):
    """Validate one durable-storage path; return it resolved.

    Same rules as the config path keys: absolute or ~/..., under
    home after symlink resolution, outside every volatile prefix.
    Used for the install --write target itself, which is not a
    config key but must not land in a volatile zone either.
    """
    home = os.path.realpath(home or os.path.expanduser("~"))
    if not isinstance(path, str) or not path:
        raise ValueError(f"{label} must be a non-empty path string")
    if not (path.startswith("/") or path == "~"
            or path.startswith("~/")):
        raise ValueError(
            f"{label}={path!r} is relative; use an absolute path "
            f"under the home directory ({home})")
    resolved = _norm(path, home)
    for prefix in VOLATILE_PREFIXES:
        if resolved == prefix or resolved.startswith(prefix + "/"):
            raise ValueError(
                f"{label}={path!r} resolves to {resolved}, inside "
                f"volatile zone {prefix}: state there is lost "
                f"on VM replacement (ops#864). Put it under "
                f"the home directory ({home}).")
    if resolved != home and not resolved.startswith(home + "/"):
        raise ValueError(
            f"{label}={path!r} resolves to {resolved}, outside "
            f"the home directory ({home}); the home directory "
            f"is the durable surface for this deploy (ops#864).")
    return resolved


def validate_config(cfg, home=None):
    """Return a normalized copy of cfg or raise ValueError.

    data_dir/out_path/clone default under home when absent; when
    present they must resolve (symlinks included) under home and
    outside every volatile prefix. Relative paths are refused: a
    systemd unit's working directory is not a durable-storage
    promise.
    """
    home = os.path.realpath(home or os.path.expanduser("~"))
    out = dict(cfg or {})
    out.setdefault("data_dir", DEFAULT_DATA_DIR)
    out.setdefault("out_path", DEFAULT_OUT_PATH)
    out.setdefault("clone", DEFAULT_CLONE)
    # Host identity for primary/standby (ops#1008): primary_host
    # defaults to bai0; host_id empty means a legacy config that
    # predates host identity and keeps publishing as primary.
    out.setdefault("host_id", "")
    out.setdefault("primary_host", "bai0")
    for key in ("host_id", "primary_host"):
        if not isinstance(out[key], str):
            raise ValueError(f"{key} must be a string")
    if not out["primary_host"]:
        raise ValueError("primary_host must be non-empty")
    for key in PATH_KEYS:
        out[key] = validate_host_path(out[key], home=home, label=key)
    return out
