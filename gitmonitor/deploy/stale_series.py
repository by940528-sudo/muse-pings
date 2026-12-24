#!/usr/bin/env python3
"""Hourly stale-issue count for the Git monitor panel (user ruling
2026-12-23: keep it simple, compute it from the panel's own list).

Reads the collector's published payload.json and counts, from the
list itself: open issues whose updated_at is more than 2 hours
older than the payload's generated_at and that are not blocked.
One JSON line per hour is stored in stale-series.jsonl next to the
payload ({"hour", "ts", "payload_gen", "count", "ids"}); rerunning
within the same hour replaces that hour's entry. The space aux
build reads this series for the activity chart's stale_pool.

This replaces the snapshot-internal stale metric (retired the same
day): its board-row exclusion machinery let a single expected-wait
row silence a whole issue and pinned the count at 0 for hours.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))  # 仓根
try:
    import flags  # noqa: E402 开关统一登记入口
except ModuleNotFoundError:  # 封装包独立运行无仓根 flags：环境变量兜底
    class flags:  # noqa: N801
        @staticmethod
        def get(name):
            # 只放行本文件已登记开关的字面白名单，不做动态名
            # 透传；新增开关须先登记并在此补名，未登记响亮失败。
            if name not in ("GITMONITOR_CONFIG", "GITMONITOR_DATA_DIR"):
                raise KeyError(name)
            return os.environ.get(name)

def _data_dir():
    # Expand ~/... from env and config alike (ops#1008 class).
    data_dir = flags.get("GITMONITOR_DATA_DIR")
    if data_dir: return os.path.expanduser(data_dir)
    cfg_path = os.path.expanduser(
        flags.get("GITMONITOR_CONFIG")
        or "~/.config/gitmonitor/config.json")
    try:
        with open(cfg_path) as f: return os.path.expanduser(json.load(f).get("data_dir") or "~/workspace/gitmonitor-host/data")
    except Exception:
        return os.path.expanduser("~/workspace/gitmonitor-host/data")
HOST_DATA = _data_dir()
PAYLOAD = os.path.join(HOST_DATA, "payload.json")
SERIES = os.path.join(HOST_DATA, "stale-series.jsonl")
STALE_SECONDS = 7200
KEEP_SECONDS = 30 * 24 * 3600


def _is_org_item(it):
    # Org-repo issues are out of the waiting count (user ruling
    # 2026-12-24, same scope as patrol): only the personal
    # account's repos count.
    repo = it.get("repo") or str(it.get("id") or "").split("#")[0]
    owner = repo.partition("/")[0]
    return bool(owner) and owner != "by940528-sudo"


def compute(payload):
    gen = int(payload.get("generated_at") or 0)
    items = (payload.get("snapshot") or {}).get("items") or []
    stale = [it for it in items
             if it.get("kind") == "issue"
             and not _is_org_item(it)
             and not it.get("blocked")
             and it.get("work_status") != "blocked"
             and gen - int(it.get("updated_at") or gen) > STALE_SECONDS]
    return gen, stale


def main():
    now = int(time.time())
    hour = now - (now % 3600)
    try:
        with open(PAYLOAD) as f:
            payload = json.load(f)
    except Exception as e:
        print(json.dumps({"error": f"payload unreadable: {e}"}))
        return 1
    gen, stale = compute(payload)
    if not gen:
        print(json.dumps({"error": "payload has no generated_at"}))
        return 1
    entry = {"hour": hour, "ts": now, "payload_gen": gen,
             "count": len(stale),
             "ids": [it.get("ref") or it.get("id") for it in stale]}
    entries = {}
    if os.path.exists(SERIES):
        with open(SERIES) as f:
            for ln in f:
                try:
                    e = json.loads(ln)
                    entries[int(e["hour"])] = e
                except Exception:
                    pass
    entries[hour] = entry
    ordered = [entries[h] for h in sorted(entries)
               if h >= hour - KEEP_SECONDS]
    tmp = SERIES + ".tmp"
    with open(tmp, "w") as f:
        for e in ordered:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, SERIES)
    print(json.dumps(entry, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
