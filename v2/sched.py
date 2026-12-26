"""调度器：声明式作业注册表＋运行账本，一个 runner 跑到期作业。

健康状态就是账本本身（每作业 last_start/last_ok/last_rc），
status 只读账本——不另设看守程序（DESIGN：调度一个、看守整类不存在）。
自愈政策就三条、都在本文件：失败作业下一拍立即重试（不等满周期）、
作业有超时（挂住不拖死整轮）、账本逐作业落盘（中途崩溃不丢记录）。

注册表 JSON：只认列表 [{"name", "every_seconds", "argv", "cwd"}, ...]，
{"jobs": [...]} 等旧形状直接拒绝。单个坏作业条目隔离披露
（stderr + 退出码 1），其余作业照跑，不砖整轮。
账本 JSON：{name: {"last_start", "last_ok", "last_rc", "last_error"}}，原子写；
坏账本条目隔离披露、该作业按从没跑过处置。

用法：sched.py run    --registry deploy/jobs-prod.json --ledger ledger.json
                      [--now EPOCH]
      sched.py status --registry deploy/jobs-prod.json --ledger ledger.json
                      [--now EPOCH]
run 的退出码：本轮跑过的作业有任一 rc != 0、或有被隔离的坏
作业/坏账本条目，则 1，否则 0。未知旗标/参数形状错误退出码 2。
"""

import json
import math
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


_JOB_KEYS = {"name", "every_seconds", "argv", "cwd", "timeout_seconds"}


def _job_error(job, seen_names):
    """作业条目校验，返回错误说明或 None。未知键也算坏（拼错的键
    静默忽略正是作业不按预期跑的来源）。"""
    if not isinstance(job, dict):
        return f"作业条目非对象: {job!r}"
    unknown = set(job) - _JOB_KEYS
    if unknown:
        return f"作业 {job.get('name')!r} 有未知键: {sorted(unknown)}"
    name = job.get("name")
    if not isinstance(name, str) or not name:
        return f"作业 name 非法: {name!r}"
    if name in seen_names:
        return f"作业 name 重复: {name!r}（账本键冲突，后到者隔离）"
    every = job.get("every_seconds")
    if isinstance(every, bool) or not isinstance(every, (int, float)) \
            or not math.isfinite(every) or every <= 0:
        return f"作业 {name!r} every_seconds 非法: {every!r}"
    argv = job.get("argv")
    if not isinstance(argv, list) or not argv or any(
            not isinstance(a, str) or not a for a in argv):
        return f"作业 {name!r} argv 非法: {argv!r}"
    if job.get("cwd") is not None and not isinstance(job["cwd"], str):
        return f"作业 {name!r} cwd 非法: {job['cwd']!r}"
    if "cwd" in job and (not isinstance(job["cwd"],str) or not job["cwd"].strip()):
        return f"作业 {name!r} cwd 空"
    timeout = job.get("timeout_seconds", DEFAULT_TIMEOUT_SEC)
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) or timeout <= 0:
        return f"作业 {name!r} timeout_seconds 非法: {timeout!r}"
    return None


def load_registry_report(path):
    """注册表 -> (合法作业列表, 隔离记录 [{index, reason}])。
    顶层只认 list；文件读不到/顶层形状错抛 SchedError（整份拒绝），
    单个坏条目只隔离自己。"""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise SchedError(f"注册表读不到: {path}: {e}") from e
    if not isinstance(doc, list):
        raise SchedError(
            f"注册表须为作业列表（只认 list）: {type(doc).__name__}")
    jobs, invalid, seen = [], [], set()
    for i, job in enumerate(doc):
        err = _job_error(job, seen)
        if err is not None:
            invalid.append({"index": i, "reason": err})
            continue
        seen.add(job["name"])
        jobs.append(job)
    return jobs, invalid


def load_registry(path):
    """合法作业列表（坏条目隔离，明细见 load_registry_report）。"""
    return load_registry_report(path)[0]


def load_ledger_report(path):
    """账本 -> (合法条目 dict, 警告列表)。坏条目隔离：丢弃该条、
    警告披露，作业按从没跑过到期处置，其余条目照常。"""
    if not path or not os.path.isfile(path):
        return {}, []
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        bad=path+".bad"
        try: os.replace(path,bad)
        except OSError: pass
        return {}, [f"账本损坏已隔离 {bad} 并重建: {e}"]
    if not isinstance(doc, dict):
        bad=path+".bad"
        try: os.replace(path,bad)
        except OSError: pass
        return {}, [f"账本非对象已隔离 {bad} 并重建"]
    ledger, warnings = {}, []
    for name, entry in doc.items():
        err = None
        if not isinstance(entry, dict):
            err = f"账本条目 {name!r} 非对象: {entry!r}"
        elif set(entry) - {"last_start", "last_ok", "last_rc", "last_error"}:
            err = f"账本条目 {name!r} 有未知键: {sorted(entry)}"
        else:
            for k in ("last_start", "last_ok"):
                v = entry.get(k)
                if v is not None and (isinstance(v, bool)
                                      or not isinstance(v, (int, float)) or not math.isfinite(v) or v<0):
                    err = f"账本条目 {name!r} {k} 非法: {v!r}"
            rc = entry.get("last_rc")
            if rc is not None and (isinstance(rc, bool)
                                   or not isinstance(rc, int)):
                err = f"账本条目 {name!r} last_rc 非法: {rc!r}"
        if err is not None:
            warnings.append(err + "，已隔离")
            continue
        ledger[name] = entry
    return ledger, warnings


