#!/usr/bin/env python3
"""gm 归因统一发射入口：workflow 三进程（文员/巡查/world
发布）共用同一账本文件与同一文员令牌，job 末尾跑本入口把
三进程计数一并并入 metrics/rest-clerk.json 的 gm 段。
不跑对账、不推进全量冷却时钟（full_scan=False 保留上一份
时钟）；dry-run 只打日志不写仓，live 须 CLERK_LIVE_ENABLE=1
与文员主入口同一转正门。

用法：python3 -m reconciler.gm_flush --mode "$CLERK_MODE"
"""
import argparse
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import flags  # noqa: E402 开关统一登记入口
from .common import emit_gm  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="gm 归因统一发射（文员+巡查+world 三进程账本）")
    ap.add_argument("--mode", default=None,
                    choices=["dry-run", "live"],
                    help="运行模式（默认取 $CLERK_MODE，再默认 dry-run）")
    ap.add_argument("--now", type=int, default=None,
                    help="回放用冻结时刻（epoch 秒）")
    args = ap.parse_args(argv)
    mode = args.mode or flags.get("CLERK_MODE")
    if mode == "live" and flags.get("CLERK_LIVE_ENABLE") != "1":
        print("[clerk] 拒绝：live 未放行（CLERK_LIVE_ENABLE!=1）",
              file=sys.stderr)
        return 2
    doc = emit_gm(os.getcwd(), "gm-flush", mode,
                  args.now or int(time.time()), full_scan=False)
    return 0 if doc is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
