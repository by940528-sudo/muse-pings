#!/usr/bin/env bash
# 幂等安装：board 专用 worktree + pings2-sched systemd 单元。
# 重跑安全：worktree 已存在则跳过创建；单元镜像安装（现行件写入、
# 已删的 pings2-* 旧单元停用删除，不留残留）后 daemon-reload；
# 最后 enable --now 并以 is-active 验证收尾。
set -euo pipefail
PINGS2=/home/hatch/workspace/pings2
CLONE=/home/hatch/workspace/muse-pings
WT=$PINGS2/board-checkout

# 首装播种：pings2 是 sched 运行目录（v2 内容去一层），与成员
# board/world/stamps 检出容器同名易混——检出容器布局直接拒绝，
# 防镜像同步把检出当旧文件删掉。sched 只装 bai0 机，需 root。
if [ -d "$PINGS2/board" ] || [ -d "$PINGS2/world" ]; then
  echo "拒绝：$PINGS2 是成员检出容器布局，不是 sched 运行目录；" >&2
  echo "sched 只装 bai0 机，运行目录须与检出容器分开" >&2
  exit 1
fi
git -C "$CLONE" fetch --quiet origin main || { echo "拒绝：fetch 失败不装旧版" >&2; exit 1; }
if [ ! -f "$PINGS2/deploy/run-sched.sh" ]; then
  mkdir -p "$PINGS2"
  git -C "$CLONE" archive origin/main v2 | tar -x -C "$PINGS2" --strip-components=1
fi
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
    *) systemctl disable --now "$(basename "$unit")" || echo "警告：disable $(basename "$unit") 失败" >&2
       rm -f "$unit" ;;
  esac
done
systemctl daemon-reload
systemctl enable --now pings2-sched.timer
systemctl is-active pings2-sched.timer
python3 "$PINGS2/sched.py" status --registry "$PINGS2/deploy/jobs-prod.json" --ledger "$PINGS2/state/sched-ledger.json" || echo "警告：sched status degraded，见上" >&2
