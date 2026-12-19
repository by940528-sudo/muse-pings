#!/usr/bin/env python3
"""metrics_daily — 每日五个数一页（by940528-sudo/muse-ops#493，
板行 3296；外审报告 §3.9、设计 §3.3）。

world-builder 附带生成 metrics/<日期>.md（JST 完整日）落 world
孤儿分支。本模块只做计算与渲染，发布仍走 worldbuild 文件集；
run_publish 每轮检查近 BACKFILL_DAYS 天完整日页面，缺失才生成
（每日一次重算、产出中断后缺页回补并在页内标生成时刻），
已有页面不重写——序列连续性与产出时刻由 world 分支提交史核。

五项口径（取不到写 unknown，不估算）：
1. 空轮占比与空轮词元（分人）：戳史（stamps 分支）逐戳重建
   戳时刻板面，沿空轮状态判据（is_empty_round：名下无 ready
   未堵行且无 doing 行）。空轮词元
   unknown——used_pct 为周百分比整数无法归因到轮（Phase 0
   基线同口径）。
2. bai0 词元构成：unknown——无分项（唤醒/裁决/实装/规范
   维护）词元数据源，不以轮次冒充词元；附 bai0 当日轮次
   计数作背景并明示非词元。
3. 义务延迟 P50/P90（按种类）：板行首现 ready → 首次 doing
   的秒数，按行 kind 分组（空 kind 记「未标」），样本为首次
   doing 落在当日者；nearest-rank，n<5 只列原始值（Phase 0
   分位规则）。当日终仍 ready 未被认领者计 censored 单列。
   派生义务（PR 审查等非板行）历史不可重建，不在本项内，
   页内明示。
4. 最老未处理义务及龄：日终板面重建，分 ready 未堵 /
   ready 被堵 / doing 三类各列最老一行及龄（自首现起）。
5. 补丁率（trailing 7 天至日终）：BRIEF 提交数/周
   （muse-ops spec/BRIEF.md，REST commits 计数）＋工具改动
   行/周（muse-pings *.py+team，排除 clerk/tests/ 与
   *_test.py，本地 git numstat）对比业务仓提交数/周
   （muse-trpg/muse-btc/muse-math 目标分支，REST 计数）。
   基线窗引板行 3272 核定帖原料窗（2026-12-08 05:30 至
   12-15 05:30 JST，by940528-sudo/muse-ops#316 评论
   7713010593），基线数值按本口径复算后登记于 BASELINE；
   3272 原数字未净化（含测试/搬运）只作出处引用。
"""
import collections
import math
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))  # 仓根模块（teamlib）
import teamlib  # noqa: E402 仓注册表单一正本

JST = timezone(timedelta(hours=9))


# ---------- 板/戳历史与空轮判据（ops#653 迁入本模块） ----------

def pct_rank(values, p):
    """nearest-rank 分位数：排序后取 ceil(p/100*n) 名（1 起）。"""
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(p / 100.0 * len(s)))
    return s[k - 1]


def is_empty_round(rows, member):
    """空轮状态判据：名下无 ready 未堵行且无 doing 行。
    返回 (是否空轮, 池可认领行数)。rows 为板面行 dict 序列。"""
    mine_ready = any(r["owner"] == member and r["state"] == "ready"
                     and not r["blocked_by"] for r in rows)
    mine_doing = any(r["owner"] == member and r["state"] == "doing"
                     for r in rows)
    pool_claimable = sum(1 for r in rows if r["owner"] == "pool"
                         and r["state"] == "ready"
                         and not r["blocked_by"])
    return (not mine_ready and not mine_doing), pool_claimable