def load_ledger(path):
    return load_ledger_report(path)[0]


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
    except OSError as e:
        print(f"sched: executor OSError: {e}",file=sys.stderr); return -1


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
        try:
            rc = executor(list(job["argv"]), job.get("cwd"),
                          job.get("timeout_seconds",
                                  DEFAULT_TIMEOUT_SEC))
        except Exception as e:
            # 单个作业执行器崩溃只记该作业失败（rc=-1，下一拍
            # 重试），其余到期作业照跑。
            print(f"sched: job {name} executor crashed: {e}",
                  file=sys.stderr)
            rc = -1
        if isinstance(rc,bool) or not isinstance(rc,int):
            entry["last_error"]=f"executor rc 非法 {rc!r}"; rc=-1
        entry["last_rc"] = rc
        if rc == 0:
            entry["last_ok"] = now; entry.pop("last_error",None)
        elif "last_error" not in entry:
            entry["last_error"]=f"rc={rc}"
        ledger[name] = entry
        ran.append((name, rc))
        if save is not None:
            try: save()
            except Exception as e: print(f"sched: save 失败隔离继续: {e}",file=sys.stderr)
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
        stale = entry.get("last_ok") is None or entry.get("last_rc") not in (None,0) or (last_start is not None and now-last_start>job["every_seconds"]*3)
        lines.append(
            f"{name}: last_start={_ago(last_start, now)} "
            f"last_ok={_ago(entry.get('last_ok'), now)} "
            f"last_rc={entry.get('last_rc')} {due}" + (" STALE" if stale else "") + (f" err={entry.get('last_error')}" if entry.get("last_error") else ""))
    return lines


_FLAGS = ("registry", "ledger", "now")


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
        if a.startswith("--") and "=" in a:
            key, value = a[2:].split("=", 1)
            i += 1
        elif a.startswith("--") and i + 1 < len(argv) \
                and not argv[i + 1].startswith("--"):
            key, value = a[2:], argv[i + 1]
            i += 2
        else:
            print(f"参数无法解析: {a}", file=sys.stderr)
            return 2
        if key not in _FLAGS:
            print(f"未知旗标: --{key}（合法："
                  f"{'/'.join('--' + f for f in _FLAGS)}）",
                  file=sys.stderr)
            return 2
        if key in opts:
            print(f"旗标重复: --{key}", file=sys.stderr)
            return 2
        opts[key] = value
    if not opts.get("registry") or not opts.get("ledger"):
        print("缺 --registry 或 --ledger", file=sys.stderr)
        return 2
    try:
        now = int(opts["now"]) if opts.get("now") else int(time.time())
    except ValueError:
        print(f"--now 须为 epoch 整数: {opts['now']!r}", file=sys.stderr)
        return 2
    try:
        jobs, invalid = load_registry_report(opts["registry"])
        ledger, ledger_warnings = load_ledger_report(opts["ledger"])
    except SchedError as e:
        print(str(e), file=sys.stderr)
        return 1
    for bad in invalid:
        print(f"sched: 坏作业已隔离 [#{bad['index']}] {bad['reason']}",
              file=sys.stderr)
    for warning in ledger_warnings:
        print(f"sched: {warning}", file=sys.stderr)
    degraded = bool(invalid or ledger_warnings or not jobs)
    if cmd == "status":
        lines = status_lines(jobs, ledger, now)
        lines += [f"INVALID [#{bad['index']}]: {bad['reason']}"
                  for bad in invalid]
        print("\n".join(lines))
        return 1 if degraded else 0
    ran = run_due(jobs, ledger, now, executor=executor,
                  save=lambda: save_ledger(opts["ledger"], ledger))
    try: save_ledger(opts["ledger"], ledger)
    except Exception as e: print(f"sched: final save 失败: {e}",file=sys.stderr); degraded=True
    for name, rc in ran:
        print(f"ran {name} rc={rc}")
    if not ran:
        print("no jobs due")
    # 作业失败记账本下一拍重试，同时整轮退出码 1 出声——只记
    # 账本不红，失败会静默躺到有人翻账本为止。
    if degraded or any(rc != 0 for _name, rc in ran):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
