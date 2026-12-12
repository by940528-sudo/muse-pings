#!/usr/bin/env python3
"""metrics — Phase 0 测量（by940528-sudo/muse-ops#220）：从板 git 历史
与 stamps 分支现算基线，产出 JSON。

口径状态：操作定义待值日裁定（ops#220，截至基线产出时评论 0 条）。
全部数法集中在 DEFINITIONS 一处、逐项标 provisional；裁定到达后只改
该处定义与对应纯函数，不散改。取不到仓内数据源的数写 unknown 并
说明缺什么，不估算冒充实测。

数据源（只读 git）：board/ 与 board-archive/ 的提交历史（行转移）、
main 与 stamps 分支的戳提交（唤醒代理）。派生延迟（外部事件→文员
落行）与 REST 消耗、空转词元不在仓内，须外部输入 JSON 喂入
（--external），未喂即 unknown。

用法：python3 metrics.py [--clone <仓路径>] [--since <epoch>]
     [--until <epoch>] [--next-output <文件> ...]
     [--external <json文件>] [--out <文件>]
"""
import argparse
import bisect
import collections
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boardhist  # noqa: E402
import stats_extract  # noqa: E402

JST = timezone(timedelta(hours=9))

# 口径定义唯一出处。status=pending_ruling 表示值日裁定未到，
# 现行数法为 provisional，裁定后以裁定为准重算基线。
DEFINITIONS = {
    "status": "pending_ruling",
    "bai0_share": "provisional：done 转移中行 owner=bai0 的占比"
                  "（另报 claimed 占比与 actor=bai0 的 done 占比作对照）；"
                  "「亲自做的活」是否含审查/裁决行待裁定",
    "stuck": "provisional：两类分开报——(a) doing 被回收（reaped）"
             "次数与回收前 doing 时长；(b) ready 且 blocked_by 非空的"
             "阻塞段次数与时长。「卡住」取哪类/阈值待裁定",
    "rotation_recovery": "provisional：reaped 后至该行下一次 claimed"
                         "的分钟数（未再认领的不计入时长、单报计数）",
    "wake": "戳提交（main 与 stamps 分支 team stamp/beat/team next）"
            "计一次唤醒，按 JST 日与成员计数；同成员同秒去重",
    "empty_round": "provisional：唤醒后 15 分钟内该成员无板提交"
                   "（claim/done/add/dispatch 等）计空轮",
    "wake_latency": "义务产生（行 created 或 reassigned 到 owner、"
                    "state=ready/review）至该 owner 下一次戳提交的分钟数",
    "derivation_latency": "外部事件（PR 开/评论等）至文员落行分钟数；"
                          "事件时刻不在仓内，须 --external 喂入，"
                          "与唤醒延迟分开报",
    "team_next_chars": "--next-output 喂入的 team next 输出文本字符数"
                       "（含换行）；未喂 unknown，脚本不自跑 team next"
                       "（其写戳有副作用）",
    "idle_tokens": "空转词元不在仓内，须 --external 喂入，未喂 unknown",
    "rest": "REST 消耗不在仓内，须 --external 喂入，未喂 unknown",
}

_ACTOR_RE = re.compile(r"\bby (bai\d+|main|clerk)\b|^\[clerk\]|beat (bai\d+)")
_STAMP_RE = re.compile(r"(?:team stamp|team next) by (bai\d+)|^beat (bai\d+)")


def _git(clone, *args):
    r = subprocess.run(["git", "-C", clone] + list(args),
                       capture_output=True, text=True, timeout=300)
    return r.stdout if r.returncode == 0 else ""


def actor_of(subject):
    m = _ACTOR_RE.search(subject or "")
    if not m:
        return None
    if subject.startswith("[clerk]"):
        return "clerk"
    return m.group(1) or m.group(2)


def board_events(clone):
    """板转移事件（stats_extract 类别口径）＋ actor 与 blocked_by。
    stats_extract 的 slim 不含 blocked_by，故此处自走 board_commits，
    类别判据复用 stats_extract.classify 不另立。"""
    subjects = {}
    for line in _git(clone, "log", "--reverse",
                     "--format=%H%x09%ct%x09%s").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            subjects[parts[0]] = parts[2]
    state, events = {}, []
    for epoch, sha, changes in boardhist.board_commits(clone):
        for _status, path in changes:
            stem = path.rsplit("/", 1)[-1][:-len(".tsv")]
            if not stem.isdigit():
                continue
            rid = int(stem)
            after = boardhist.file_row_at(clone, sha, path)
            before = state.get(rid)
            if after is None and before is None:
                continue
            events.append({
                "row_id": rid, "epoch": epoch,
                "actor": actor_of(subjects.get(sha, "")),
                "category": stats_extract.classify(before, after, path),
                "from": _slim(before), "to": _slim(after)})
            if after is None:
                state.pop(rid, None)
            else:
                state[rid] = after
    return events


