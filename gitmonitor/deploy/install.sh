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
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLONE="$(cd "$DEPLOY_DIR/../.." && pwd)"
MODE=install
PREFIX=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) MODE=dry-run; shift ;;
    --prefix)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "usage: install.sh [--dry-run | --prefix DIR]" >&2; exit 2
      fi
      MODE=prefix; PREFIX="$2"; shift 2 ;;
    *) echo "install.sh: unknown arg $1" >&2; exit 2 ;;
  esac
done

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
    python3 - "$DEPLOY_DIR/config.example.json" "$CONFIG" "$DATA_DIR" "$CLONE" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
cfg["data_dir"] = sys.argv[3]
cfg["out_path"] = sys.argv[3] + "/payload.json"
cfg["clone"] = sys.argv[4]
json.dump(cfg, open(sys.argv[2], "w"), ensure_ascii=False, indent=2)
PY
  fi
else
  HOME_DIR="$HOME"
  CONFIG="${GITMONITOR_CONFIG:-$HOME/.config/gitmonitor/config.json}"
  if [[ ! -f "$CONFIG" && "$MODE" == dry-run ]]; then
    # dry-run writes nothing: no config skeleton (its cutover_epoch
    # must be stamped by the real install, not a preview); render
    # with the EXAMPLE default data_dir instead
    DATA_DIR="$HOME/workspace/gitmonitor-host/data"
  elif [[ ! -f "$CONFIG" ]]; then
    mkdir -p "$(dirname "$CONFIG")"
    (cd "$CLONE" && python3 -m gitmonitor.deploy.install --write "$CONFIG" \
       --cutover-epoch "$(date +%s)")
    DATA_DIR="$(python3 -c 'import json,os,sys; print(os.path.expanduser(json.load(open(sys.argv[1])).get("data_dir") or "~/workspace/gitmonitor-host/data"))' "$CONFIG")"
  else
    (cd "$CLONE" && python3 -m gitmonitor.deploy.install --check "$CONFIG")
    DATA_DIR="$(python3 -c 'import json,os,sys; print(os.path.expanduser(json.load(open(sys.argv[1])).get("data_dir") or "~/workspace/gitmonitor-host/data"))' "$CONFIG")"
  fi
  SPACE_DIR="${GITMONITOR_SPACE_DIR:-$HOME/workspace/ts-spaces/git-jian-kong}"
  UNIT_DIR="/etc/systemd/system"
fi
PAYLOAD="$DATA_DIR/payload.json"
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
