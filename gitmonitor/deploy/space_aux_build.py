#!/usr/bin/env python3
"""Build the Git-monitoring space's two auxiliary data files in its root:
intervention-series.json (page 4) and team-quota-data.jsonl +
team-usage-history.jsonl (page 2), from living sources:
- payload.json (gitmonitor host publish) for the intervention series;
- muse-pings stamps branch heartbeat heads for member usage.
Idempotent; safe to run every minute. State in aux-state.json next to
the gitmonitor data dir.

Also runs the space-frontend freshness check (space_frontend.py,
board 9726): when gitmonitor/space/ on origin/main drifts from the
installed space code, a wake entry lands in guard-wake.json so the
guard hook wakes the agent to re-publish via artifact tools; data
sync itself never blocks on it. `--check-frontend` runs only that
check (exit 0 current/not installed, 3 stale+wake issued, 2 stale
in cooldown, 1 check error).
"""
import json, os, subprocess, sys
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
            if name not in ("GITMONITOR_CONFIG", "GITMONITOR_DATA_DIR", "GITMONITOR_SPACE_DIR"):
                raise KeyError(name)
            return os.environ.get(name)
from datetime import datetime, timezone, timedelta

def _expand(path):
    # Config and env paths may use the ~/... form install.py writes
    # by default; every reader must expand it (ops#1008: an
    # unexpanded clone fell through to the guard shallow clone).
    return os.path.expanduser(path) if path else path

def _config_path():
    return _expand(flags.get("GITMONITOR_CONFIG")
                   or "~/.config/gitmonitor/config.json")

def _config():
    path = _config_path()
    try:
        with open(path) as f: return json.load(f)
    except Exception:
        return {}
_CFG = _config()
HOST_DATA = _expand(flags.get("GITMONITOR_DATA_DIR")
                    or _CFG.get("data_dir")
                    or "~/workspace/gitmonitor-host/data")
SPACE = _expand(flags.get("GITMONITOR_SPACE_DIR")
                or _CFG.get("space_dir")
                or "~/workspace/ts-spaces/git-jian-kong")
STATE_PATH = os.path.join(HOST_DATA, "aux-state.json")

def _clone_path():
    # The collector's clone is the single source of truth: read it
    # from the live gitmonitor config (ops#864 home-clone layout).
    # The old /opt/muse-pings path died with the pre-#864 layout;
    # hardcoding it made every git call fail silently and the
    # quota file was rewritten empty (2026-12-22 page-2 outage).
    try:
        with open(_config_path()) as f:
            clone = _expand(json.load(f).get("clone"))
        if clone and os.path.isdir(clone):
            return clone
    except Exception:
        pass
    for cand in (os.path.expanduser("~/workspace/team-next/muse-pings"), os.path.expanduser("~/workspace/muse-pings")):
        if os.path.isdir(cand):
            return cand
    return os.path.expanduser("~/workspace/team-next/muse-pings")

CLONE = _clone_path()
JST = timezone(timedelta(hours=9))

def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default

def save_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)

def hour_start(ts):
    return ts - (ts % 3600)

# ---------- intervention series ----------
def _stale_series_entries():
    """Stored hourly stale counts from stale_series.py (host data
    dir): list of (hour, count), ascending. The chart's stale_pool
    reads this series; the snapshot no longer computes the metric
    (retired 2026-12-23 -- see stale_series.py)."""
    entries = []
    try:
        with open(os.path.join(HOST_DATA, "stale-series.jsonl")) as f:
            for ln in f:
                try:
                    e = json.loads(ln)
                    entries.append((int(e["hour"]), int(e["count"])))
                except Exception:
                    pass
    except Exception:
        pass
    return sorted(entries)


def _stale_at(entries, hour):
    val = None
    for h, c in entries:
        if h <= hour:
            val = c
        else:
            break
    return val


def _is_org_item(it):
    # Org-repo issues are out of the waiting count (user ruling
    # 2026-12-24, same scope as patrol).
    repo = it.get("repo") or str(it.get("id") or "").split("#")[0]
    owner = repo.partition("/")[0]
    return bool(owner) and owner != "by940528-sudo"


