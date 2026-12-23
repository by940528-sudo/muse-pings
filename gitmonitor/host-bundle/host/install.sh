#!/usr/bin/env bash
# Git 监控（gitmonitor，ops#810/#864）主机装机/恢复脚本，幂等。
#
# 现行布局（ops#864）：克隆在家目录 ~/workspace/muse-pings、配置在
# ~/.config/gitmonitor/config.json、数据在 ~/workspace/gitmonitor-host/data
# ——三者都随家目录持久化，VM 替换不丢。VM 替换会冲掉的只有
# /etc/systemd/system 里的 unit 副本，本脚本从任务目录正本恢复：
# 装全部 6 个 unit（3 service + 3 timer）、daemon-reload、
# enable --now 三个 timer、is-enabled/is-active 验证。
# 守护钩子（team-quota-timer-guard）在 timer 缺失时调用本脚本静默重装。
set -euo pipefail

# 路径一律从脚本自身位置推导，不用 $HOME：守护钩子以 sudo 调用本脚本时
# sudo 会把 HOME 重置为 /root，按 $HOME 找克隆必然扑空、静默重装失效
# （2026-12-22 19:04 JST 唤醒实证：钩子 10:04:27 UTC 调本脚本秒退、unit 未恢复）。
HOST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_DIR="$(dirname "$HOST_DIR")"
USER_HOME="$(dirname "$WORKSPACE_DIR")"
CLONE="$WORKSPACE_DIR/muse-pings"
CONFIG="$USER_HOME/.config/gitmonitor/config.json"

if [[ ! -d "$CLONE/gitmonitor" ]]; then
  echo "install.sh: clone missing at $CLONE (home-dir layout, not auto-cloned)" >&2
  exit 1
fi
if [[ ! -f "$CONFIG" ]]; then
  echo "install.sh: config missing at $CONFIG" >&2
  exit 1
fi

UNITS=(
  gitmonitor.service gitmonitor.timer
  gitmonitor-guard.service gitmonitor-guard.timer
  gitmonitor-space-sync.service gitmonitor-space-sync.timer
  gitmonitor-stale.service gitmonitor-stale.timer
)
for u in "${UNITS[@]}"; do
  sudo cp "$HOST_DIR/systemd/$u" "/etc/systemd/system/$u"
done
sudo systemctl daemon-reload

TIMERS=(gitmonitor.timer gitmonitor-guard.timer gitmonitor-space-sync.timer gitmonitor-stale.timer)
sudo systemctl enable --now "${TIMERS[@]}"

for t in "${TIMERS[@]}"; do
  systemctl is-enabled "$t"
  systemctl is-active "$t"
done
echo "install.sh: gitmonitor trio installed and active"