class _Batch:
    """常驻 git cat-file --batch（与 boardhist 同法，避免逐文件
    git show 的固定调用税）。"""

    def __init__(self, clone):
        self.clone = clone
        self.proc = subprocess.Popen(
            ["git", "-C", clone, "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read(self, spec):
        try:
            self.proc.stdin.write((spec + "\n").encode())
            self.proc.stdin.flush()
            header = self.proc.stdout.readline().decode(
                "utf-8", "replace").rstrip("\n")
            if not header or header.endswith(" missing"):
                return ""
            size = int(header.split(" ")[2])
            data = b""
            while len(data) < size:
                chunk = self.proc.stdout.read(size - len(data))
                if not chunk:
                    raise OSError("cat-file 输出截断")
                data += chunk
            self.proc.stdout.read(1)
            return data.decode("utf-8", "surrogateescape")
        except (OSError, ValueError, IndexError):
            return ""

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def _git(clone, *args):
    r = subprocess.run(["git", "-C", clone] + list(args),
                       capture_output=True, text=True, timeout=300)
    return r.stdout if r.returncode == 0 else ""


def load_board_versions(clone, rev, until):
    """全行版本重建：{rid: [version,...]} + 提交清单。
    version={epoch,sha,subject,path,row,migration}；同提交同行
    board 删除+board-archive 新增（归档移动）只记归档版。"""
    out = _git(clone, "log", "--reverse",
               "--format=COMMIT\t%H\t%ct\t%s", "--name-status",
               rev, "--", "board", "board-archive")
    commits, cur = [], None
    for line in out.splitlines():
        if line.startswith("COMMIT\t"):
            _c, sha, epoch, subject = line.split("\t", 3)
            cur = {"sha": sha, "epoch": int(epoch),
                   "subject": subject, "changes": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            parts = line.split("\t")
            path = parts[-1]
            if (path.startswith(("board/", "board-archive/"))
                    and path.endswith(".tsv")):
                cur["changes"].append(path)
    batch = _Batch(clone)
    versions = collections.defaultdict(list)
    try:
        for c in commits:
            if c["epoch"] > until:
                continue
            by_rid = {}
            for path in c["changes"]:
                stem = path.rsplit("/", 1)[-1][:-len(".tsv")]
                if not stem.isdigit():
                    continue
                rid = int(stem)
                # 归档版优先于活板删除版
                if rid not in by_rid or path.startswith(
                        "board-archive/"):
                    by_rid[rid] = path
            migration = "migrate board.tsv" in c["subject"]
            for rid, path in sorted(by_rid.items()):
                text = batch.read(f"{c['sha']}:{path}")
                rows = teamlib.parse_board(text) if text else []
                versions[rid].append({
                    "epoch": c["epoch"], "sha": c["sha"],
                    "subject": c["subject"], "path": path,
                    "row": rows[0] if rows else None,
                    "migration": migration and not versions[rid],
                })
    finally:
        batch.close()
    return dict(versions), commits


def load_stamps(clone, rev, until):
    """stamps 分支戳史：{member: [stamp dict,...]} 时刻升序。
    戳 epoch 以文件首行为准（轮次开始），提交时刻另记。"""
    out = _git(clone, "log", "--reverse",
               "--format=COMMIT\t%H\t%ct\t%s", "--name-status",
               rev, "--", "stamps")
    commits, cur = [], None
    for line in out.splitlines():
        if line.startswith("COMMIT\t"):
            _c, sha, epoch, subject = line.split("\t", 3)
            cur = {"sha": sha, "epoch": int(epoch),
                   "subject": subject, "changes": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            path = line.split("\t")[-1]
            if path.startswith("stamps/") and path.endswith(".txt"):
                cur["changes"].append(path)
    batch = _Batch(clone)
    stamps = collections.defaultdict(list)
    try:
        for c in commits:
            for path in c["changes"]:
                member = path[len("stamps/"):-len(".txt")]
                text = batch.read(f"{c['sha']}:{path}")
                st = teamlib.parse_stamp(text) if text else None
                if st is None or st["epoch"] > until:
                    continue
                rec = {k: st.get(k) for k in
                       ("epoch", "used_pct", "quota_rem", "reset_at",
                        "team_ver", "brief_ver", "round_gap",
                        "next_interval_min")}
                # teamlib.parse_stamp 的 round_gap 为原文串
                # （数字或 none），归一为 int/None
                rg = rec.get("round_gap")
                rec["round_gap"] = int(rg) if str(rg).isdigit() \
                    else None
                rec["member"] = member
                rec["commit_epoch"] = c["epoch"]
                rec["commit_sha"] = c["sha"]
                stamps[member].append(rec)
    finally:
        batch.close()
    for member in stamps:
        stamps[member].sort(key=lambda s: s["epoch"])
        # 同 epoch 重复写戳只留最后提交
        dedup = []
        for s in stamps[member]:
            if dedup and dedup[-1]["epoch"] == s["epoch"]:
                dedup[-1] = s
            else:
                dedup.append(s)
        stamps[member] = dedup
    return dict(stamps)


def flat_versions_sorted(versions, until):
    """全行版本拍平按 (epoch, rid) 升序：[(epoch, rid, version)]。
    排序键只取 epoch/rid——同行同 epoch 多个版本（同秒多次写板）
    时元组第三元 dict 会被比较而 TypeError 崩溃（板行 3084，
    2026-12-14 验收实跑）；同键版本保持 versions 内原序（git log
    顺序，stable sort），板面重建以最后写入者为准。"""
    return sorted(
        ((v["epoch"], rid, v) for rid, vs in versions.items()
         for v in vs if v["epoch"] <= until),
        key=lambda t: (t[0], t[1]))
BACKFILL_DAYS = 14
BUSINESS_REPOS = ("muse-trpg", "muse-btc", "muse-math")
BRIEF_REPO = "muse-ops"
BRIEF_PATH = "spec/BRIEF.md"
TOOL_REPO = "muse-pings"
# 基线：窗引板行 3272 核定帖（ops#316 评论 7713010593）原料窗，
# 数值按本模块口径复算（见 PR 正文复算命令），不自创基线窗。
BASELINE = {
    "window": "2026-12-08 05:30 至 2026-12-15 05:30 JST",
    "source": "板行 3272 核定帖 by940528-sudo/muse-ops#316 "
              "评论 7713010593 原料窗，按本页口径复算"
              "（登记时点快照）",
    # 2026-12-15 bai6 按本口径复算（patch_rate 于基线窗终点）：
    # BRIEF 86 与 3272 原料数一致；工具提交 421（3272 未净化
    # 524 含测试/合并）；业务仓 trpg 1202+btc 70+math 250。
    "brief_commits": 86,
    "tool_lines_added": 31622,
    "tool_lines_deleted": 10949,
    "business_commits": 1522,
}


def day_bounds(date_str):
    """JST 日期 -> [start, end) epoch。"""
    d = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=JST)
    return int(d.timestamp()), int((d + timedelta(days=1)).timestamp())


def complete_days(now, backfill=BACKFILL_DAYS):
    """now 之前最近 backfill 个完整 JST 日，日期升序。"""
    today = datetime.fromtimestamp(now, JST).date()
    return [(today - timedelta(days=i)).isoformat()
            for i in range(backfill, 0, -1)]


def _fmt_age(sec):
    sec = int(sec)
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec / 3600:.1f}h"
    return f"{sec / 86400:.1f}d"


def _fmt_jst(epoch):
    return datetime.fromtimestamp(epoch, JST).strftime(
        "%Y-%m-%d %H:%M JST")


# ---------- 1. 空轮（分人） ----------

def empty_rounds(versions, stamps, start, end):
    """当日逐戳空轮判定。返回 {member: {stamps, empty,
    empty_pool_nonempty}}，只含当日有戳成员。"""
    flat = flat_versions_sorted(versions, end - 1)
    day_stamps = sorted(
        (s["epoch"], m) for m, ss in stamps.items() for s in ss
        if start <= s["epoch"] < end)
    board_now, vi = {}, 0
    out = collections.defaultdict(
        lambda: {"stamps": 0, "empty": 0, "empty_pool_nonempty": 0})
    for epoch, member in day_stamps:
        while vi < len(flat) and flat[vi][0] <= epoch:
            _e, rid, v = flat[vi]
            if v["row"] is not None and v["path"].startswith("board/"):
                board_now[rid] = v["row"]
            else:
                board_now.pop(rid, None)
            vi += 1
        empty, pool_n = is_empty_round(
            board_now.values(), member)
        rec = out[member]
        rec["stamps"] += 1
        if empty:
            rec["empty"] += 1
            if pool_n > 0:
                rec["empty_pool_nonempty"] += 1
    return dict(out)


# ---------- 3. 义务延迟（按种类） ----------

def obligation_latency(versions, start, end):
    """板行首现 ready -> 首次 doing。返回 {kind: {values,
    censored}}；values 为首次 doing 落在当日者的延迟秒，
    censored 为日终仍 ready（首现 < end 且未 doing）行数。"""
    out = collections.defaultdict(
        lambda: {"values": [], "censored": 0})
    for _rid, vs in versions.items():
        first_ready = None
        kind = ""
        done_latency = None
        resolved = False
        for v in vs:
            row = v["row"]
            if v["epoch"] >= end:
                break
            if v["path"].startswith("board-archive/") or row is None:
                # 归档移动或板面删除：义务已离开活板，不计 censored
                resolved = True
                break
            if not v["path"].startswith("board/"):
                continue
            if first_ready is None and row["state"] == "ready":
                first_ready = v["epoch"]
                kind = row.get("kind") or "未标"
            elif first_ready is not None and row["state"] == "doing":
                resolved = True
                if start <= v["epoch"] < end:
                    done_latency = v["epoch"] - first_ready
                    kind = row.get("kind") or kind or "未标"
                break
            elif first_ready is not None and row["state"] == "done":
                resolved = True
                break
        if first_ready is None:
            continue
        if done_latency is not None:
            out[kind]["values"].append(done_latency)
        elif not resolved and first_ready < end:
            # 日终仍未首次 doing（或 doing 在日终后）：censored，
            # 只计首现已满当日者避免把当日新行全算积压亦可，
            # 此处全计并在页内注口径。
            out[kind]["censored"] += 1
    return dict(out)


def latency_summary(values):
    """Phase 0 分位规则：n<5 只列原始值；否则 P50/P90
    （nearest-rank）。返回渲染串。"""
    vals = sorted(values)
    if not vals:
        return "n=0"
    if len(vals) < 5:
        return "n=%d 原始值 %s" % (
            len(vals), "/".join(_fmt_age(v) for v in vals))
    return "n=%d P50 %s P90 %s" % (
        len(vals), _fmt_age(pct_rank(vals, 50)),
        _fmt_age(pct_rank(vals, 90)))


# ---------- 4. 最老未处理义务 ----------

def oldest_open(versions, end):
    """日终板面三类最老行。返回 {cat: {id, owner, ref, title,
    since, age_sec} 或 None}，cat=ready_free/ready_blocked/
    doing。龄自首现版本起。"""
    cats = {"ready_free": None, "ready_blocked": None,
            "doing": None}
    for rid, vs in versions.items():
        first = None
        last = None
        for v in vs:
            if v["epoch"] >= end:
                break
            if v["row"] is not None and v["path"].startswith("board/"):
                if first is None:
                    first = v["epoch"]
                last = v
            elif v["path"].startswith("board-archive/") \
                    or v["row"] is None:
                last = None
        if last is None or first is None:
            continue
        row = last["row"]
        if row["state"] == "ready":
            cat = "ready_blocked" if row.get("blocked_by") \
                else "ready_free"
        elif row["state"] == "doing":
            cat = "doing"
        else:
            continue
        cand = {"id": rid, "owner": row.get("owner", ""),
                "ref": row.get("ref", ""),
                "title": (row.get("title") or "")[:80],
                "since": first, "age_sec": end - first}
        if cats[cat] is None or cand["since"] < cats[cat]["since"]:
            cats[cat] = cand
    return cats


# ---------- 5. 补丁率 ----------

def _git(root, *args):
    r = subprocess.run(["git", "-C", root] + list(args),
                       capture_output=True, text=True, timeout=300)
    return r.stdout if r.returncode == 0 else None


def tool_lines(root, start, end, rev="origin/main"):
    """工具改动行（*.py+team，排除测试）：{commits, added,
    deleted} 或 None（git 失败）。"""
    out = _git(root, "log", "--no-merges", "--numstat",
               "--format=COMMIT %H", f"--since=@{start}",
               f"--until=@{end}", rev, "--", "*.py", "team")
    if out is None:
        return None
    commits = added = deleted = 0
    for line in out.splitlines():
        if line.startswith("COMMIT "):
            commits += 1
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        a, d, path = parts
        if path.startswith("clerk/tests/") or \
                path.endswith("_test.py"):
            continue
        if a.isdigit():
            added += int(a)
        if d.isdigit():
            deleted += int(d)
    return {"commits": commits, "added": added, "deleted": deleted}


def commit_count(api, repo, start, end, path=None, sha=None):
    """REST commits 计数（分页，超 30 页或失败返回 None；
    业务仓周提交可逾千，30 页=3000 上限留余量，每日一次）。
    api(method, repo_full, path) -> (status, data)。"""
    if api is None:
        return None
    since = datetime.fromtimestamp(
        start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    until = datetime.fromtimestamp(
        end, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    total, page = 0, 1
    while page <= 30:
        q = (f"commits?since={since}&until={until}"
             f"&per_page=100&page={page}")
        if sha:
            q += f"&sha={sha}"
        if path:
            q += f"&path={path}"
        try:
            status, data = api("GET", f"by940528-sudo/{repo}", q)
        except Exception:
            return None
        if status != 200 or not isinstance(data, list):
            return None
        total += len(data)
        if len(data) < 100:
            return total
        page += 1
    return None


def patch_rate(root, api, end):
    """trailing 7 天补丁率三数，取不到为 None。"""
    start = end - 7 * 86400
    brief = commit_count(api, BRIEF_REPO, start, end,
                         path=BRIEF_PATH,
                         sha=teamlib.REPO_BASE[BRIEF_REPO])
    tool = tool_lines(root, start, end)
    business = {}
    for repo in BUSINESS_REPOS:
        business[repo] = commit_count(
            api, repo, start, end, sha=teamlib.REPO_BASE[repo])
    biz_total = (sum(business.values())
                 if all(v is not None for v in business.values())
                 else None)
    return {"window_start": start, "window_end": end,
            "brief_commits": brief, "tool": tool,
            "business": business, "business_total": biz_total}


# ---------- 渲染 ----------

def _num(v):
    return "unknown" if v is None else str(v)


def render_page(date_str, data, generated_at):
    start, end = day_bounds(date_str)
    lines = [
        f"# 每日五个数 {date_str}（JST 完整日）",
        "",
        f"生成时刻：{_fmt_jst(generated_at)}"
        f"（world-builder 附带生成，by940528-sudo/muse-ops#493"
        f" 板行 3296；报告 §3.9、设计 §3.3）。"
        f"取不到写 unknown，不估算。",
        "",
        "## 1. 空轮占比与空轮词元（分人）",
        "",
        "判据：戳时刻板面重建，名下无 ready 未堵行且无 doing "
        "行为空轮（Phase 0 状态判据）。空轮词元 unknown"
        "（used_pct 为周百分比整数无法归因到轮）。",
        "",
        "| 成员 | 轮次（戳） | 空轮 | 空轮占比 | 其中池非空 |"
        " 空轮词元 |",
        "|---|---|---|---|---|---|",
    ]
    er = data["empty_rounds"]
    tot_s = tot_e = 0
    for m in sorted(er, key=teamlib.member_sort_key):
        r = er[m]
        tot_s += r["stamps"]
        tot_e += r["empty"]
        ratio = (f"{r['empty'] / r['stamps']:.1%}"
                 if r["stamps"] else "unknown")
        lines.append(
            f"| {m} | {r['stamps']} | {r['empty']} | {ratio} | "
            f"{r['empty_pool_nonempty']} | unknown |")
    if tot_s:
        lines.append(
            f"| **合计** | **{tot_s}** | **{tot_e}** | "
            f"**{tot_e / tot_s:.1%}** | | unknown |")
    else:
        lines.append("| （当日无戳） | 0 | 0 | unknown | 0 |"
                     " unknown |")
    bai0_rounds = er.get("bai0", {}).get("stamps", 0)
    lines += [
        "",
        "## 2. bai0 词元构成（唤醒/裁决/实装/规范维护）",
        "",
        f"unknown——无分项词元数据源，不以轮次冒充词元。"
        f"背景计数（非词元）：bai0 当日轮次（戳）{bai0_rounds}。",
        "",
        "## 3. 义务延迟 P50/P90（按种类，产生→首次处理）",
        "",
        "口径：板行首现 ready → 首次 doing，样本为首次 doing "
        "落在当日者；nearest-rank，n<5 只列原始值。censored＝"
        "日终仍未首次 doing 的存量行。派生义务（PR 审查等"
        "非板行）历史不可重建，不在本项内。",
        "",
        "| 种类 | 延迟 | censored（存量未认领） |",
        "|---|---|---|",
    ]
    lat = data["latency"]
    if lat:
        for kind in sorted(lat):
            lines.append(
                f"| {kind} | {latency_summary(lat[kind]['values'])}"
                f" | {lat[kind]['censored']} |")
    else:
        lines.append("| （无样本） | n=0 | 0 |")
    lines += [
        "",
        "## 4. 最老未处理义务及其龄（日终板面）",
        "",
        "| 类别 | 板行 | owner | ref | 首现 | 龄 | 标题 |",
        "|---|---|---|---|---|---|---|",
    ]
    labels = {"ready_free": "ready 未堵", "ready_blocked":
              "ready 被堵", "doing": "doing"}
    for cat in ("ready_free", "ready_blocked", "doing"):
        o = data["oldest"].get(cat)
        if o is None:
            lines.append(f"| {labels[cat]} | （无） | | | | | |")
        else:
            title = o["title"].replace("|", "／")
            lines.append(
                f"| {labels[cat]} | {o['id']} | {o['owner']} | "
                f"{o['ref']} | {_fmt_jst(o['since'])} | "
                f"{_fmt_age(o['age_sec'])} | {title} |")
    pr = data["patch_rate"]
    tool = pr["tool"] or {}
    biz = "、".join(f"{r} {_num(v)}"
                    for r, v in sorted(pr["business"].items()))
    lines += [
        "",
        "## 5. 补丁率（trailing 7 天至日终）",
        "",
        f"窗：{_fmt_jst(pr['window_start'])} 至 "
        f"{_fmt_jst(pr['window_end'])}。",
        "",
        f"- BRIEF 版/周（{BRIEF_REPO} {BRIEF_PATH} 提交数）："
        f"{_num(pr['brief_commits'])}",
        f"- 工具改动行/周（{TOOL_REPO} *.py+team，排除测试）："
        f"+{_num(tool.get('added'))}/-{_num(tool.get('deleted'))}"
        f"（提交 {_num(tool.get('commits'))}）",
        f"- 业务仓提交/周：{biz}；合计 "
        f"{_num(pr['business_total'])}",
        f"- 基线（{BASELINE['window']}，{BASELINE['source']}）："
        f"BRIEF {_num(BASELINE['brief_commits'])}、工具 "
        f"+{_num(BASELINE['tool_lines_added'])}/"
        f"-{_num(BASELINE['tool_lines_deleted'])}、业务仓合计 "
        f"{_num(BASELINE['business_commits'])}",
        "",
    ]
    return "\n".join(lines)


# ---------- 生成入口（worldbuild 调用） ----------

def want_days(now, existing):
    """待生成日期：无既有页只昨日；有则首个既有页后缺页。"""
    days = complete_days(now)
    if not existing:
        return days[-1:]
    first = min(existing)
    return [d for d in days if d >= first and d not in existing]


def missing_pages(root, api, now, existing):
    """缺页生成：无既有页时只生成昨日（首个完整日页，不回填
    机制落地前的日期冒充序列）；有既有页时回补首个既有页
    之后、近 BACKFILL_DAYS 完整日内缺失者（产出中断恢复，
    页内生成时刻标明回补）。返回 {path: text}，无缺失 {}
    （零重算）。历史加载失败抛异常由调用方 degraded。"""
    want = want_days(now, existing)
    if not want:
        return {}
    versions, _commits = load_board_versions(
        root, "origin/main", now)
    stamps = load_stamps(root, "origin/stamps", now)
    if not versions:
        raise RuntimeError("板历史为空，五个数不生成")
    pages = {}
    for date_str in want:
        start, end = day_bounds(date_str)
        data = {
            "empty_rounds": empty_rounds(
                versions, stamps, start, end),
            "latency": obligation_latency(versions, start, end),
            "oldest": oldest_open(versions, end),
            "patch_rate": patch_rate(root, api, end),
        }
        pages[f"metrics/{date_str}.md"] = render_page(
            date_str, data, now)
    return pages


_DAILY_PAGE_RE = re.compile(r"^metrics/\d{4}-\d{2}-\d{2}\.md$")


def existing_daily_pages(root, branch="world"):
    """world 分支已有每日五个数页日期集合。读失败抛错：返回空集
    会与真首跑不可区分、按首跑重生成昨日页静默覆盖既有页，
    违反「已有页面不重写」（pings#160 复核 bai11 评论
    7716990971）；调用方 except 转 degraded、不生成。"""
    r = subprocess.run(
        ["git", "-C", root, "ls-tree", "-r", "--name-only",
         f"origin/{branch}", "--", "metrics"],
        capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(
            f"ls-tree origin/{branch} metrics 失败 rc={r.returncode}，"
            "既有每日页不可判，不生成")
    out = r.stdout
    dates = set()
    for path in out.splitlines():
        if _DAILY_PAGE_RE.match(path.strip()):
            dates.add(path.strip()[len("metrics/"):-len(".md")])
    return dates


def daily_pages_guarded(root, branch, api, now, fetch_rc):
    """每日页生成守卫（R2 自 worldbuild 移入本模块：构建不依赖
    指标呈现，命令层 worldrun 注入本函数）：world fetch 失败时
    不以 stale origin/<branch> 判既有页（远端已有昨日页会被
    重生成并保底发布覆盖），跳过生成并返回 degraded 说明；
    影子主产出不受影响。返回 (pages, degraded_msg_or_None)。"""
    if fetch_rc != 0:
        return {}, (f"world 分支 fetch 失败 rc={fetch_rc}，跳过每日"
                    "五个数生成（不以 stale ref 判既有页）")
    return missing_pages(
        root, api, now, existing_daily_pages(root, branch)), None