def build_intervention(payload, state):
    series_path = os.path.join(SPACE, "intervention-series.json")
    series = load_json(series_path, {"generated_at": 0, "bucket_seconds": 3600,
                                     "stale_pool_kind": "stock_open_issues_stale_gt_2h",
                                     "buckets": []})
    gen = int(payload.get("generated_at") or 0)
    snap = payload.get("snapshot") or {}
    items = snap.get("items") or []
    # Fallback only until the hourly script's first entry exists:
    # the same simple rule stale_series.py applies.
    stale_fallback = sum(
        1 for it in items
        if it.get("kind") == "issue" and not _is_org_item(it)
        and not it.get("blocked")
        and it.get("work_status") != "blocked"
        and gen - int(it.get("updated_at") or gen) > 7200)
    stale_entries = _stale_series_entries()
    # 文件被删（弄断/轮换）时状态短路会让第4页永远空：缺失必重建。
    # 当前小时 stale_pool 与现算值不一致也必重建：旧版 aux（克隆被
    # 重置回 main）写下的含组织仓计数不能靠短路一直留着。
    cur_hour0 = hour_start(gen)
    expected_stale = _stale_at(stale_entries, cur_hour0)
    if expected_stale is None:
        expected_stale = stale_fallback
    cur_bucket = next((b for b in series.get("buckets") or []
                       if b.get("start") == cur_hour0), None)
    # bai0_named is a stock like stale_pool, counted from the
    # board rows in the payload itself: open rows owned by bai0
    # right now. Not snapshot bai0_mention_ids -- a collector
    # still on old code counts issue mentions there, and the old
    # first-seen cumulative flow never fell when rows closed
    # (2026-12-24 user ruling: board true namings only).
    named_stock = sum(1 for it in items
                      if it.get("kind") == "board"
                      and it.get("owner") == "bai0")
    if gen <= int(state.get("last_payload_gen") or 0) \
            and int(series.get("generated_at") or 0) >= gen \
            and cur_bucket is not None \
            and cur_bucket.get("stale_pool") == expected_stale \
            and cur_bucket.get("bai0_named") == named_stock:
        return False
    cur_hour = hour_start(gen)
    buckets = {b["start"]: b for b in series.get("buckets") or []}
    if buckets:
        first_missing = max(buckets) + 3600
    else:
        first_missing = cur_hour
    h = first_missing
    while h < cur_hour:
        buckets[h] = {"start": h, "bai0_named": 0,
                      "stale_pool": _stale_at(stale_entries, h)}
        h += 3600
    cur_stale = _stale_at(stale_entries, cur_hour)
    buckets[cur_hour] = {"start": cur_hour,
                         "bai0_named": named_stock,
                         "stale_pool": stale_fallback
                         if cur_stale is None else cur_stale}
    ordered = [buckets[k] for k in sorted(buckets)][-48:]
    series["buckets"] = ordered
    latest_stale = None
    for b in ordered:
        if b["stale_pool"] is not None:
            latest_stale = b["stale_pool"]
    # Total is the current stock (latest bucket), not a 48h sum.
    series["totals"] = {"bai0_named": ordered[-1]["bai0_named"]
                        if ordered else 0,
                        "stale_pool": latest_stale}
    series["generated_at"] = gen
    save_json_atomic(series_path, series)
    state["last_payload_gen"] = gen
    return True

# ---------- member usage ----------
def git(*args):
    return subprocess.run(["git", "-c", f"safe.directory={CLONE}", "-C", CLONE, *args],
                          capture_output=True, text=True, timeout=120).stdout

def parse_stamp_head(text):
    lines = (text or "").splitlines()
    if not lines:
        return None
    try:
        epoch = int(lines[0].strip())
    except Exception:
        return None
    kv = {}
    for ln in lines[1:]:
        if ": " in ln:
            k, v = ln.split(": ", 1)
            kv[k.strip()] = v.strip()
    return epoch, kv

def reset_epoch(s):
    if not s or s == "unknown":
        return None
    try:
        dt = datetime.strptime(s.replace(" JST", ""), "%Y-%m-%d %H:%M").replace(tzinfo=JST)
        return int(dt.timestamp())
    except Exception:
        return None

class SourceUnavailable(Exception):
    pass

