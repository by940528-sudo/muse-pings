"""计量采集：把计数器读数与归因戳的落盘数据产成 meter 的三份输入。

这是 meter 在 v2 里的生产者（接缝 S7 的补法，路线见
seam-diff/panel-switch.md §7 的 (a) 过渡桥）：计数器直读与戳
摄入仍由本机 gitmonitor 采集器落盘（readings.jsonl /
stamps.jsonl），本模块只做形状转换，不重算、不猜身份——
读数身份只认落盘时自带的 counter 字段，归因入窗只认戳自记
的 segment_reset（定版口径：戳不跨窗挪、未归因是独立残差）。

产出（--out 目录，原子写）：
  readings.json     meter 读数 [{account, counter, via, used,
                    limit, reset_at, read_at}]
  calls.json        meter 调用 [{credential, actor, category,
                    count, reset_at, id}]
  registry.json     {credential_label: {account, kind}}
  collect-stats.json 转换计数（丢弃/歧义逐项留痕）

输入缺失/坏行 -> CollectError、退出码非零、本轮不产出
（publish 侧旧产出继续服役，失败不冻结面板）。

用法：collect.py [--data-dir DIR] [--out DIR]
      缺省 --data-dir ~/workspace/gitmonitor-host/data，
      --out state/meter-inputs。
"""

import json
import os
import sys

ACCOUNT = "account"
WINDOW = 3600
DEFAULT_DATA_DIR = "~/workspace/gitmonitor-host/data"

# 凭据注册表（ops#914 账号单池口径）：member 与 clerk-pat 同绑
# 一个账号池；tssl-org 是组织通道，退出归因、量入残差。
REGISTRY = {
    "member": {"account": ACCOUNT, "kind": "member"},
    "clerk-pat": {"account": ACCOUNT, "kind": "clerk"},
    "tssl-org": {"account": ACCOUNT, "kind": "org"},
}


class CollectError(Exception):
    """采集拒绝：输入读不到或形状不合法（本轮不产出）。"""


def _load_jsonl(data_dir, name):
    path = os.path.join(data_dir, name)
    out = []
    try:
        f = open(path, encoding="utf-8")
    except OSError as e:
        raise CollectError(f"输入读不到: {path}: {e}") from e
    with f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError as e:
                raise CollectError(
                    f"{name}:{i} 不是合法 JSON: {e}") from e
    return out


def collect(data_dir):
    """落盘数据 -> (readings, calls, registry, stats)。

    口径（与 meter 定版一致）：
    - 池：旧 pool 标签（members/clerk/account）统一为账号
      "account"（现行 payload 的池键）。
    - 计数器身份只认读数自带的 counter（a->A、b->B）；无身份
      的旧读数不猜、不入——其时段在带身份读数起点之前。
    - 归因戳入窗只认戳自记的 segment_reset；segment_reset=0
      的存量戳按 ts 落入已知窗（候选多窗取最早结束者并计数
      为歧义），落不进任何已知窗的丢弃并计数（meter 侧本会
      以 no_window 隔离）。这是存量数据的过渡处置：切换时
      按人归因按用户裁定清零，新戳由产生方自记 reset_at。
    - 调用按 event_id 去重（与 meter 的 id 去重同口径）。
    """
    stats = {}
    raw_readings = _load_jsonl(data_dir, "readings.jsonl")
    readings = []
    no_counter = 0
    for r in raw_readings:
        c = r.get("counter")
        if c not in ("a", "b"):
            no_counter += 1
            continue
        readings.append({
            "account": ACCOUNT,
            "counter": c.upper(),
            "via": r.get("pool"),
            "used": r["used"],
            "limit": r["limit"],
            "reset_at": r["reset_at"],
            "read_at": r["observed_at"],
        })
    stats["readings_in"] = len(raw_readings)
    stats["readings_kept"] = len(readings)
    stats["readings_dropped_no_counter"] = no_counter

    raw_stamps = _load_jsonl(data_dir, "stamps.jsonl")
    resets = sorted({r["reset_at"] for r in readings}
                    | {s["segment_reset"] for s in raw_stamps
                       if s.get("segment_reset")})
    calls = []
    seen = set()
    dup = ambiguous = unplaced = from_ts = 0
    for s in raw_stamps:
        eid = s.get("event_id")
        if eid is not None:
            if eid in seen:
                dup += 1
                continue
            seen.add(eid)
        reset = s.get("segment_reset") or 0
        if not reset:
            cands = [r for r in resets
                     if r - WINDOW <= s["ts"] < r]
            if not cands:
                unplaced += 1
                continue
            if len(cands) > 1:
                ambiguous += 1
            reset = min(cands)
            from_ts += 1
        calls.append({
            "credential": s["credential_label"],
            "actor": s["actor"],
            "category": s["category"],
            "count": s["count"],
            "reset_at": reset,
            "id": eid,
        })
    stats["stamps_in"] = len(raw_stamps)
    stats["calls_kept"] = len(calls)
    stats["calls_dup_event_id"] = dup
    stats["calls_reset_from_ts"] = from_ts
    stats["calls_reset_ambiguous"] = ambiguous
    stats["calls_dropped_unplaced"] = unplaced
    return readings, calls, dict(REGISTRY), stats


def _write_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _parse_opts(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        else:
            raise CollectError(f"参数无法解析: {a}")
    return opts


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        opts = _parse_opts(argv)
        data_dir = os.path.expanduser(
            opts.get("data-dir") or DEFAULT_DATA_DIR)
        out_dir = opts.get("out") or "state/meter-inputs"
        readings, calls, registry, stats = collect(data_dir)
    except CollectError as e:
        print(f"采集失败：{e}", file=sys.stderr)
        return 1
    for name, obj in (("readings.json", readings),
                      ("calls.json", calls),
                      ("registry.json", registry),
                      ("collect-stats.json", stats)):
        _write_json(os.path.join(out_dir, name), obj)
    print(f"collected readings={stats['readings_kept']} "
          f"calls={stats['calls_kept']} -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
