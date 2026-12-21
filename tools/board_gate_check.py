#!/usr/bin/env python3
"""board_gate_check — ops#685 第三步门控（裁定 5918，评论 7895826880）。

fail-closed 机械核查裁定一第 1-3 项，任一 unknown/不满足非零退出。
判定口径明示：裁定一第 1 项标题为「main board/ 零新增写入」，
判定法为 compare delta。delta 分类：A/M（新增/修改）= 旧写者写入，
FAIL；D-only（删除型）= 迁移清理删残留，非新增写入，判 PASS 并在
输出中逐件列明，供审查者复核此口径。收尾后一周验收复跑同一脚本
核 main 板面提交为零（A/M 为零）。
"""
import subprocess, sys, time

LAST_WRITE = "1831a40cd"          # 最后一次 main board/ 内容写入
PIN = "003cfe847b"                # 建 board 分支时 pin 的 main
MIN_VER = 117                     # 写改投版 team_ver 线
MAX_STAMP_AGE = 5400
V2A_MERGED_EPOCH = 1797794624     # 2a 合入时刻（检查点登记）
ROSTER = [f"bai{i}" for i in range(16)]


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def delta(base):
    out = git("diff", "--name-status", base, "origin/main", "--", "board/")
    rows = [l.split("\t") for l in out.splitlines() if l.strip()]
    return [(s, p) for s, p in rows]


def main():
    now = int(time.time())
    fails = []
    print(f"判定时刻 epoch={now}")
    git("fetch", "-q", "origin", "main", "board", "stamps")

    # 裁定一.1 delta 分类（两项都查）
    for label, base in (("1831a40cd...main", LAST_WRITE), ("pin...main", PIN)):
        d = delta(base)
        bad = [(s, p) for s, p in d if not s.startswith("D")]
        dels = [p for s, p in d if s.startswith("D")]
        print(f"[1] {label} board/ delta={len(d)} 件"
              f"（A/M={len(bad)} D={len(dels)}）")
        for s, p in bad:
            print(f"    FAIL 新增/修改 {s} {p}")
        for p in dels:
            print(f"    删除型（清理） {p}")
        if bad:
            fails.append(f"{label} 有 A/M delta")
    # 观察时长：判定不早于 2026-12-21 19:05 JST = epoch 1797847500
    if now < 1797847500:
        fails.append("未满 12 小时观察期")
    print(f"[1] 观察期满时刻 epoch=1797847500 now={now}")

    # 裁定一.2 stamps
    for m in ROSTER:
        try:
            txt = git("show", f"origin/stamps:stamps/{m}.txt")
        except RuntimeError:
            fails.append(f"{m} 戳缺失")
            print(f"[2] {m} FAIL 戳缺失")
            continue
        fields = txt.replace("\n", " ").split()
        epoch = int(fields[0]) if fields and fields[0].isdigit() else 0
        ver = next((int(f[1:]) for f in fields
                    if f.startswith("v") and f[1:].isdigit()), 0)
        age = now - epoch
        ok = ver >= MIN_VER and age <= MAX_STAMP_AGE \
            and epoch > V2A_MERGED_EPOCH
        print(f"[2] {m} team_ver=v{ver} 戳龄={age}s epoch={epoch}"
              f" {'PASS' if ok else 'FAIL'}")
        if not ok:
            fails.append(f"{m} stamps 不满足")

    # 裁定一.3 board 新鲜度 + main 独有行
    last = int(git("log", "-1", "--format=%ct", "origin/board").strip())
    print(f"[3] board 分支最新提交 epoch={last} 距今={now-last}s")
    if now - last > 3600:
        fails.append("board 分支近 1 小时无提交")
    main_tree = git("ls-tree", "--name-only", "origin/main", "board/")
    main_rows = [l for l in main_tree.splitlines() if l.strip()]
    print(f"[3] main board/ 树文件数={len(main_rows)}（独有行={len(main_rows)}）")
    if main_rows:
        fails.append("main 仍有 board/ 文件，独有行墓碑未收敛")

    if fails:
        print("GATE FAIL:", "; ".join(fails))
        return 1
    print("GATE PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # fail-closed
        print(f"GATE FAIL unknown: {e}")
        sys.exit(1)
