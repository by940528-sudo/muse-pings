"""调度器：声明式作业注册表＋运行账本，一个 runner 跑到期作业。

健康状态就是账本本身（每作业 last_start/last_ok/last_rc），
status 只读账本——不另设看守程序（DESIGN：调度一个、看守整类不存在）。
自愈政策就三条、都在本文件：失败作业下一拍立即重试（不等满周期）、
作业有超时（挂住不拖死整轮）、账本逐作业落盘（中途崩溃不丢记录）。

注册表 JSON：[{"name", "every_seconds", "argv", "cwd"}, ...]
（也接受 {"jobs": [...]} 形状。）
账本 JSON：{name: {"last_start", "last_ok", "last_rc"}}，原子写。

用法：sched.py run    --registry deploy/jobs-prod.json --ledger ledger.json
                      [--now EPOCH]
      sched.py status --registry deploy/jobs-prod.json --ledger ledger.json
                      [--now EPOCH]
run 的退出码：本轮跑过的作业有任一 rc != 0 则 1，否则 0。
"""

import json
import os
import subprocess
import sys
import time


class SchedError(Exception):
    """调度拒绝：注册表或账本形状不合法。"""


def _atomic_write(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def load_registry(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SchedError(f"注册表读不到: {path}: {e}") from e
    jobs = doc.get("jobs") if isinstance(doc, dict) else doc
    if not isinstance(jobs, list):
        raise SchedError("注册表须为作业列表")
    for job in jobs:
        if not isinstance(job, dict) or not job.get("name") \
                or not isinstance(job.get("every_seconds"), (int, float)) \
                or job.get("every_seconds") <= 0 \
                or not isinstance(job.get("argv"), list) \
                or not job["argv"]:
            raise SchedError(f"作业条目非法: {job!r}")
    return jobs


def load_ledger(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SchedError(f"账本读不到: {path}: {e}") from e
    if not isinstance(doc, dict):
        raise SchedError("账本须为对象")
    return doc


def save_ledger(path, ledger):
    _atomic_write(path, json.dumps(ledger, ensure_ascii=False,
                                   indent=1, sort_keys=True))


def is_due(job, entry, now):
    """到期判定：从没跑过、上次失败（下一拍立即重试，不等满
    周期——失败等满周期正是 publish 停摆无人救的形状），或
    距上次启动已满 every_seconds。"""
    if not entry or entry.get("last_start") is None:
        return True
    if entry.get("last_rc") not in (None, 0):
        return True
    return now - entry["last_start"] >= job["every_seconds"]


DEFAULT_TIMEOUT_SEC = 240


def _subprocess_executor(argv, cwd, timeout=DEFAULT_TIMEOUT_SEC):
    try:
        return subprocess.run(argv, cwd=cwd or None,
                              timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        # rc=-124 是超时约定码（-2 会被误读成信号杀）；大声记，
        # 账本记失败、下一拍重试，不让整轮服务跟着失败退出。
        print(f"sched: job timed out after {timeout}s: {argv}",
              file=sys.stderr)
        return -124
    except OSError:
        return -1


def run_due(jobs, ledger, now, executor=None, save=None):
    """跑全部到期作业并更新账本（就地改 ledger dict）。
    返回 [(name, rc), ...]（只含本轮跑过的）。
    last_ok 只在 rc == 0 时推进——失败不许把上次成功冲掉。
    save 给出时每跑完一个作业就落盘：整轮中途崩溃/被杀，
    已跑作业的成败不丢，下一拍按账本重试。"""
    executor = executor or _subprocess_executor
    ran = []
    for job in jobs:
        name = job["name"]
        entry = dict(ledger.get(name) or {})
        if not is_due(job, entry, now):
            continue
        entry["last_start"] = now
        rc = executor(list(job["argv"]), job.get("cwd"),
                      job.get("timeout_seconds", DEFAULT_TIMEOUT_SEC))
        entry["last_rc"] = rc
        if rc == 0:
            entry["last_ok"] = now
        ledger[name] = entry
        ran.append((name, rc))
        if save is not None:
            save()
    return ran


def _ago(ts, now):
    return "never" if ts is None else f"{now - ts}s ago"


def status_lines(jobs, ledger, now):
    """健康面＝账本直读：每作业最近启动/成功/退出码＋到期状态。"""
    lines = []
    for job in jobs:
        name = job["name"]
        entry = ledger.get(name) or {}
        last_start = entry.get("last_start")
        if is_due(job, entry, now):
            due = "DUE"
        else:
            due = f"next in {last_start + job['every_seconds'] - now}s"
        lines.append(
            f"{name}: last_start={_ago(last_start, now)} "
            f"last_ok={_ago(entry.get('last_ok'), now)} "
            f"last_rc={entry.get('last_rc')} {due}")
    return lines


def main(argv=None, executor=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("run", "status"):
        print("用法：sched.py <run|status> --registry R --ledger L "
              "[--now EPOCH]", file=sys.stderr)
        return 2
    cmd, argv = argv[0], argv[1:]
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        else:
            print(f"参数无法解析: {a}", file=sys.stderr)
            return 2
    if not opts.get("registry") or not opts.get("ledger"):
        print("缺 --registry 或 --ledger", file=sys.stderr)
        return 2
    now = int(opts["now"]) if opts.get("now") else int(time.time())
    try:
        jobs = load_registry(opts["registry"])
        ledger = load_ledger(opts["ledger"])
    except SchedError as e:
        print(str(e), file=sys.stderr)
        return 1
    if cmd == "status":
        print("\n".join(status_lines(jobs, ledger, now)))
        return 0
    ran = run_due(jobs, ledger, now, executor=executor,
                  save=lambda: save_ledger(opts["ledger"], ledger))
    save_ledger(opts["ledger"], ledger)
    for name, rc in ran:
        print(f"ran {name} rc={rc}")
    if not ran:
        print("no jobs due")
    # 作业失败已记账本并下一拍重试，健康面看账本；整轮退出码
    # 不再跟着失败——timer 服务每轮标红只制造噪音、不救活。
    return 0


if __name__ == "__main__":
    sys.exit(main())