def _slim(row):
    if row is None:
        return None
    return {"state": row.get("state"), "owner": row.get("owner"),
            "gen": row.get("gen"),
            "blocked_by": list(row.get("blocked_by") or [])}


def stamp_wakes(clone, refs=("HEAD", "origin/stamps")):
    """戳提交 -> [(epoch, member)]，同成员同秒去重、时刻升序。"""
    seen = set()
    for ref in refs:
        out = _git(clone, "log", ref, "--format=%ct%x09%s")
        for line in out.splitlines():
            epoch, _, subject = line.partition("\t")
            m = _STAMP_RE.search(subject)
            if m and epoch.isdigit():
                seen.add((int(epoch), m.group(1) or m.group(2)))
    return sorted(seen)


def _pct(part, whole):
    return round(100.0 * part / whole, 2) if whole else None


def _dist(minutes):
    """分钟数分布：n/中位/均值/p90/max；空集全 None。"""
    if not minutes:
        return {"n": 0, "median_min": None, "mean_min": None,
                "p90_min": None, "max_min": None}
    s = sorted(minutes)
    return {"n": len(s),
            "median_min": round(s[len(s) // 2], 2),
            "mean_min": round(sum(s) / len(s), 2),
            "p90_min": round(s[min(len(s) - 1, int(len(s) * 0.9))], 2),
            "max_min": round(s[-1], 2)}


def bai0_share(events):
    done = [e for e in events if e["category"] == "done"]
    claimed = [e for e in events if e["category"] == "claimed"]
    return {
        "done_total": len(done),
        "done_owner_bai0": sum(1 for e in done
                               if (e["to"] or {}).get("owner") == "bai0"),
        "done_owner_bai0_pct": _pct(
            sum(1 for e in done if (e["to"] or {}).get("owner") == "bai0"),
            len(done)),
        "done_actor_bai0_pct": _pct(
            sum(1 for e in done if e["actor"] == "bai0"), len(done)),
        "claimed_total": len(claimed),
        "claimed_owner_bai0_pct": _pct(
            sum(1 for e in claimed
                if (e["to"] or {}).get("owner") == "bai0"), len(claimed)),
    }


def stuck(events, until):
    """(a) reaped 前 doing 时长；(b) ready+blocked 阻塞段时长。"""
    doing_since, blocked_since = {}, {}
    reap_min, blocked_min = [], []
    for e in events:
        rid, t, to = e["row_id"], e["epoch"], e["to"] or {}
        if e["category"] == "claimed":
            doing_since[rid] = t
        if e["category"] == "reaped":
            if rid in doing_since:
                reap_min.append((t - doing_since.pop(rid)) / 60.0)
        if to.get("state") in ("done", "doing") or not to.get("blocked_by"):
            if rid in blocked_since:
                blocked_min.append((t - blocked_since.pop(rid)) / 60.0)
        elif to.get("state") == "ready" and rid not in blocked_since:
            blocked_since[rid] = t
    open_blocked = [(until - t) / 60.0 for t in blocked_since.values()]
    return {"reaped_count": sum(1 for e in events
                                if e["category"] == "reaped"),
            "reaped_doing_duration": _dist(reap_min),
            "blocked_episodes_closed": len(blocked_min),
            "blocked_duration_closed": _dist(blocked_min),
            "blocked_open_now": len(open_blocked),
            "blocked_open_age": _dist(open_blocked)}


def rotation_recovery(events):
    pending, minutes = {}, []
    for e in events:
        if e["category"] == "reaped":
            pending[e["row_id"]] = e["epoch"]
        elif e["category"] == "claimed" and e["row_id"] in pending:
            minutes.append((e["epoch"] - pending.pop(e["row_id"])) / 60.0)
    return {"recovered": _dist(minutes),
            "reaped_not_reclaimed": len(pending)}


def wake_stats(wakes, events, window_sec=900):
    per_day = collections.Counter()
    for epoch, member in wakes:
        day = datetime.fromtimestamp(epoch, JST).strftime("%Y-%m-%d")
        per_day[(day, member)] += 1
    board_acts = collections.defaultdict(list)
    for e in events:
        if e["actor"]:
            board_acts[e["actor"]].append(e["epoch"])
    for v in board_acts.values():
        v.sort()
    empty = collections.Counter()
    total = collections.Counter()
    for epoch, member in wakes:
        total[member] += 1
        acts = board_acts.get(member, [])
        i = bisect.bisect_right(acts, epoch)
        if i >= len(acts) or acts[i] > epoch + window_sec:
            empty[member] += 1
    return {
        "per_member_day": {f"{d} {m}": n
                           for (d, m), n in sorted(per_day.items())},
        "total_wakes": len(wakes),
        "empty_rounds": sum(empty.values()),
        "empty_round_pct": _pct(sum(empty.values()), len(wakes)),
        "empty_by_member": {m: {"wakes": total[m], "empty": empty[m],
                                "empty_pct": _pct(empty[m], total[m])}
                            for m in sorted(total)},
    }


def wake_latency(events, wakes):
    by_member = collections.defaultdict(list)
    for epoch, member in wakes:
        by_member[member].append(epoch)
    minutes, no_wake = [], 0
    for e in events:
        to = e["to"] or {}
        owner = to.get("owner")
        if e["category"] not in ("created", "reassigned"):
            continue
        if not owner or owner == "pool" or \
                to.get("state") not in ("ready", "review"):
            continue
        stamps = by_member.get(owner, [])
        i = bisect.bisect_left(stamps, e["epoch"])
        if i < len(stamps):
            minutes.append((stamps[i] - e["epoch"]) / 60.0)
        else:
            no_wake += 1
    return {"obligation_to_wake": _dist(minutes),
            "obligations_without_later_wake": no_wake}


def derivation_latency(external):
    pairs = (external or {}).get("derivation_pairs") or []
    minutes = [(p["derived_epoch"] - p["event_epoch"]) / 60.0
               for p in pairs
               if p.get("derived_epoch") is not None
               and p.get("event_epoch") is not None]
    if not minutes:
        return {"status": "unknown",
                "reason": "事件时刻（PR 开/评论）不在仓内，"
                          "须 --external derivation_pairs 喂入"}
    return {"status": "measured", "event_to_row": _dist(minutes)}


def measure(clone, since=0, until=None, next_outputs=(), external=None):
    events = [e for e in board_events(clone)
              if e["epoch"] >= since
              and (until is None or e["epoch"] <= until)]
    wakes = [(t, m) for t, m in stamp_wakes(clone)
             if t >= since and (until is None or t <= until)]
    end = until or (max([e["epoch"] for e in events], default=since))
    ext = external or {}
    return {
        "definitions": DEFINITIONS,
        "window": {"since_epoch": since, "until_epoch": end,
                   "board_events": len(events)},
        "bai0_share": bai0_share(events),
        "stuck": stuck(events, end),
        "rotation_recovery": rotation_recovery(events),
        "wakes": wake_stats(wakes, events),
        "wake_latency": wake_latency(events, wakes),
        "derivation_latency": derivation_latency(ext),
        "team_next_chars": (
            {"status": "measured",
             "samples": [len(t) for t in next_outputs]}
            if next_outputs else
            {"status": "unknown",
             "reason": "未喂 --next-output；脚本不自跑 team next"
                       "（写戳副作用），采样文本喂入后计字符数"}),
        "idle_tokens": ext.get("idle_tokens") or {
            "status": "unknown",
            "reason": "空转词元不在仓内，须 --external idle_tokens 喂入"},
        "rest": ext.get("rest") or {
            "status": "unknown",
            "reason": "REST 消耗不在仓内，须 --external rest 喂入"},
        "clerk_minutes_daily": ext.get("clerk_minutes_daily") or {
            "status": "unknown",
            "reason": "文员逐日分钟数在账单接口（方案 §7），"
                      "须 --external clerk_minutes_daily 喂入"},
    }


def main():
    ap = argparse.ArgumentParser(description="Phase 0 测量基线（JSON）")
    ap.add_argument("--clone", default=os.environ.get(
        "TEAM_CLONE", os.path.expanduser("~/workspace/muse-pings-clone")))
    ap.add_argument("--since", type=int, default=0)
    ap.add_argument("--until", type=int, default=None)
    ap.add_argument("--next-output", action="append", default=[])
    ap.add_argument("--external", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    texts = []
    for path in args.next_output:
        with open(path, encoding="utf-8") as f:
            texts.append(f.read())
    external = None
    if args.external:
        with open(args.external, encoding="utf-8") as f:
            external = json.load(f)
    result = measure(args.clone, since=args.since, until=args.until,
                     next_outputs=texts, external=external)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"metrics: -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
