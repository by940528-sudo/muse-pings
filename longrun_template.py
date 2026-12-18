#!/usr/bin/env python3
"""长跑脚本模板（by940528-sudo/muse-ops#594 板行 4248）。

约定：每完成一步 checkpoint 落进度文件（契约
teamlib.validate_progress：row_id/stage/done_count/total_count/
updated_at/next/state）；deadline 到期前落盘并以退出码 75
收口（EX_TEMPFAIL 语义：没跑完、下一轮接续）；下一轮启动先
读进度文件，凭 done_count/state 跳过已完成部分，不整段重跑。

用法（把 work_one 换成真活即可）：
  python3 longrun_template.py --row <板行号> --total <总步数> \
      [--deadline-sec <本轮预算秒>] [--file <进度文件路径>]
进度文件缺省约定落点 ~/workspace/team-next/progress/<行号>.json
（与 team dispatch 指针同口径）；上报板面摘要另跑
team progress <行号> --from-file <进度文件>。
退出码：0 全部完成；75 超时落盘待接续；2 参数/进度文件不合
契约（响亮报错，不静默从头重跑掩盖坏进度）。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teamlib  # noqa: E402

EXIT_DONE, EXIT_TIMEOUT, EXIT_BAD = 0, 75, 2


def work_one(i, state):
    """单步真活占位：返回更新后的 state（接续数据）。
    换成实际处理；须幂等或以 state 记已处理键，防接续重做。"""
    state.setdefault("processed", []).append(i)
    return state


def run(row_id, total, deadline_sec, path, now_fn=time.time,
        step_fn=work_one):
    """跑到完成或 deadline；返回 (退出码, 进度 dict)。
    已有进度文件先校验（坏文件抛 ValueError 由调用方响亮
    报错），done_count 已达 total 直接报完成不重跑。"""
    start = now_fn()
    done, state = 0, {}
    if os.path.exists(os.path.expanduser(path)):
        prev = teamlib.read_progress_file(path)
        if prev["row_id"] != row_id:
            raise ValueError(
                f"进度文件 row_id={prev['row_id']} 与板行 "
                f"#{row_id} 不符，不接续")
        done, state = prev["done_count"], prev.get("state") or {}
    while done < total:
        if now_fn() - start >= deadline_sec:
            obj = teamlib.checkpoint_progress(
                path, row_id, "timeout-checkpoint", done,
                f"下一轮从第 {done + 1}/{total} 步接续",
                total_count=total, state=state, now=int(now_fn()))
            return EXIT_TIMEOUT, obj
        state = step_fn(done + 1, state)
        done += 1
        teamlib.checkpoint_progress(
            path, row_id, "running", done,
            f"继续第 {done + 1}/{total} 步" if done < total
            else "全部完成，收口回帖",
            total_count=total, state=state, now=int(now_fn()))
    obj = teamlib.checkpoint_progress(
        path, row_id, "done", done, "全部完成，收口回帖",
        total_count=total, state=state, now=int(now_fn()))
    return EXIT_DONE, obj


def main(argv=None):
    ap = argparse.ArgumentParser(description="长跑 checkpoint 模板")
    ap.add_argument("--row", type=int, required=True, help="板行号")
    ap.add_argument("--total", type=int, required=True, help="总步数")
    ap.add_argument("--deadline-sec", type=float, default=1500,
                    help="本轮预算秒（缺省 1500，进度心跳 30 分钟内）")
    ap.add_argument("--file", default=None,
                    help="进度文件路径（缺省约定落点）")
    args = ap.parse_args(argv)
    path = args.file or teamlib.default_progress_path(args.row)
    try:
        rc, obj = run(args.row, args.total, args.deadline_sec, path)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_BAD
    print(f"longrun row={args.row} stage={obj['stage']} "
          f"done={obj['done_count']}/{obj['total_count']} "
          f"file={path} rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
