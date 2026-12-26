#!/usr/bin/env bash
# 幂等安装：board 专用 worktree + pings2-sched systemd 单元。
# 重跑安全：worktree 已存在则跳过创建；单元镜像安装（现行件写入、
# 已删的 pings2-* 旧单元停用删除，不留残留）后 daemon-reload；
# 最后 enable --now 并以 is-active 验证收尾。
set -euo pipefail
PINGS2=/home/hatch/workspace/pings2
CLONE=/home/hatch/workspace/muse-pings
WT=$PINGS2/board-checkout

chmod +x "$PINGS2/deploy/run-sched.sh"

if [ ! -d "$WT" ]; then
  git -C "$CLONE" worktree add --detach "$WT" origin/board
fi
git -C "$WT" fetch --quiet origin board
git -C "$WT" reset --hard --quiet origin/board

install -m 644 "$PINGS2/deploy/pings2-sched.service" /etc/systemd/system/pings2-sched.service
install -m 644 "$PINGS2/deploy/pings2-sched.timer" /etc/systemd/system/pings2-sched.timer
for unit in /etc/systemd/system/pings2-*.service /etc/systemd/system/pings2-*.timer; do
  [ -e "$unit" ] || continue
  case "$(basename "$unit")" in
    pings2-sched.service|pings2-sched.timer) ;;
    *) systemctl disable --now "$(basename "$unit")" 2>/dev/null || true
       rm -f "$unit" ;;
  esac
done
systemctl daemon-reload
systemctl enable --now pings2-sched.timer
systemctl is-active pings2-sched.timer
