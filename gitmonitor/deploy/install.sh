#!/usr/bin/env bash
# Git monitor install package (by940528-sudo/muse-ops#926): idempotent host install.
# Renders the eight systemd unit templates in systemd/ for this host
# and enables the four timers. Layout: clone at ~/workspace/muse-pings
# (or wherever this script's repo checkout lives), config at
# ~/.config/gitmonitor/config.json, data under the config's data_dir.
#
#   install.sh              install/refresh units, enable timers
#   install.sh --dry-run    print rendered units, write nothing
#   install.sh --prefix DIR blank-checkout acceptance: everything
#                           (home/clone/data/space/config/units)
#                           lands under DIR; no systemctl calls
#
# The home directory is derived from this script's clone location,
# never from the caller's HOME: a guard reinstall under sudo has
# HOME=/root, and taking it at face value renders a whole empty
# deployment under /root while the real one freezes. Set
# GITMONITOR_HOME to override the derivation explicitly.
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLONE="$(cd "$DEPLOY_DIR/../.." && pwd)"

# Print the deployment home for $CLONE, or fail. The clone lives
# at <home>/workspace/<name> by layout, so when its parent dir is
# named workspace the grandparent is the home -- even when that
# home itself sits under some other workspace (a nested fixture).
# Deeper checkouts (workspace/worktrees/<id>) fall back to the
# prefix before the first /workspace/ segment. Either way the
# caller's HOME never decides.
resolve_home_dir() {
  if [[ -n "${GITMONITOR_HOME:-}" ]]; then
    case "$GITMONITOR_HOME" in
      "~") printf '%s' "$HOME" ;;
      "~/"*) printf '%s/%s' "$HOME" "${GITMONITOR_HOME#\~/}" ;;
      *) printf '%s' "$GITMONITOR_HOME" ;;
    esac
    return 0
  fi
  local candidate="" parent="${CLONE%/*}"
  if [[ "${parent##*/}" == workspace ]]; then
    candidate="${parent%/*}"
  fi
  if [[ -z "$candidate" ]]; then
    case "$CLONE" in
      */workspace/*) candidate="${CLONE%%/workspace/*}" ;;
    esac
  fi
  if [[ -n "$candidate" ]]; then
    printf '%s' "$candidate"; return 0
  fi
  if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != root ]]; then
    candidate="$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)"
    if [[ -n "$candidate" ]]; then
      printf '%s' "$candidate"; return 0
    fi
  fi
  # Last resort: the caller's HOME, unless it is root's while the
  # clone lives elsewhere -- that combination is the sudo-reinstall
  # trap, and rendering under /root is worse than refusing loudly.
  if [[ -n "${HOME:-}" && ( "$HOME" != /root || "$CLONE" == /root/* ) ]]; then
    printf '%s' "$HOME"; return 0
  fi
  return 1
}

# Expand a leading ~/ against the derived home, not the caller's.
expand_home() {
  case "$1" in
    "~") printf '%s' "$HOME_DIR" ;;
    "~/"*) printf '%s/%s' "$HOME_DIR" "${1#\~/}" ;;
    *) printf '%s' "$1" ;;
  esac
}

# Read one path key from the config, expanding ~/ against the
# derived home. Prints nothing when the key is absent.
config_path() {
  python3 -c '
import json, sys
home, cfg_path, key = sys.argv[1:4]
try:
    value = json.load(open(cfg_path)).get(key)
except Exception:
    value = None
if value:
    if value == "~" or value.startswith("~/"):
        value = home + value[1:]
    print(value)
' "$HOME_DIR" "$CONFIG" "$1"
}
MODE=install
PREFIX=""
HOST_ID="${GITMONITOR_HOST_ID:-}"
PRIMARY_HOST="${GITMONITOR_PRIMARY_HOST:-}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) MODE=dry-run; shift ;;
    --host-id)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "usage: install.sh --host-id CODE" >&2; exit 2
      fi
      HOST_ID="$2"; shift 2 ;;
    --primary-host)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "usage: install.sh --primary-host CODE" >&2; exit 2
      fi
      PRIMARY_HOST="$2"; shift 2 ;;
    --prefix)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "usage: install.sh [--dry-run | --prefix DIR]" >&2; exit 2
      fi
      MODE=prefix; PREFIX="$2"; shift 2 ;;
    *) echo "install.sh: unknown arg $1" >&2; exit 2 ;;
  esac
done
HOST_ARGS=()
[[ -n "$HOST_ID" ]] && HOST_ARGS+=(--host-id "$HOST_ID")
[[ -n "$PRIMARY_HOST" ]] && HOST_ARGS+=(--primary-host "$PRIMARY_HOST")

if [[ "$MODE" == prefix ]]; then
  if [[ -z "$PREFIX" || "$PREFIX" == / ]]; then
    echo "usage: install.sh [--dry-run | --prefix DIR]" >&2; exit 2
  fi
  HOME_DIR="$PREFIX/home"
  CLONE="$PREFIX/clone"
  DATA_DIR="$PREFIX/data"
  SPACE_DIR="$PREFIX/space"
  CONFIG="$PREFIX/config.json"
  UNIT_DIR="$PREFIX/units"
  mkdir -p "$HOME_DIR" "$CLONE" "$DATA_DIR" "$SPACE_DIR" "$UNIT_DIR"
  # blank acceptance: deploy dir inside the prefix clone
  mkdir -p "$CLONE/gitmonitor"
  # refresh, never nest: clear any previous copy first so a second
  # --prefix run cannot create deploy/deploy/ or leave stale files
  if [[ "$DEPLOY_DIR" != "$CLONE/gitmonitor/deploy" ]]; then
    rm -rf "$CLONE/gitmonitor/deploy"
    mkdir -p "$CLONE/gitmonitor/deploy"
    cp -r "$DEPLOY_DIR/." "$CLONE/gitmonitor/deploy/"
  fi
  DEPLOY_DIR="$CLONE/gitmonitor/deploy"
  if [[ ! -f "$CONFIG" ]]; then
    python3 - "$DEPLOY_DIR/config.example.json" "$CONFIG" "$DATA_DIR" "$CLONE" "$HOST_ID" "$PRIMARY_HOST" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
cfg["data_dir"] = sys.argv[3]
cfg["out_path"] = sys.argv[3] + "/payload.json"
cfg["clone"] = sys.argv[4]
if sys.argv[5]:
    cfg["host_id"] = sys.argv[5]
if sys.argv[6]:
    cfg["primary_host"] = sys.argv[6]
json.dump(cfg, open(sys.argv[2], "w"), ensure_ascii=False, indent=2)
PY
  elif [[ -n "$HOST_ID" || -n "$PRIMARY_HOST" ]]; then
    # prefix 重跑带新 host_id/primary_host 时就地更新已有 config，
    # 与非 prefix 分支 --set-host 同口径，不静默留旧值。
    python3 - "$CONFIG" "$HOST_ID" "$PRIMARY_HOST" <<'PYEOF'
import json, sys
cfg = json.load(open(sys.argv[1]))
if sys.argv[2]:
    cfg["host_id"] = sys.argv[2]
if sys.argv[3]:
    cfg["primary_host"] = sys.argv[3]
json.dump(cfg, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
PYEOF
  fi
else
  if ! HOME_DIR="$(resolve_home_dir)" || [[ -z "$HOME_DIR" ]]; then
    echo "install.sh: cannot derive the deployment home from clone $CLONE (caller HOME=${HOME:-<unset>}); refusing to render under the caller's HOME -- set GITMONITOR_HOME" >&2
    exit 2
  fi
  # Pin HOME for every child (config check/write, data_dir
  # expansion): no subprocess may re-derive paths from a sudo
  # caller's /root.
  export HOME="$HOME_DIR"
  CONFIG="$(expand_home "${GITMONITOR_CONFIG:-$HOME_DIR/.config/gitmonitor/config.json}")"
  if [[ ! -f "$CONFIG" && "$MODE" == dry-run ]]; then
    # dry-run writes nothing: no config skeleton (its cutover_epoch
    # must be stamped by the real install, not a preview); render
    # with the EXAMPLE default data_dir instead
    DATA_DIR="$HOME_DIR/workspace/gitmonitor-host/data"
  elif [[ ! -f "$CONFIG" ]]; then
    mkdir -p "$(dirname "$CONFIG")"
    (cd "$CLONE" && python3 -m gitmonitor.deploy.install --write "$CONFIG" \
       --home "$HOME_DIR" --cutover-epoch "$(date +%s)" "${HOST_ARGS[@]}")
    DATA_DIR="$(config_path data_dir)"
    [[ -n "$DATA_DIR" ]] || DATA_DIR="$HOME_DIR/workspace/gitmonitor-host/data"
  else
    if [[ -n "$HOST_ID" ]]; then
      (cd "$CLONE" && python3 -m gitmonitor.deploy.install --set-host "$CONFIG" \
         --home "$HOME_DIR" "${HOST_ARGS[@]}")
    fi
    (cd "$CLONE" && python3 -m gitmonitor.deploy.install --check "$CONFIG" \
       --home "$HOME_DIR")
    DATA_DIR="$(config_path data_dir)"
    [[ -n "$DATA_DIR" ]] || DATA_DIR="$HOME_DIR/workspace/gitmonitor-host/data"
  fi
  # Space dir: explicit override, else the config's own space_dir
  # (the same value the space-sync script reads), else the default.
  SPACE_DIR=""
  if [[ -n "${GITMONITOR_SPACE_DIR:-}" ]]; then
    SPACE_DIR="$(expand_home "$GITMONITOR_SPACE_DIR")"
  elif [[ -f "$CONFIG" ]]; then
    SPACE_DIR="$(config_path space_dir)"
  fi
  [[ -n "$SPACE_DIR" ]] || SPACE_DIR="$HOME_DIR/workspace/ts-spaces/git-jian-kong"
  UNIT_DIR="/etc/systemd/system"
fi
PAYLOAD="$DATA_DIR/payload.json"
# ExecStartPre points straight at sync-clone.sh: it must carry the
# executable bit in the clone (repo mode 100755), and a checkout
# that lost it gets it back here instead of silently skipping the
# pre-round sync behind the unit's "-" prefix.
if [[ "$MODE" != dry-run ]]; then
  chmod +x "$DEPLOY_DIR/sync-clone.sh"
fi
[[ "$MODE" == dry-run ]] || mkdir -p "$DATA_DIR"
[[ -d "$SPACE_DIR" ]] || echo "install.sh: warning: space dir missing: $SPACE_DIR (build the space from gitmonitor/space/ first)" >&2

PROXY_ENV=""
for v in http_proxy https_proxy HTTP_PROXY HTTPS_PROXY; do
  if [[ -n "${!v:-}" ]]; then PROXY_ENV+="Environment=$v=${!v}"$'\n'; fi
done
# keep the proxy of an already-installed unit when the caller has none
# (guard hook silent reinstall must not drop it)
if [[ -z "$PROXY_ENV" && "$MODE" == install && -f "$UNIT_DIR/gitmonitor.service" ]]; then
  PROXY_ENV="$(grep -E '^Environment=(http_proxy|https_proxy|HTTP_PROXY|HTTPS_PROXY)=' "$UNIT_DIR/gitmonitor.service" || true)"
  [[ -n "$PROXY_ENV" ]] && PROXY_ENV+=$'\n'
fi

UNITS=(
  gitmonitor.service gitmonitor.timer
  gitmonitor-guard.service gitmonitor-guard.timer
  gitmonitor-space-sync.service gitmonitor-space-sync.timer
  gitmonitor-stale.service gitmonitor-stale.timer
)
render() {
  python3 - "$1" "$HOME_DIR" "$CLONE" "$DEPLOY_DIR" "$CONFIG" "$DATA_DIR" \
    "$PAYLOAD" "$SPACE_DIR" "$PROXY_ENV" <<'PY'
import sys
t = open(sys.argv[1]).read()
vals = dict(zip(
    ["@HOME@", "@CLONE@", "@DEPLOY_DIR@", "@CONFIG@", "@DATA_DIR@",
     "@PAYLOAD@", "@SPACE_DIR@"], sys.argv[2:9]))
for k, v in vals.items():
    t = t.replace(k, v)
t = t.replace("@PROXY_ENV@\n", sys.argv[9])
sys.stdout.write(t)
PY
}

for u in "${UNITS[@]}"; do
  if [[ "$MODE" == dry-run ]]; then
    echo "===== $u"
    render "$DEPLOY_DIR/systemd/$u"
  elif [[ "$MODE" == prefix ]]; then
    render "$DEPLOY_DIR/systemd/$u" > "$UNIT_DIR/$u"
  else
    tmp="$(mktemp)"
    render "$DEPLOY_DIR/systemd/$u" > "$tmp"
    if ! sudo cmp -s "$tmp" "$UNIT_DIR/$u" 2>/dev/null; then
      sudo cp "$tmp" "$UNIT_DIR/$u"
    fi
    rm -f "$tmp"
  fi
done

if [[ "$MODE" == dry-run ]]; then
  echo "install.sh: dry-run rendered ${#UNITS[@]} units, nothing written"
  exit 0
fi
if [[ "$MODE" == prefix ]]; then
  echo "install.sh: prefix install rendered ${#UNITS[@]} units under $UNIT_DIR"
  exit 0
fi

sudo systemctl daemon-reload
TIMERS=(gitmonitor.timer gitmonitor-guard.timer gitmonitor-space-sync.timer gitmonitor-stale.timer)
sudo systemctl enable --now "${TIMERS[@]}"
for t in "${TIMERS[@]}"; do
  systemctl is-enabled "$t"
  systemctl is-active "$t"
done
echo "install.sh: gitmonitor timers installed and active"