def build_usage(state, now, floor_ts=0):
    git("fetch", "--quiet", "origin", "stamps")
    members = []
    tree = git("ls-tree", "--name-only", "origin/stamps:stamps")
    for name in tree.split():
        if name.startswith("bai") and name.endswith(".txt"):
            members.append(name[:-4])
    members.sort(key=lambda m: int(m[3:]))
    if not members:
        # Dead source (bad clone path, failed fetch): never let an
        # empty member set reach the quota file -- that is how the
        # file was rewritten to 0 rows while history stayed alive.
        raise SourceUnavailable(
            f"no member stamps under origin/stamps in clone {CLONE}")
    quota_rows = []
    hist_new = {}  # who -> list of (ts, pct, reset)
    last_commit = state.setdefault("stamp_commit", {})
    for m in members:
        text = git("show", f"origin/stamps:stamps/{m}.txt")
        parsed = parse_stamp_head(text)
        if not parsed:
            continue
        epoch, kv = parsed
        rep = reset_epoch(kv.get("reset_at"))
        quota_rows.append({"who": m, "stamp_ts": epoch,
                           "used_pct": kv.get("used_pct"),
                           "quota_rem": kv.get("quota_rem"),
                           "reset_at": str(rep) if rep else kv.get("reset_at"),
                           "sync_ts": now})
        # history: walk commits newer than the last processed one
        if m in last_commit:
            log_args = ["log", "--format=%H", "--reverse",
                        f"{last_commit[m]}..origin/stamps"]
        else:
            log_args = ["log", "--format=%H", "--reverse",
                        f"--since={max(0, floor_ts - 3600)}", "origin/stamps"]
        commits = git(*log_args, "--", f"stamps/{m}.txt").split()
        pts = []
        for c in commits:
            hp = parse_stamp_head(git("show", f"{c}:stamps/{m}.txt"))
            if not hp:
                continue
            he, hkv = hp
            pct = hkv.get("used_pct")
            if pct is None or pct == "unknown":
                continue
            pts.append((he, int(pct), reset_epoch(hkv.get("reset_at")) or rep or 0))
        if pts:
            hist_new[m] = pts
        head = git("rev-parse", "origin/stamps").strip()
        if head:
            last_commit[m] = head
    # quota file: full rewrite each run (latest snapshot per member).
    # Atomic (same-dir tmp + fsync + replace), and an empty row set
    # never replaces a non-empty file: empty here means the source
    # broke mid-run, not that the team vanished.
    qpath = os.path.join(SPACE, "team-quota-data.jsonl")
    if not quota_rows and os.path.exists(qpath) \
            and os.path.getsize(qpath) > 0:
        raise SourceUnavailable(
            "computed 0 quota rows; keeping previous quota file")
    with open(qpath + ".tmp", "w") as f:
        for r in quota_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(qpath + ".tmp", qpath)
    # history file: append points newer than the file's per-member max ts
    hpath = os.path.join(SPACE, "team-usage-history.jsonl")
    existing_max = {}
    lines = []
    if os.path.exists(hpath):
        with open(hpath) as f:
            lines = f.readlines()
        for ln in lines:
            try:
                r = json.loads(ln)
                existing_max[r["who"]] = max(existing_max.get(r["who"], 0), int(r["ts"]))
            except Exception:
                pass
    appended = 0
    with open(hpath, "a") as f:
        for m, pts in hist_new.items():
            for ts, pct, rep in sorted(set(pts)):
                if ts > existing_max.get(m, 0):
                    f.write(json.dumps({"who": m, "ts": ts, "pct": pct, "reset": rep},
                                       ensure_ascii=False) + "\n")
                    appended += 1
    return len(quota_rows), appended

def _frontend_check(state, now):
    """Frontend drift check; failure is reported, never raised:
    a broken check must not block the data sync (the payload copy
    is the next ExecStart in the same unit), and must not be
    silent either -- it lands in the round's JSON output."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import space_frontend
        return space_frontend.check_frontend(
            CLONE, SPACE, os.path.join(HOST_DATA, "guard-wake.json"),
            state, now)
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}

def main():
    if "--check-frontend" in sys.argv[1:]:
        state = load_json(STATE_PATH, {})
        now = int(datetime.now(tz=timezone.utc).timestamp())
        result = _frontend_check(state, now)
        save_json_atomic(STATE_PATH, state)
        print(json.dumps({"space_frontend": result}))
        if result.get("status") in ("current", "not_installed"):
            return
        if result.get("status") == "error":
            sys.exit(1)  # error is always 1; wake or not is in the JSON
        sys.exit(3 if result.get("wake") else 2)
    payload = load_json(os.path.join(HOST_DATA, "payload.json"), {})
    state = load_json(STATE_PATH, {})
    now = int(datetime.now(tz=timezone.utc).timestamp())
    changed_intervention = build_intervention(payload, state) if payload else False
    floor_ts = now - 48 * 3600
    hpath0 = os.path.join(SPACE, "team-usage-history.jsonl")
    if os.path.exists(hpath0):
        maxima = {}
        with open(hpath0) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                    maxima[r["who"]] = max(maxima.get(r["who"], 0), int(r["ts"]))
                except Exception:
                    pass
        if maxima:
            floor_ts = min(maxima.values())
    try:
        nq, na = build_usage(state, now, floor_ts)
    except SourceUnavailable as e:
        frontend = _frontend_check(state, now)
        save_json_atomic(STATE_PATH, state)
        print(json.dumps({"intervention_updated": changed_intervention,
                          "quota_error": str(e),
                          "space_frontend": frontend}))
        sys.exit(1)
    frontend = _frontend_check(state, now)
    save_json_atomic(STATE_PATH, state)
    print(json.dumps({"intervention_updated": changed_intervention,
                      "quota_rows": nq, "history_appended": na,
                      "space_frontend": frontend}))

if __name__ == "__main__":
    main()
