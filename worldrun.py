#!/usr/bin/env python3
"""worldrun — world 影子运行命令层入口（ops#610 R2）。

worldbuild 只做构建与发布（不调呈现/指标层）；每日五个数页的
生成函数由本命令层注入（tools/metrics_daily.daily_pages_guarded），
其余参数与摘要形态与原 worldbuild 入口一致。

用法（Actions workflow 与本地实测同一入口）：
  python3 worldrun.py publish [--root .] [--branch world]
      [--event-name pull_request] [--event-path $GITHUB_EVENT_PATH]
      [--seed-days 3] [--dry-run]
  打印一行 JSON 摘要：published/content_hash/obligations/rest/degraded。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "tools"))  # metrics_daily 住 tools/

import metrics_daily  # noqa: E402 每日五个数页生成（注入 worldbuild）
import worldbuild  # noqa: E402 构建与发布


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="world-builder 影子运行")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sh = sub.add_parser("publish", help="一轮 derive 产出并发布 world 分支")
    sh.add_argument("--root", default=".")
    sh.add_argument("--branch", default="world")
    sh.add_argument("--event-name", default="")
    sh.add_argument("--event-path", default="")
    sh.add_argument("--seed-days", type=int, default=3)
    sh.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "publish":
        try:  # gm 腿 present 登记：零花费轮也显式 present
            from gh import transport
            transport.register_gm_leg()
        except Exception:
            pass
        summary = worldbuild.run_publish(
            root=args.root, branch=args.branch,
            event_name=args.event_name, event_path=args.event_path,
            seed_days=args.seed_days, dry_run=args.dry_run,
            daily_pages_fn=metrics_daily.daily_pages_guarded)
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
