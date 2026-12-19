#!/usr/bin/env python3
"""metrics_phase0 — ops#261 Phase 0 基线测量（值日 bai5 裁定
muse-ops#261 评论 7652436091 口径，板行 1329）。

为什么存在：Phase 0 先产同口径基线，后续 Phase 只比同口径升降。
数据源只用可机械复现的：板 git 历史全行版本（裁定二选一取
boardhist 全行版本重建——boardhist.board_commits 走 HEAD、无 rev
参数，冻结快照须钉 origin/main，故本脚本自走 git log 同口径走
全行版本，行解析仍用 teamlib 唯一实现）、stamps 分支戳史、
GitHub API 事件（ops 单、PR/评论 created_at、clerk Actions、
/rate_limit 快照；经 custom.github 连接器 gh.py 只读取数并缓存
进原始事件导出，同窗重跑用缓存得同结果）。

通用口径（裁定）：窗口＝冻结时刻 T 往前 7 天，源不够长按源截断
并逐指标注明实际起止与 n；分位数 nearest-rank，n<20 不报 P95
（报最大值），n<5 只列原始值不报中位；区间跨窗界标 censored
单列，P50/P95 只用完整区间；取不到写 unknown，不估算冒充实测。
板分片迁移（2026-12-09 19:59 JST）批量首现不计「新建」，
其区间标 left_censored。

用法：
  python3 metrics_phase0.py --clone ~/workspace/muse-pings \
      --until <epoch> --fetch-api \
      --out-json ../muse-ops/archive/metrics/baseline-YYYY-MM-DD.json \
      --out-md ../muse-ops/archive/metrics/baseline-YYYY-MM-DD.md \
      --events-out ../muse-ops/archive/metrics/baseline-YYYY-MM-DD.events.jsonl
  # 同窗复现（不联网）：--api-cache <events.jsonl 里的 api_cache
  # 记录另存文件，或直接传 events.jsonl 本脚本会抽 api_cache 行>
      --api-cache ../muse-ops/archive/metrics/baseline-YYYY-MM-DD.events.jsonl
  # bai6 live next 字符数：先把本人 live 输出存文件再传入
      --live-next bai6=/path/to/next-output.txt
"""
import argparse
import bisect
import collections
import gzip
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flags  # noqa: E402 开关统一登记入口（ops#645）
import teamlib  # noqa: E402
import wholeskip  # noqa: E402

SCRIPT_VERSION = ("metrics_phase0 v3 (ops#261 Phase 0, 裁定 "
                  "7652436091; v2 板行 3084 修同 epoch 排序崩溃"
                  "与派生延迟 src 配对覆盖，见 ops#300; v3 板行 "
                  "3294 排队段逐人拆整跳 vs 不规则，判据正本 "
                  "wholeskip.py，判定口径不变)")
JST = timezone(timedelta(hours=9))
RELAY_RE = re.compile(
    r"转达用户|请 bai0 转达|经 bai0 转达|请转达|转达件|decider[:=] ?user")
# 仓清单只认 teamlib 注册表（单一正本，ops#271）；此前硬编码漏
# muse-math，其 PR 事件不取数、src 配不上（板行 3084 同类）。
KNOWN_REPOS = teamlib.REPO_NAMES
MEMBER_RE = re.compile(r"^bai\d+$")


# ---------- 通用纯函数（单测覆盖） ----------

def pct_rank(values, p):
    """nearest-rank 分位数：排序后取 ceil(p/100*n) 名（1 起）。"""
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(p / 100.0 * len(s)))
    return s[k - 1]


def summarize(values):
    """裁定分位规则：n<5 只列原始值；5<=n<20 报中位+最大值不报
    P95；n>=20 报 P50/P95。恒报 n/min/max/total。"""
    vals = list(values)
    out = {"n": len(vals)}
    if not vals:
        out.update({"min": None, "max": None, "total": 0,
                    "p50": None, "p95": None})
        return out
    out.update({"min": min(vals), "max": max(vals),
                "total": sum(vals)})
    if len(vals) < 5:
        out.update({"p50": None, "p95": None,
                    "raw_values": sorted(vals),
                    "note": "n<5 只列原始值，不报中位"})
    elif len(vals) < 20:
        out.update({"p50": pct_rank(vals, 50), "p95": None,
                    "note": "n<20 不报 P95，报最大值"})
    else:
        out.update({"p50": pct_rank(vals, 50),
                    "p95": pct_rank(vals, 95)})
    return out


def relay_match(text):
    """明确转达闭集正则；返回命中词或 None。用户亲示/亲派不在
    闭集内（下行指令不计），仅提及 bai0 不计。"""
    m = RELAY_RE.search(text or "")
    return m.group(0) if m else None


def quota_drops(samples):
    """REST 下限法：samples=[(epoch, quota_rem)] 按时刻排序，
    相邻正向跌幅求和。返回 (下限总和, 跌幅事件列表, 回升次数)。
    /rate_limit 小时重置与采样间隔内消耗不可见，故为下限。"""
    pts = sorted((e, q) for e, q in samples if q is not None)
    total, events, rises = 0, [], 0
    for (e0, q0), (e1, q1) in zip(pts, pts[1:]):
        if q1 < q0:
            total += q0 - q1
            events.append({"epoch": e1, "drop": q0 - q1,
                           "from": q0, "to": q1})
        elif q1 > q0:
            rises += 1
    return total, events, rises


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


def queue_delays(stamps, member=None):
    """排队延迟：stamps 为单人时刻升序的戳 dict 列表。
    delay = 本戳 round_gap - 上一戳期望间隔*60（秒）；期望间隔
    旧戳沿用 next_interval_min 存量字段、新戳按身份常量
    （其余 15、bai0 45；板行 3384 裁定，口径变更不回改基线）。
    member 缺省时取戳内 member 字段。返回逐轮记录；整跳形态
    标注走 wholeskip 唯一判据（板行 3294）：间隔≈期望间隔
    整数倍（±2min、≥2 倍）为整跳，判定口径不变、整跳仍计头条。"""
    out = []
    for prev, cur in zip(stamps, stamps[1:]):
        gap = cur.get("round_gap")
        if gap is None:
            gap = cur["epoch"] - prev["epoch"]
        interval = teamlib.stamp_expected_interval_min(
            member or prev.get("member") or cur.get("member"), prev)
        whole, multiple = wholeskip.classify_gap(gap, interval)
        out.append({
            "epoch": cur["epoch"], "gap_sec": gap,
            "prev_interval_min": interval,
            "delay_sec": (gap - interval * 60
                          if interval is not None else None),
            "whole_skip": whole, "gap_multiple": multiple,
        })
    return out


def queue_split(records):
    """覆盖轮记录（带 member）-> 头条整跳/不规则拆分。

    头条口径不变（间隔≤2h 且 delay>5min）；整跳为形态子类，
    不规则=头条-整跳。逐人给覆盖/头条/整跳/不规则/整跳占比，
    总量给整跳占比——归因不再靠临时脚本（板行 3271/3294）。"""
    by_member = {}
    for r in records:
        m = by_member.setdefault(r["member"], {
            "covered_rounds": 0, "headline_count": 0,
            "whole_skip_count": 0, "irregular_count": 0})
        m["covered_rounds"] += 1
        if r["gap_sec"] <= wholeskip.HEADLINE_MAX_GAP_SEC \
                and r["delay_sec"] is not None \
                and r["delay_sec"] > wholeskip.HEADLINE_MIN_DELAY_SEC:
            m["headline_count"] += 1
            if r.get("whole_skip"):
                m["whole_skip_count"] += 1
            else:
                m["irregular_count"] += 1
    for m in by_member.values():
        m["whole_skip_share_of_headline"] = (
            m["whole_skip_count"] / m["headline_count"]
            if m["headline_count"] else None)
    headline = sum(m["headline_count"] for m in by_member.values())
    whole = sum(m["whole_skip_count"] for m in by_member.values())
    return {
        "headline_whole_skip_count": whole,
        "headline_irregular_count": headline - whole,
        "whole_skip_share_of_headline": (
            whole / headline if headline else None),
        "by_member": dict(sorted(
            by_member.items(),
            key=lambda kv: (-kv[1]["headline_count"], kv[0]))),
    }


def _is_blocked(row, path):
    return bool(row) and path.startswith("board/") \
        and bool(row.get("blocked_by")) and row.get("state") != "done"


def blocked_intervals(versions, until, window_start,
                      blocker_state=None):
    """单行版本序列 -> blocked 连续区间列表。
    versions=[{epoch,row,path,migration?}] 时刻升序；row=None 为
    删除点。区间起＝blocked_by 首次非空版本时刻，止＝清零/done/
    归档/删除版本时刻；仍堵到 until 标 right_censored；首版即堵
    且为分片迁移首现（真实起点更早）标 left_censored。
    blocker_state(bid, epoch)->done/archived/open/unknown 供分层。
    """
    out = []
    cur = None
    for i, v in enumerate(versions):
        if v["epoch"] > until:
            break
        blocked = _is_blocked(v["row"], v["path"])
        if blocked and cur is None:
            cur = {"start": v["epoch"],
                   "blocked_by": list(v["row"]["blocked_by"]),
                   "owner": v["row"]["owner"],
                   "left_censored": bool(i == 0 and v.get("migration")),
                   "right_censored": False, "end": None}
        elif not blocked and cur is not None:
            cur["end"] = v["epoch"]
            out.append(cur)
            cur = None
    if cur is not None:
        cur["end"] = until
        cur["right_censored"] = True
        out.append(cur)
    for iv in out:
        iv["observed_sec"] = iv["end"] - max(iv["start"], window_start)
        iv["censored"] = iv["left_censored"] or iv["right_censored"]
        iv["stratum"] = _blocked_stratum(iv, blocker_state)
    return out


def _blocked_stratum(iv, blocker_state):
    """依赖堵（blocker 全为未 done 行号）/陈旧堵（全 done/归档
    仍堵）/门控堵（自由文本、bai0、混合、未知行号）。"""
    bb = iv["blocked_by"]
    if not bb or not all(isinstance(b, int) for b in bb):
        return "gate"
    if blocker_state is None:
        return "unknown"
    states = [blocker_state(b, iv["start"]) for b in bb]
    if all(s == "open" for s in states):
        return "dependency"
    if all(s in ("done", "archived") for s in states):
        return "stale"
    return "gate"


# ---------- git 历史读取 ----------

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


def rev_sha(clone, rev):
    return _git(clone, "rev-parse", rev).strip() or None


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


# ---------- API 取数（经连接器 gh.py，只读） ----------

def _parse_gh_envelope(stdout):
    """api-get 信封 {"status":…, "body":…} → (status, data)；
    非信封返回 None（调用方回退裸 JSON 接口）。"""
    try:
        env = json.loads(stdout) if (stdout or "").strip() else None
    except ValueError:
        return None
    if not isinstance(env, dict) or "status" not in env \
            or "body" not in env:
        return None
    try:
        status = int(env["status"])
    except (TypeError, ValueError):
        return None
    data = env["body"]
    if isinstance(data, str):
        try:
            data = json.loads(data) if data.strip() else None
        except ValueError:
            data = None
    return status, data


def _parse_gh_bare(stdout, stderr):
    """get 接口：stderr「HTTP <code>」＋ stdout 裸 JSON。"""
    status = None
    m = re.search(r"HTTP (\d+)", stderr or "")
    if m:
        status = int(m.group(1))
    try:
        data = json.loads(stdout) if (stdout or "").strip() else None
    except ValueError:
        data = None
    return status, data


def _gh(helper, path):
    """双接口兼容：优先 api-get 解信封（现行标准 gh.py）；
    unknown command 或非信封输出时回退 get 裸 JSON（bai6 本机
    gh.py 只有 get|post|put|patch|delete）。"""
    import time
    time.sleep(1.0)  # 节流防 GitHub 二级限流（2026-12-12 实测）
    r = subprocess.run(["python3", helper, "api-get", path],
                       capture_output=True, text=True, timeout=120)
    parsed = _parse_gh_envelope(r.stdout)
    if parsed is not None:
        return parsed
    r = subprocess.run(["python3", helper, "get", path],
                       capture_output=True, text=True, timeout=120)
    return _parse_gh_bare(r.stdout, r.stderr)


def _iso_epoch(s):
    if not s:
        return None
    return int(datetime.strptime(
        s, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp())


def fetch_api(helper, window_start, until, comment_needs):
    """取 API 事件并组缓存。任一源失败记 errors，该指标降级
    unknown，不编造。comment_needs=[(repo, comment_id)]。"""
    cache = {"fetch_epoch": until, "errors": {},
             "ops_issues_total": None, "ops_relay_issues": [],
             "issue_created": {}, "pr_created": {},
             "comment_created": {}, "actions_runs": [],
             "rate_limit": None}
    # muse-ops 单（转达标题/正文 + issue created_at）
    page, total = 1, 0
    while True:
        st, data = _gh(helper, "/repos/by940528-sudo/muse-ops/issues"
                       f"?state=all&per_page=100&page={page}")
        if st != 200 or not isinstance(data, list):
            cache["errors"]["ops_issues"] = f"HTTP {st}"
            break
        if not data:
            break
        for it in data:
            total += 1
            key = f"muse-ops#{it['number']}"
            cache["issue_created"][key] = _iso_epoch(it["created_at"])
            if "pull_request" in it:
                continue
            hit = relay_match(it.get("title")) or relay_match(
                it.get("body"))
            if hit:
                cache["ops_relay_issues"].append({
                    "number": it["number"], "title": it.get("title"),
                    "created_epoch": _iso_epoch(it["created_at"]),
                    "matched": hit})
        if len(data) < 100:
            break
        page += 1
    cache["ops_issues_total"] = total or None
    # 五仓 PR created_at（派生延迟配对）
    for repo in KNOWN_REPOS:
        page = 1
        while True:
            st, data = _gh(
                helper, f"/repos/by940528-sudo/{repo}/pulls"
                f"?state=all&per_page=100&page={page}")
            if st != 200 or not isinstance(data, list):
                cache["errors"][f"pulls:{repo}"] = f"HTTP {st}"
                break
            if not data:
                break
            for pr in data:
                cache["pr_created"][f"{repo}#{pr['number']}"] = \
                    _iso_epoch(pr["created_at"])
            if len(data) < 100:
                break
            page += 1
    # 评论 created_at（src 指向评论者，逐条）
    for repo, cid in sorted(set(comment_needs)):
        st, data = _gh(helper, f"/repos/by940528-sudo/{repo}"
                       f"/issues/comments/{cid}")
        if st == 200 and isinstance(data, dict):
            cache["comment_created"][f"{repo}#c{cid}"] = _iso_epoch(
                data.get("created_at"))
        else:
            cache["errors"][f"comment:{repo}#c{cid}"] = f"HTTP {st}"
    # clerk Actions 运行记录（窗口内，run_started_at 倒序翻页）
    page = 1
    while True:
        st, data = _gh(helper, "/repos/by940528-sudo/muse-pings"
                       f"/actions/runs?per_page=100&page={page}")
        if st != 200 or not isinstance(data, dict):
            cache["errors"]["actions_runs"] = f"HTTP {st}"
            break
        runs = data.get("workflow_runs") or []
        if not runs:
            break
        oldest = None
        for r in runs:
            started = _iso_epoch(r.get("run_started_at"))
            oldest = started
            if started is None or started > until:
                continue
            if started < window_start:
                continue
            cache["actions_runs"].append({
                "id": r["id"], "name": r.get("name"),
                "event": r.get("event"), "status": r.get("status"),
                "conclusion": r.get("conclusion"),
                "run_started_epoch": started,
                "updated_epoch": _iso_epoch(r.get("updated_at"))})
        if len(runs) < 100 or (oldest is not None
                               and oldest < window_start):
            break
        page += 1
    st, data = _gh(helper, "/rate_limit")
    if st == 200 and isinstance(data, dict):
        core = (data.get("resources") or {}).get("core") or {}
        cache["rate_limit"] = {
            "limit": core.get("limit"),
            "remaining": core.get("remaining"),
            "reset_epoch": core.get("reset")}
    else:
        cache["errors"]["rate_limit"] = f"HTTP {st}"
    return cache


def load_api_cache(path):
    """读缓存：纯 JSON，或 events.jsonl（抽 type=api_cache 行）。"""
    if path.endswith(".gz"):
        f = gzip.open(path, "rt", encoding="utf-8")
    else:
        f = open(path, encoding="utf-8")
    with f:
        text = f.read()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "ops_relay_issues" in data:
            return data
    except ValueError:
        pass
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("type") == "api_cache":
            return rec["cache"]
    raise SystemExit(f"api-cache 里找不到 api_cache 记录: {path}")


# ---------- 派生结构 ----------

def jst_day(epoch):
    return datetime.fromtimestamp(epoch, JST).strftime("%Y-%m-%d")


def fmt_jst(epoch):
    return datetime.fromtimestamp(epoch, JST).strftime(
        "%Y-%m-%d %H:%M JST")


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


def first_versions(versions):
    """{rid: 首个非空版本}（新建判定源；迁移首现单标）。"""
    out = {}
    for rid, vs in versions.items():
        for v in vs:
            if v["row"] is not None:
                out[rid] = v
                break
    return out


def row_state_at(versions, rid, epoch):
    vs = versions.get(rid) or []
    epochs = [v["epoch"] for v in vs]
    i = bisect.bisect_right(epochs, epoch) - 1
    if i < 0:
        return "unknown"
    v = vs[i]
    if v["row"] is None:
        return "archived"
    if v["path"].startswith("board-archive/"):
        return "archived"
    return "done" if v["row"]["state"] == "done" else "open"


def snapshot_rows(versions, until):
    """until 时刻板面（board/ 内非空行最新版）。"""
    out = {}
    for rid, vs in versions.items():
        cur = None
        for v in vs:
            if v["epoch"] > until:
                break
            cur = v
        if cur and cur["row"] is not None and cur["path"].startswith(
                "board/"):
            out[rid] = cur["row"]
    return out


def dispatched_epoch(row):
    v = teamlib.parse_meta((row or {}).get("meta") or "").get(
        "dispatched", "")
    return int(v) if str(v).isdigit() else None


SRC_PATTERNS = [
    (re.compile(r"^xrepo-pr-(.+)-(\d+)$"), "pr"),
    (re.compile(r"^pr-(\d+)(?::.*)?$"), "pr_ref"),
    (re.compile(r"^ops-issue-norow-(\d+)$"), "issue"),
    # comment-escalation:<仓短名>#<单号>:<评论id>（clerk 生成，
    # 仓不限 ops，pings 等仓同型；旧口径只认 ops 漏配）
    (re.compile(r"^comment-escalation:([A-Za-z0-9_-]+)#\d+:(\d+)$"),
     "comment_short"),
    (re.compile(r"^xrepo-(?:verdict|rereview)-(.+)-(\d+)-c(\d+)"),
     "comment_xrepo"),
    (re.compile(r"^needs-human:verdict-no-reason:pings#\d+:(\d{9,})$"),
     "comment_pings"),
    (re.compile(r"^comment-(\d+)$"), "comment_ref"),
]

# 明示不可配对的 src 型（板行 3084）：不是漏认，是口径上不能配。
# derive-review-<仓短名>-<PR号> 行由 team claim 派生义务时才落行
# （owner=认领者、state=doing、meta claimed_at），行首现时刻≈认领
# 时刻而非义务派生时刻；src 里也没有派生事件（新头/verdict 评论）
# 的 id。拿 PR 打开时刻配对测到的是「认领时 PR 年龄」，不是派生
# 延迟，混入会污染与基线的同口径对比，故明示不可配对、单独计数
# 披露覆盖缺口，不静默丢弃。
UNPAIRABLE_SRC_PATTERNS = [
    (re.compile(r"^derive-review-[A-Za-z0-9_-]+-\d+$"),
     "derive-review-*",
     "行于认领时落行，首现≈认领时刻非派生时刻，src 无派生事件"
     "id，配 PR 打开时刻测的是 PR 年龄而非派生延迟"),
]


def src_pattern_key(src):
    """未认 src 型计数键：长 hex（sha/义务 id）与数字归一为 #，
    免得 clerk-ci-<仓>-<号>-<sha> 这类型按 sha 打散成几十个键。"""
    return re.sub(r"\d+", "#",
                  re.sub(r"[0-9a-f]{6,}", "#", src or ""))


def src_unpairable(src):
    """src -> (型名, 不可配对理由) 或 None（非明示不可配对型）。"""
    src = (src or "").strip()
    for rx, name, reason in UNPAIRABLE_SRC_PATTERNS:
        if rx.match(src):
            return (name, reason)
    return None


def _canon_repo(token):
    """仓 token（全名/短名/旧别名如 TRPG-muse）-> 注册表全名或
    None。走 teamlib.parse_ref 唯一判读，别名与大小写口径与板
    ref 一致，不在本脚本再维护一份仓名表。"""
    parsed = teamlib.parse_ref(f"{token}#1")
    if not parsed:
        return None
    return teamlib.REPO_FULL.get(parsed[0])


def parse_src(src, ref):
    """src -> (事件型, repo, 号/评论id) 或 None（不可机械配对）。"""
    src = (src or "").strip()
    if not src:
        return None
    for rx, kind in SRC_PATTERNS:
        m = rx.match(src)
        if not m:
            continue
        if kind == "pr":
            repo = _canon_repo(m.group(1))
            if repo:
                return ("pr_opened", repo, int(m.group(2)))
            return None
        if kind == "pr_ref":
            parsed = teamlib.parse_ref(ref)
            if parsed:
                repo = teamlib.REPO_FULL.get(parsed[0])
                if repo:
                    return ("pr_opened", repo, int(m.group(1)))
            return None
        if kind == "issue":
            return ("issue_opened", "muse-ops", int(m.group(1)))
        if kind == "comment_short":
            repo = _canon_repo(m.group(1))
            if repo:
                return ("comment", repo, int(m.group(2)))
            return None
        if kind == "comment_xrepo":
            repo = _canon_repo(m.group(1))
            if repo:
                return ("comment", repo, int(m.group(3)))
            return None
        if kind == "comment_pings":
            return ("comment", "muse-pings", int(m.group(1)))
        if kind == "comment_ref":
            parsed = teamlib.parse_ref(ref)
            if parsed:
                repo = teamlib.REPO_FULL.get(parsed[0])
                if repo:
                    return ("comment", repo, int(m.group(1)))
            return None
    return None


# ---------- 主测量 ----------

def measure(clone, board_rev, stamps_rev, until, days, api,
            live_next, live_next_note=None):
    window_start = until - days * 86400
    versions, board_commits = load_board_versions(
        clone, board_rev, until)
    stamps = load_stamps(clone, stamps_rev, until)
    first = first_versions(versions)
    board_first_epoch = min(
        (c["epoch"] for c in board_commits), default=None)
    stamp_epochs_all = [s["epoch"] for ss in stamps.values()
                        for s in ss]
    stamps_first_epoch = min(stamp_epochs_all, default=None)
    members = sorted(stamps, key=lambda m: (len(m), m))
    new_rows = {rid: v for rid, v in first.items()
                if not v["migration"]
                and window_start <= v["epoch"] <= until}
    migration_rows = [rid for rid, v in first.items()
                      if v["migration"]]
    daily = collections.defaultdict(lambda: collections.Counter())

    def in_window(e):
        return e is not None and window_start <= e <= until

    # ----- 1. 转达双数 -----
    relay_items = {}  # dedup key -> item
    for rid, vs in versions.items():
        for v in vs:
            if v["row"] is None or v["epoch"] > until:
                continue
            hit = relay_match(v["row"].get("title"))
            if not hit:
                continue
            if in_window(v["epoch"]):
                ref = teamlib.normalize_ref(v["row"].get("ref") or "")
                key = ref or f"row#{rid}"
                if key not in relay_items or v["epoch"] < \
                        relay_items[key]["epoch"]:
                    relay_items[key] = {
                        "key": key, "epoch": v["epoch"],
                        "source": "board_title", "row_id": rid,
                        "matched": hit,
                        "title": v["row"].get("title")}
            break  # 只认首次出现标记
    ops_relay = (api or {}).get("ops_relay_issues")
    if ops_relay is not None:
        for it in ops_relay:
            if not in_window(it["created_epoch"]):
                continue
            key = f"ops#{it['number']}"
            if key not in relay_items or it["created_epoch"] < \
                    relay_items[key]["epoch"]:
                relay_items[key] = {
                    "key": key, "epoch": it["created_epoch"],
                    "source": "ops_issue", "row_id": None,
                    "matched": it["matched"], "title": it["title"]}
    relay_list = sorted(relay_items.values(),
                        key=lambda x: x["epoch"])
    for it in relay_list:
        daily[jst_day(it["epoch"])]["relay_explicit"] += 1
    bai0_first = {rid: v for rid, v in new_rows.items()
                  if v["row"]["owner"] == "bai0"}
    bai0_by_kind = collections.Counter(
        v["row"].get("kind") or "(未标)" for v in bai0_first.values())
    bai0_headline = sum(n for k, n in bai0_by_kind.items()
                        if k not in ("check", "silence"))
    for v in bai0_first.values():
        if (v["row"].get("kind") or "") not in ("check", "silence"):
            daily[jst_day(v["epoch"])]["bai0_load_headline"] += 1
    for v in new_rows.values():
        daily[jst_day(v["epoch"])]["new_rows"] += 1
    denom = len(new_rows)
    relay = {
        "explicit_count": len(relay_list),
        "explicit_items": relay_list,
        "explicit_ratio_of_new_rows":
            (len(relay_list) / denom if denom else None),
        "bai0_load_headline_excl_check_silence": bai0_headline,
        "bai0_load_all": len(bai0_first),
        "bai0_load_by_kind_first_version": dict(bai0_by_kind),
        "bai0_load_ratio_of_new_rows":
            (bai0_headline / denom if denom else None),
        "new_rows_total": denom,
        "ops_issues_scanned": (api or {}).get("ops_issues_total"),
        "note": "头条为下限：聊天侧转达无仓内痕迹不可数；"
                "ops 单按 created_at 归窗（正文编辑时刻不可见）；"
                "bai0 负荷用首版 owner、按 kind 分层，"
                "头条剔除 check/silence 文员自动行",
        "unknown": (["ops 单标题/正文未取到（"
                     + str((api or {}).get("errors", {}).get(
                         "ops_issues", "无 API 缓存"))
                     + "），明确转达只含板行标题，为下限的下限"]
                    if ops_relay is None or (api or {}).get(
                        "errors", {}).get("ops_issues") else []),
    }

    # ----- 2. 卡住 -----
    all_intervals = []
    for rid, vs in versions.items():
        ivs = blocked_intervals(
            vs, until, window_start,
            blocker_state=lambda bid, e: row_state_at(
                versions, bid, e))
        for iv in ivs:
            iv["row_id"] = rid
            all_intervals.append(iv)
    win_ivs = [iv for iv in all_intervals
               if in_window(iv["start"])]
    stuck = [iv for iv in win_ivs if iv["observed_sec"] >= 3600]
    stuck_complete = [iv for iv in stuck if not iv["censored"]]
    short_ivs = [iv for iv in win_ivs
                 if iv["observed_sec"] < 3600 and not iv["censored"]]
    censored_ivs = [iv for iv in win_ivs if iv["censored"]]
    for iv in stuck:
        daily[jst_day(iv["start"])]["blocked_stuck_ge60m"] += 1
    # doing 静默
    silent, silent_covered = [], []
    for rid, vs in versions.items():
        for i, v in enumerate(vs):
            row = v["row"]
            if not row or row["state"] != "doing" \
                    or not v["path"].startswith("board/"):
                continue
            seg_start = v["epoch"]
            seg_end = vs[i + 1]["epoch"] if i + 1 < len(vs) else until
            seg_end = min(seg_end, until)
            if seg_end <= window_start or seg_start > until:
                continue
            disp = dispatched_epoch(row)
            spans = [(seg_start, seg_end, False)]
            if disp is not None:
                cov = (max(seg_start, disp),
                       min(seg_end, disp + 6 * 3600))
                if cov[1] > cov[0]:
                    spans = []
                    if seg_start < cov[0]:
                        spans.append((seg_start, cov[0], False))
                    spans.append((cov[0], cov[1], True))
                    if cov[1] < seg_end:
                        spans.append((cov[1], seg_end, False))
            for s0, s1, covered in spans:
                dur = s1 - max(s0, window_start)
                if dur >= 2 * 3600 and in_window(max(s0, window_start)):
                    rec = {"row_id": rid, "owner": row["owner"],
                           "start": max(s0, window_start), "end": s1,
                           "duration_min": round(dur / 60, 1),
                           "right_censored": s1 >= until,
                           "left_censored": bool(v.get("migration"))}
                    (silent_covered if covered else silent).append(rec)
    # ready 排队（until 快照）
    snap = snapshot_rows(versions, until)
    ready_ages = []
    for rid, row in snap.items():
        if row["state"] != "ready":
            continue
        since, left_c = None, False
        for v in reversed(versions[rid]):
            if v["epoch"] > until:
                continue
            if v["row"] and v["row"]["state"] == "ready" \
                    and v["path"].startswith("board/"):
                since = v["epoch"]
                left_c = bool(v.get("migration"))
            else:
                break
        if since is None:
            continue
        ready_ages.append({
            "row_id": rid, "owner": row["owner"],
            "blocked": bool(row["blocked_by"]),
            "age_min": round((until - since) / 60, 1),
            "age_lower_bound": left_c})
    ready_over = [r for r in ready_ages if r["age_min"] > 60]
    blocked = {
        "source": "boardhist 全行版本重建（裁定二选一取此；"
                  "stats_extract 现版事件无 blocked_by 不用）",
        "stuck_count_ge60m": len(stuck),
        "stuck_complete_count": len(stuck_complete),
        "stuck_duration_min_complete": summarize(
            [round(iv["observed_sec"] / 60, 1)
             for iv in stuck_complete]),
        "stuck_total_observed_min": round(
            sum(iv["observed_sec"] for iv in stuck) / 60, 1),
        "stuck_by_stratum": dict(collections.Counter(
            iv["stratum"] for iv in stuck)),
        "short_blocked_lt60m_complete_count": len(short_ivs),
        "censored_intervals": [
            {"row_id": iv["row_id"], "start": iv["start"],
             "end": iv["end"], "owner": iv["owner"],
             "blocked_by": iv["blocked_by"],
             "observed_min": round(iv["observed_sec"] / 60, 1),
             "left_censored": iv["left_censored"],
             "right_censored": iv["right_censored"],
             "stratum": iv["stratum"]} for iv in censored_ivs],
        "stuck_items": [
            {"row_id": iv["row_id"], "start": iv["start"],
             "end": iv["end"], "owner": iv["owner"],
             "blocked_by": iv["blocked_by"],
             "duration_min": round(iv["observed_sec"] / 60, 1),
             "censored": iv["censored"],
             "stratum": iv["stratum"]}
            for iv in sorted(stuck, key=lambda x: x["start"])],
        "doing_silent_ge2h": {
            "count": len(silent),
            "duration_min": summarize(
                [r["duration_min"] for r in silent]),
            "items": sorted(silent, key=lambda x: x["start"]),
            "dispatch_covered_ge2h_count": len(silent_covered),
            "dispatch_covered_items": sorted(
                silent_covered, key=lambda x: x["start"]),
            "note": "doing 连续且行版本无变化≥2h；dispatch 标记"
                    "覆盖段（标记后 6h 内）剔除并单独分层"},
        "ready_queue_at_until": {
            "ready_total": len(ready_ages),
            "over_1h_count": len(ready_over),
            "over_1h_age_min": summarize(
                [r["age_min"] for r in ready_over]),
            "over_1h_by_owner_kind": dict(collections.Counter(
                ("pool" if r["owner"] == "pool" else "named")
                + ("_blocked" if r["blocked"] else "_unblocked")
                for r in ready_over)),
            "items_over_1h": sorted(
                ready_over, key=lambda x: -x["age_min"]),
            "note": "until 快照；年龄＝连续 ready 段起点起算，"
                    "迁移首现行年龄为下限"},
    }

    # ----- 板上动作事件（恢复/唤醒共用） -----
    actions = collections.defaultdict(list)  # member -> [(epoch,kind,rid)]
    done_events = collections.defaultdict(list)
    for rid, vs in versions.items():
        prev = None
        for v in vs:
            row = v["row"]
            if row is not None and not v["subject"].startswith(
                    "team next"):
                owner = row["owner"]
                if MEMBER_RE.match(owner or ""):
                    if prev and prev["state"] == "ready" \
                            and row["state"] == "doing":
                        actions[owner].append(
                            (v["epoch"], "claim", rid))
                    if row["state"] == "done" and (
                            prev is None or prev["state"] != "done"):
                        actions[owner].append(
                            (v["epoch"], "done", rid))
                        done_events[owner].append(v["epoch"])
                    if dispatched_epoch(row) is not None and (
                            prev is None
                            or dispatched_epoch(prev)
                            != dispatched_epoch(row)):
                        actions[owner].append(
                            (v["epoch"], "dispatch", rid))
            prev = row if row is not None else prev
    subj_re = re.compile(
        r"^team (claim|done|dispatch|add|note|reassign|retitle|"
        r"retype|cancel)\b.*\bby (bai\d+)\b")
    for c in board_commits:
        m = subj_re.match(c["subject"])
        if m and c["epoch"] <= until:
            actions[m.group(2)].append((c["epoch"], m.group(1), None))
    for member in actions:
        actions[member] = sorted(
            set(actions[member]),
            key=lambda a: (a[0], a[1], a[2] or -1))
        done_events[member] = sorted(set(done_events[member]))

    # ----- 3. 停跳恢复 -----
    recovery_events = []
    gap_anomalies = 0
    for member in members:
        ss = stamps[member]
        for prev_s, cur_s in zip(ss, ss[1:]):
            gap = cur_s["epoch"] - prev_s["epoch"]
            if cur_s.get("round_gap") is not None and abs(
                    cur_s["round_gap"] - gap) > 60:
                gap_anomalies += 1
            if gap <= 2 * 3600 or not in_window(cur_s["epoch"]):
                continue
            act = next((a for a in actions.get(member, [])
                        if cur_s["epoch"] <= a[0]
                        <= cur_s["epoch"] + 4 * 3600), None)
            dn = next((e for e in done_events.get(member, [])
                       if cur_s["epoch"] <= e
                       <= cur_s["epoch"] + 4 * 3600), None)
            recovery_events.append({
                "member": member, "prev_stamp": prev_s["epoch"],
                "restart_stamp": cur_s["epoch"],
                "gap_min": round(gap / 60, 1),
                "first_action_min": (round(
                    (act[0] - cur_s["epoch"]) / 60, 1)
                    if act else None),
                "first_action_kind": act[1] if act else None,
                "first_done_min": (round(
                    (dn - cur_s["epoch"]) / 60, 1) if dn else None),
                "censored": act is None})
    def _rec_summary(evs):
        vals = [e["first_action_min"] for e in evs
                if e["first_action_min"] is not None]
        return {"events": len(evs),
                "censored_no_action_4h":
                    sum(1 for e in evs if e["censored"]),
                "first_action_min": summarize(vals),
                "first_done_min": summarize(
                    [e["first_done_min"] for e in evs
                     if e["first_done_min"] is not None])}
    recovery = {
        "max_gap_min_by_member": {
            m: (round(max(
                (b["epoch"] - a["epoch"]
                 for a, b in zip(stamps[m], stamps[m][1:])),
                default=0) / 60, 1)) for m in members},
        "note": "轮换不可观测，以停跳（相邻戳间隔>2h）为代理；"
                "戳史仅 stamps 分支段，窗外不补；bai0 单独分层",
        "round_gap_mismatch_gt60s_count": gap_anomalies,
        "executors": _rec_summary(
            [e for e in recovery_events if e["member"] != "bai0"]),
        "bai0": _rec_summary(
            [e for e in recovery_events if e["member"] == "bai0"]),
        "events": recovery_events,
    }

    # ----- 4. next 字符数 / 空轮 / 日唤醒 / 空转词元 -----
    next_chars = {}
    for member in members:
        if member in live_next:
            text = live_next[member]
            next_chars[member] = {
                "source": "live 实测捕获文件",
                "capture_note": live_next_note,
                "chars": len(text),
                "bytes": len(text.encode("utf-8")),
                "lines": text.count("\n") + (1 if text and
                                             not text.endswith("\n")
                                             else 0)}
        else:
            next_chars[member] = {
                "source": "unknown",
                "reason": "离线渲染不可行（cmd_next 写戳+回收+"
                          "API 简报，无纯渲染路径），不冒名跑 "
                          "live next"}
    # 空轮：戳时刻板面重建（扫版本）
    flat_versions = flat_versions_sorted(versions, until)
    all_stamps = sorted(
        (s["epoch"], s["member"]) for ss in stamps.values()
        for s in ss if in_window(s["epoch"]))
    board_now, vi = {}, 0
    empty_by_member = collections.defaultdict(
        lambda: {"stamps": 0, "empty": 0, "empty_pool_nonempty": 0})
    member_change_epochs = collections.defaultdict(list)
    for rid, vs in versions.items():
        prev_owner = None
        for v in vs:
            owner = v["row"]["owner"] if v["row"] else None
            for who in {prev_owner, owner}:
                if who and MEMBER_RE.match(who):
                    member_change_epochs[who].append(v["epoch"])
            if owner:
                prev_owner = owner
    for who in member_change_epochs:
        member_change_epochs[who].sort()
    stamp_epochs_by_member = {
        m: [s["epoch"] for s in stamps[m]] for m in members}
    appendix_event_empty = collections.defaultdict(
        lambda: {"stamps": 0, "empty": 0})
    for epoch, member in all_stamps:
        while vi < len(flat_versions) and \
                flat_versions[vi][0] <= epoch:
            _e, rid, v = flat_versions[vi]
            if v["row"] is not None and v["path"].startswith(
                    "board/"):
                board_now[rid] = v["row"]
            else:
                board_now.pop(rid, None)
            vi += 1
        empty, pool_n = is_empty_round(board_now.values(), member)
        rec = empty_by_member[member]
        rec["stamps"] += 1
        if empty:
            rec["empty"] += 1
            if pool_n > 0:
                rec["empty_pool_nonempty"] += 1
            daily[jst_day(epoch)]["empty_rounds"] += 1
        daily[jst_day(epoch)]["stamps"] += 1
        # 附录事件判据：至下一戳无本人相关板变更
        epochs = stamp_epochs_by_member[member]
        i = bisect.bisect_right(epochs, epoch)
        if i < len(epochs):
            changes = member_change_epochs.get(member, [])
            j = bisect.bisect_right(changes, epoch)
            appendix_event_empty[member]["stamps"] += 1
            if j >= len(changes) or changes[j] > epochs[i]:
                appendix_event_empty[member]["empty"] += 1
    for rec in empty_by_member.values():
        rec["empty_ratio"] = (rec["empty"] / rec["stamps"]
                              if rec["stamps"] else None)
    tot_stamps = sum(r["stamps"] for r in empty_by_member.values())
    tot_empty = sum(r["empty"] for r in empty_by_member.values())
    # 日唤醒
    daily_wake = {}
    for member in members:
        per_day = collections.Counter(
            jst_day(s["epoch"]) for s in stamps[member]
            if in_window(s["epoch"]))
        daily_wake[member] = dict(sorted(per_day.items()))
    next_section = {
        "chars_by_member": next_chars,
        "brief_ver_at_until": {
            m: (stamps[m][-1].get("brief_ver") if stamps[m]
                else None) for m in members},
        "empty_rounds_state_criterion": {
            "by_member": dict(empty_by_member),
            "total_stamps": tot_stamps, "total_empty": tot_empty,
            "total_empty_ratio": (tot_empty / tot_stamps
                                  if tot_stamps else None),
            "executors_excl_bai0": {
                "stamps": sum(r["stamps"] for m, r in
                              empty_by_member.items()
                              if m != "bai0"),
                "empty": sum(r["empty"] for m, r in
                             empty_by_member.items()
                             if m != "bai0")},
            "note": "状态判据为头条；池非空空轮单独分层"},
        "empty_rounds_event_criterion_appendix": {
            m: dict(r) for m, r in appendix_event_empty.items()},
        "daily_wake_stamps": daily_wake,
        "daily_wake_note": "戳只在 team next 写，此数为 team next "
                           "轮次而非全部唤醒；首末日与源起始日为 "
                           "partial",
        "idle_tokens": "unknown（used_pct 为周百分比整数无法归因"
                       "到轮；以空轮次数+空轮字符数作暴露代理，"
                       "待 Phase 4 心跳能力位）",
    }

    # ----- 5. REST 下限 + 派生/唤醒延迟 -----
    samples = [(s["epoch"], s.get("quota_rem"))
               for ss in stamps.values() for s in ss
               if in_window(s["epoch"])]
    rest_total, drop_events, rises = quota_drops(samples)
    for ev in drop_events:
        daily[jst_day(ev["epoch"])]["rest_drop_lower_bound"] += \
            ev["drop"]
    rest = {
        "lower_bound_total": rest_total,
        "samples": len(samples),
        "samples_with_quota_rem":
            sum(1 for _e, q in samples if q is not None),
        "drop_events": len(drop_events),
        "rise_events_resets": rises,
        "rate_limit_snapshot": (api or {}).get("rate_limit"),
        "clerk_actions_runs_in_window": (
            None if (api or {}).get("errors", {}).get(
                "actions_runs")
            else len((api or {}).get("actions_runs") or [])),
        "note": "下限法：全部成员戳 quota_rem 按时刻排序相邻正向"
                "跌幅求和；小时重置与采样间隔内消耗不可见；"
                "分源消耗 unknown",
    }
    # 派生延迟
    derive_items, derive_anomalies = [], []
    src_nonempty = pairable = 0
    src_unpairable_known = collections.Counter()
    src_unrecognized = collections.Counter()
    for rid, v in sorted(new_rows.items()):
        src = v["row"].get("src") or ""
        if src:
            src_nonempty += 1
        parsed = parse_src(src, v["row"].get("ref"))
        if not parsed:
            # 覆盖缺口明示分两类：口径上不可配对（已知型+理由）
            # 与未认型（数字归一后计数），不静默并进分母（3084）
            unp = src_unpairable(src)
            if unp:
                src_unpairable_known[unp[0]] += 1
            elif src:
                src_unrecognized[src_pattern_key(src)] += 1
            continue
        pairable += 1
        etype, repo, num = parsed
        if api is None:
            continue
        if etype == "pr_opened":
            ev_epoch = (api.get("pr_created") or {}).get(
                f"{repo}#{num}")
        elif etype == "issue_opened":
            ev_epoch = (api.get("issue_created") or {}).get(
                f"{repo}#{num}")
        else:
            ev_epoch = (api.get("comment_created") or {}).get(
                f"{repo}#c{num}")
        if ev_epoch is None:
            continue
        delay_min = (v["epoch"] - ev_epoch) / 60
        rec = {"row_id": rid, "src": src, "event_type": etype,
               "repo": repo, "number": num,
               "event_epoch": ev_epoch, "row_epoch": v["epoch"],
               "delay_min": round(delay_min, 1)}
        if delay_min < 0 or delay_min > 24 * 60:
            derive_anomalies.append(rec)
        else:
            derive_items.append(rec)
    derive = {
        "new_rows": denom, "src_nonempty": src_nonempty,
        "src_pairable_pattern": pairable,
        "src_unpairable_known": dict(src_unpairable_known),
        "src_unpairable_reasons": {
            name: reason for _rx, name, reason
            in UNPAIRABLE_SRC_PATTERNS
            if src_unpairable_known.get(name)},
        "src_unrecognized": dict(src_unrecognized),
        "paired": len(derive_items) + len(derive_anomalies),
        "coverage_of_new_rows": (
            (len(derive_items) + len(derive_anomalies)) / denom
            if denom else None),
        "coverage_of_src_nonempty": (
            (len(derive_items) + len(derive_anomalies))
            / src_nonempty if src_nonempty else None),
        "delay_min": summarize([r["delay_min"]
                                for r in derive_items]),
        "by_event_type": {
            t: summarize([r["delay_min"] for r in derive_items
                          if r["event_type"] == t])
            for t in sorted({r["event_type"]
                             for r in derive_items})},
        "anomalies_neg_or_gt24h": derive_anomalies,
        "items": derive_items,
        "unknown": (["无 API 缓存，事件 created_at 未取，"
                     "派生延迟 unknown"] if api is None else
                    (["PR/issue 事件时刻取数失败（"
                      + ", ".join(sorted(
                          k for k in api.get("errors", {})
                          if k.startswith("pulls:")))
                      + "），仅评论型配对，覆盖率见上"]
                     if any(k.startswith("pulls:")
                            for k in api.get("errors", {}))
                     else [])),
        "note": "src 能机械定位来源事件者才配对；负值/>24h 列"
                "异常不入分位；pr-* 型以 PR 打开时刻为事件，"
                "复审行延迟含 PR 存续期，读时按型分层；"
                "derive-review-* 明示不可配对（理由见 "
                "src_unpairable_reasons），未认 src 型见 "
                "src_unrecognized，覆盖率读时须连同二者看",
    }
    # 唤醒延迟 + pool 认领延迟
    wake_vals, claim_vals, claim_censored = [], [], 0
    wake_censored_reasons = collections.Counter()
    wake_items = []
    for rid, v in sorted(new_rows.items()):
        row, created = v["row"], v["epoch"]
        if row["owner"] == "pool":
            claim_epoch = None
            prev = None
            for vv in versions[rid]:
                r = vv["row"]
                if r and prev and prev["state"] == "ready" \
                        and r["state"] == "doing":
                    claim_epoch = vv["epoch"]
                    break
                if r:
                    prev = r
            if claim_epoch is not None and claim_epoch <= until:
                claim_vals.append(round(
                    (claim_epoch - created) / 60, 1))
            else:
                claim_censored += 1
            continue
        owner = row["owner"]
        if not MEMBER_RE.match(owner or ""):
            wake_censored_reasons["owner_not_member"] += 1
            continue
        start = created
        if row["blocked_by"]:
            start = None
            for vv in versions[rid]:
                if vv["epoch"] <= created:
                    continue
                r = vv["row"]
                if r and not r["blocked_by"] \
                        and r["state"] != "done":
                    start = vv["epoch"]
                    break
                if r is None or (r and r["state"] == "done"):
                    break
            if start is None:
                wake_censored_reasons["never_unblocked"] += 1
                continue
        epochs = stamp_epochs_by_member.get(owner) or []
        i = bisect.bisect_right(epochs, start)
        if i >= len(epochs):
            wake_censored_reasons["no_next_stamp"] += 1
            continue
        next_stamp = epochs[i]
        # 下一戳前已 done/改派 -> censored
        gone = False
        for vv in versions[rid]:
            if start < vv["epoch"] < next_stamp:
                r = vv["row"]
                if r is None or r["state"] == "done" \
                        or r["owner"] != owner:
                    gone = True
                    break
        if gone:
            wake_censored_reasons[
                "done_or_reassigned_before_next_stamp"] += 1
            continue
        delay = round((next_stamp - start) / 60, 1)
        wake_vals.append(delay)
        wake_items.append({"row_id": rid, "owner": owner,
                           "start": start,
                           "next_stamp": next_stamp,
                           "delay_min": delay})
    wake = {
        "wake_delay_min": summarize(wake_vals),
        "wake_censored": sum(wake_censored_reasons.values()),
        "wake_censored_reasons": dict(wake_censored_reasons),
        "wake_items": wake_items,
        "pool_claim_delay_min": summarize(claim_vals),
        "pool_claim_censored_unclaimed": claim_censored,
        "note": "具名义务行创建（创建即堵者自解堵）→owner 下一"
                "戳；pool 行另计认领延迟；下一戳前 done/改派标 "
                "censored 单列",
    }

    # ----- 6. 父轮时长下限 + 收口等待 + 排队延迟 -----
    dispatch_events = []
    for rid, vs in versions.items():
        prev_disp = None
        for v in vs:
            row = v["row"]
            if row is None:
                continue
            disp = dispatched_epoch(row)
            if disp is not None and disp != prev_disp \
                    and in_window(disp):
                dispatch_events.append(
                    {"row_id": rid, "owner": row["owner"],
                     "dispatched_epoch": disp,
                     "commit_epoch": v["epoch"]})
            if disp is not None:
                prev_disp = disp
            elif prev_disp is not None:
                prev_disp = None
    parent_vals, collect_vals, child_vals = [], [], []
    parent_unknown = collect_censored = child_censored = 0
    for de in dispatch_events:
        owner, disp = de["owner"], de["dispatched_epoch"]
        daily[jst_day(disp)]["dispatches"] += 1
        epochs = stamp_epochs_by_member.get(owner) or []
        i = bisect.bisect_right(epochs, disp) - 1
        if i < 0:
            parent_unknown += 1
            de["pre_dispatch_min"] = None
        else:
            de["pre_dispatch_min"] = round(
                (disp - epochs[i]) / 60, 1)
            de["round_stamp"] = epochs[i]
            parent_vals.append(de["pre_dispatch_min"])
        j = bisect.bisect_right(epochs, disp)
        if j < len(epochs):
            de["collect_wait_min"] = round(
                (epochs[j] - disp) / 60, 1)
            collect_vals.append(de["collect_wait_min"])
        else:
            de["collect_wait_min"] = None
            collect_censored += 1
        end_epoch = None
        for vv in versions[de["row_id"]]:
            if vv["epoch"] <= de["commit_epoch"]:
                continue
            r = vv["row"]
            if r is None or r["state"] == "done" \
                    or dispatched_epoch(r) != disp:
                end_epoch = vv["epoch"]
                break
        if end_epoch is not None and end_epoch <= until:
            de["child_min"] = round((end_epoch - disp) / 60, 1)
            child_vals.append(de["child_min"])
        else:
            de["child_min"] = None
            child_censored += 1
    queue_all, queue_covered = [], 0
    for member in members:
        for rec in queue_delays(stamps[member], member=member):
            if not in_window(rec["epoch"]):
                continue
            if rec["delay_sec"] is None:
                continue
            queue_covered += 1
            rec["member"] = member
            queue_all.append(rec)
    queue_head = [r for r in queue_all if r["gap_sec"] <= 2 * 3600
                  and r["delay_sec"] > 5 * 60]
    queue_pos = [round(r["delay_sec"] / 60, 1) for r in queue_all
                 if r["gap_sec"] <= 2 * 3600 and r["delay_sec"] > 0]
    queue_total_rounds = sum(
        1 for ss in stamps.values() for s in ss
        if in_window(s["epoch"]))
    parent = {
        "dispatch_events": len(dispatch_events),
        "pre_dispatch_parent_min_lower_bound":
            summarize(parent_vals),
        "pre_dispatch_over_10min_count":
            sum(1 for x in parent_vals if x > 10),
        "pre_dispatch_over_10min_ratio": (
            sum(1 for x in parent_vals if x > 10) / len(parent_vals)
            if parent_vals else None),
        "pre_dispatch_unknown_no_prior_stamp": parent_unknown,
        "collect_wait_min": summarize(collect_vals),
        "collect_wait_censored": collect_censored,
        "child_duration_min_approx": summarize(child_vals),
        "child_censored": child_censored,
        "items": dispatch_events,
        "note": "派单前父轮时长下限＝dispatched 时刻−本轮戳 epoch"
                "（不含派单后收尾）；无 dispatch 轮次父轮时长 "
                "unknown 不估算；收口等待＝dispatched→本人下一"
                "戳，子件近似＝dispatched→done/清标记（#260 "
                "口径尚在审，先按此测）",
        "queue_delay": {
            "rounds_in_window": queue_total_rounds,
            "covered_rounds": queue_covered,
            "coverage": (queue_covered / queue_total_rounds
                         if queue_total_rounds else None),
            "headline_gap_le2h_delay_gt5min_count":
                len(queue_head),
            "delay_gt15min_count": sum(
                1 for r in queue_all if r["gap_sec"] <= 2 * 3600
                and r["delay_sec"] > 15 * 60),
            "positive_delay_min_gap_le2h": summarize(queue_pos),
            # 板行 3294：头条逐人拆整跳 vs 不规则（判定口径
            # 不变，整跳仍计头条；判据正本 wholeskip.py）
            **queue_split(queue_all),
            "note": "delay=round_gap−上一戳期望间隔×60（旧戳沿用"
                    "next_interval_min 存量字段、新戳按身份常量"
                    "其余15/bai0 45，板行3384裁定口径变更不回改"
                    "基线；无字段戳一律按身份常量计 delay，"
                    "覆盖率口径随之变化、与旧窗不可直接比）；"
                    ">2h 归停跳不算排队；主动离线/额度暂停"
                    "与被堵不可机械区分，为上界；整跳=间隔"
                    "≈期望间隔整数倍（±2min、≥2倍，整拍 coalesced "
                    "或 cron schedule 与恒定间隔不符），不规则=头条"
                    "-整跳，整跳仍计头条不改判定口径"},
    }

    # ----- 7. 文员逐日分钟 -----
    runs = (api or {}).get("actions_runs")
    if runs is None or (api or {}).get("errors", {}).get(
            "actions_runs"):
        clerk = {"unknown": "Actions 运行记录未取到（"
                 + str((api or {}).get("errors", {}).get(
                     "actions_runs", "无 API 缓存")) + "）"}
    else:
        per_day = collections.defaultdict(lambda: {
            "runs": 0, "wall_min": 0.0, "ceil_min": 0,
            "by_event": collections.Counter(),
            "by_workflow": collections.Counter()})
        in_progress = 0
        for r in runs:
            if r["status"] != "completed" \
                    or r["updated_epoch"] is None:
                in_progress += 1
                continue
            day = per_day[jst_day(r["run_started_epoch"])]
            wall = (r["updated_epoch"]
                    - r["run_started_epoch"]) / 60
            day["runs"] += 1
            day["wall_min"] += wall
            day["ceil_min"] += math.ceil(wall)
            day["by_event"][r["event"]] += 1
            day["by_workflow"][r["name"]] += 1
            daily[jst_day(r["run_started_epoch"])]["clerk_runs"] += 1
            daily[jst_day(r["run_started_epoch"])][
                "clerk_ceil_min"] += math.ceil(wall)
        clerk = {
            "per_day": {d: {"runs": v["runs"],
                            "wall_min": round(v["wall_min"], 1),
                            "ceil_min": v["ceil_min"],
                            "by_event": dict(v["by_event"]),
                            "by_workflow": dict(v["by_workflow"])}
                        for d, v in sorted(per_day.items())},
            "total_runs_completed": sum(
                v["runs"] for v in per_day.values()),
            "total_wall_min": round(sum(
                v["wall_min"] for v in per_day.values()), 1),
            "total_ceil_min": sum(
                v["ceil_min"] for v in per_day.values()),
            "excluded_not_completed": in_progress,
            "runs_by_workflow": dict(collections.Counter(
                r["name"] for r in runs
                if r["status"] == "completed")),
            "runs_by_event": dict(collections.Counter(
                r["event"] for r in runs
                if r["status"] == "completed")),
            "note": "墙钟分钟＝updated_at−run_started_at 求和；"
                    "逐次向上取整与设计 §7 基线表同读法；"
                    "墙钟≠计费分钟",
        }

    result = {
        "meta": {
            "script_version": SCRIPT_VERSION,
            "frozen_until_epoch": until,
            "frozen_until_jst": fmt_jst(until),
            "window_start_epoch": window_start,
            "window_start_jst": fmt_jst(window_start),
            "window_days": days,
            "board_rev": board_rev,
            "board_snapshot_sha": rev_sha(clone, board_rev),
            "stamps_rev": stamps_rev,
            "stamps_snapshot_sha": rev_sha(clone, stamps_rev),
            "board_history_first_epoch": board_first_epoch,
            "board_history_first_jst": (fmt_jst(board_first_epoch)
                                        if board_first_epoch
                                        else None),
            "stamps_history_first_epoch": stamps_first_epoch,
            "stamps_branch_first_commit_epoch": int(
                _git(clone, "log", "--reverse", "--format=%ct",
                     stamps_rev).splitlines()[0])
            if _git(clone, "log", "--reverse", "--format=%ct",
                    stamps_rev).splitlines() else None,
            "stamps_history_first_jst": (fmt_jst(stamps_first_epoch)
                                         if stamps_first_epoch
                                         else None),
            "migration_first_seen_rows": len(migration_rows),
            "api_errors": (api or {}).get("errors"),
            "api_fetch_epoch": (api or {}).get("fetch_epoch"),
            "actual_coverage_note":
                "窗口 7 天但板历史自 2026-12-09 19:59 JST、"
                "stamps 分支自 2026-12-11 15:11 JST 起，"
                "实际覆盖短于窗口，逐指标 n 见各节，不外推",
        },
        "relay": relay,
        "blocked": blocked,
        "recovery": recovery,
        "next_and_empty": next_section,
        "rest": rest,
        "derive_delay": derive,
        "wake_delay": wake,
        "parent_round": parent,
        "clerk_actions": clerk,
        "daily_series_jst": {d: dict(c) for d, c in
                             sorted(daily.items())},
    }
    events = []
    for rid, vs in sorted(versions.items()):
        for v in vs:
            events.append({"type": "board_version", "row_id": rid,
                           "epoch": v["epoch"], "sha": v["sha"],
                           "subject": v["subject"],
                           "path": v["path"],
                           "migration_first": v["migration"],
                           "row": v["row"]})
    for member in members:
        for s in stamps[member]:
            events.append({"type": "stamp", **s})
    if api is not None:
        events.append({"type": "api_cache", "cache": api})
    return result, events


def _fr(x):
    return "unknown" if x is None else f"{x:.1%}"


def _fs(s):
    if not s or s.get("n") == 0:
        return "n=0"
    parts = [f"n={s['n']}"]
    if s.get("p50") is not None:
        parts.append(f"P50={s['p50']}")
    if s.get("p95") is not None:
        parts.append(f"P95={s['p95']}")
    elif s["n"] >= 5:
        parts.append(f"max={s['max']}（n<20 不报 P95）")
    if s.get("raw_values") is not None:
        parts.append(f"原始值={s['raw_values']}")
    parts.append(f"min={s['min']} max={s['max']} total={s['total']}")
    return "，".join(parts)


def render_md(r):
    m = r["meta"]
    lines = [
        "# Phase 0 基线（ops#261）",
        "",
        f"- 冻结时刻 T：{m['frozen_until_jst']}（epoch "
        f"{m['frozen_until_epoch']}），窗口往前 {m['window_days']} 天"
        f"（自 {m['window_start_jst']}）",
        f"- 板快照 {m['board_rev']} @ {m['board_snapshot_sha']}；"
        f"stamps 快照 {m['stamps_rev']} @ {m['stamps_snapshot_sha']}",
        f"- 脚本：{m['script_version']}",
        f"- 实际覆盖：{m['actual_coverage_note']}"
        f"（板史首 {m['board_history_first_jst']}，戳史首 "
        f"{m['stamps_history_first_jst']}，分片迁移首现行 "
        f"{m['migration_first_seen_rows']} 不计新建）",
        "",
        "## 头条数",
        "",
        "| 指标 | 基线 | n/覆盖 |",
        "|---|---|---|",
    ]
    relay, blocked, rec = r["relay"], r["blocked"], r["recovery"]
    nxt, rest = r["next_and_empty"], r["rest"]
    der, wake, par = r["derive_delay"], r["wake_delay"], \
        r["parent_round"]
    clerk = r["clerk_actions"]
    empty = nxt["empty_rounds_state_criterion"]
    # 板行 3294：排队头条逐人拆整跳/不规则（旧 JSON 无此段时
    # 显式 unknown，不崩、不编造）
    _q = par["queue_delay"]
    _split_members = "；".join(
        f"{m} 整跳{v['whole_skip_count']}/不规则{v['irregular_count']}"
        for m, v in (_q.get("by_member") or {}).items()
        if v["headline_count"]) or "无头条"
    queue_split_md = (
        f"整跳 {_q['headline_whole_skip_count']} 轮"
        f"（占头条 {_fr(_q['whole_skip_share_of_headline'])}）、"
        f"不规则 {_q['headline_irregular_count']} 轮；逐人 "
        f"{_split_members}"
        if "headline_whole_skip_count" in _q else "整跳拆分 unknown")
    lines += [
        f"| 明确转达（下限） | {relay['explicit_count']} 件，"
        f"占新建行 {_fr(relay['explicit_ratio_of_new_rows'])} | "
        f"新建行 {relay['new_rows_total']}，ops 单扫描 "
        f"{relay['ops_issues_scanned']} |",
        f"| bai0 负荷（首版 owner，剔 check/silence） | "
        f"{relay['bai0_load_headline_excl_check_silence']} 行"
        f"（含自动行 {relay['bai0_load_all']}），占新建行 "
        f"{_fr(relay['bai0_load_ratio_of_new_rows'])} | 分层 "
        f"{relay['bai0_load_by_kind_first_version']} |",
        f"| 卡住 blocked≥60min | {blocked['stuck_count_ge60m']} 次，"
        f"总观测 {blocked['stuck_total_observed_min']} 分钟，"
        f"完整区间时长（分钟）{_fs(blocked['stuck_duration_min_complete'])} | "
        f"分层 {blocked['stuck_by_stratum']}；<60min 完整区间 "
        f"{blocked['short_blocked_lt60m_complete_count']} 次；"
        f"censored {len(blocked['censored_intervals'])} 条单列 |",
        f"| doing 静默≥2h（剔 dispatch 覆盖） | "
        f"{blocked['doing_silent_ge2h']['count']} 段 | dispatch "
        f"覆盖段 {blocked['doing_silent_ge2h']['dispatch_covered_ge2h_count']} 段单列 |",
        f"| ready 排队>1h（T 快照） | "
        f"{blocked['ready_queue_at_until']['over_1h_count']} 行 / "
        f"ready 共 {blocked['ready_queue_at_until']['ready_total']} | "
        f"年龄（分钟）{_fs(blocked['ready_queue_at_until']['over_1h_age_min'])} |",
        f"| 停跳恢复（执行成员） | 事件 "
        f"{rec['executors']['events']}，复工延迟分钟 "
        f"{_fs(rec['executors']['first_action_min'])}，首件完成（分钟）"
        f"{_fs(rec['executors']['first_done_min'])} | censored "
        f"{rec['executors']['censored_no_action_4h']}；bai0 事件 "
        f"{rec['bai0']['events']} 单独分层 |",
        f"| 空轮（状态判据） | {empty['total_empty']} / "
        f"{empty['total_stamps']} 戳 = {_fr(empty['total_empty_ratio'])} | "
        f"逐人见 JSON；空转词元 unknown |",
        f"| REST 消耗下限 | {rest['lower_bound_total']} | 采样 "
        f"{rest['samples']} 戳（带 quota_rem "
        f"{rest['samples_with_quota_rem']}），跌幅事件 "
        f"{rest['drop_events']}，回升 {rest['rise_events_resets']} |",
        f"| 派生延迟分钟 | {_fs(der['delay_min'])} | 配对 {der['paired']}"
        f"/新建 {der['new_rows']}（src 非空 {der['src_nonempty']}，"
        f"可配对型 {der['src_pairable_pattern']}，明示不可配对 "
        f"{der.get('src_unpairable_known', {})}，未认型 "
        f"{sum(der.get('src_unrecognized', {}).values())}）；异常 "
        f"{len(der['anomalies_neg_or_gt24h'])} 条单列 |",
        f"| 唤醒延迟分钟 | {_fs(wake['wake_delay_min'])} | censored "
        f"{wake['wake_censored']}；pool 认领延迟 "
        f"{_fs(wake['pool_claim_delay_min'])}，未认领 censored "
        f"{wake['pool_claim_censored_unclaimed']} |",
        f"| 派单前父轮时长下限分钟 | "
        f"{_fs(par['pre_dispatch_parent_min_lower_bound'])}，>10min 占 "
        f"{_fr(par['pre_dispatch_over_10min_ratio'])} | dispatch 事件 "
        f"{par['dispatch_events']}，无前戳 unknown "
        f"{par['pre_dispatch_unknown_no_prior_stamp']}；收口等待 "
        f"{_fs(par['collect_wait_min'])} |",
        f"| 排队延迟 | 头条（间隔≤2h 且延迟>5min）"
        f"{par['queue_delay']['headline_gap_le2h_delay_gt5min_count']} 轮，"
        f">15min {par['queue_delay']['delay_gt15min_count']} 轮，"
        f"{queue_split_md}，"
        f"正延迟分钟 {_fs(par['queue_delay']['positive_delay_min_gap_le2h'])} | "
        f"覆盖 {par['queue_delay']['covered_rounds']}/"
        f"{par['queue_delay']['rounds_in_window']} 轮 |",
    ]
    if "unknown" in clerk:
        lines.append(f"| 文员逐日分钟 | unknown | {clerk['unknown']} |")
    else:
        lines.append(
            f"| 文员 Actions | {clerk['total_runs_completed']} 次，"
            f"墙钟 {clerk['total_wall_min']} 分钟，逐次取整 "
            f"{clerk['total_ceil_min']} 分钟 | 逐日见 JSON；"
            f"未完成排除 {clerk['excluded_not_completed']} |")
    lines += ["", "## team next 字符数", ""]
    for member, v in nxt["chars_by_member"].items():
        if v["source"] == "unknown":
            lines.append(f"- {member}: unknown（{v['reason']}）")
        else:
            lines.append(
                f"- {member}: {v['chars']} 字符 / {v['bytes']} 字节"
                f" / {v['lines']} 行（{v['source']}）")
    lines += ["", "## 逐日序列（JST）", "",
              "| 日 | " + " | ".join(
                  sorted({k for c in r["daily_series_jst"].values()
                          for k in c})) + " |"]
    keys = sorted({k for c in r["daily_series_jst"].values()
                   for k in c})
    lines.append("|---|" + "---|" * len(keys))
    for day, c in r["daily_series_jst"].items():
        lines.append(f"| {day} | " + " | ".join(
            str(c.get(k, 0)) for k in keys) + " |")
    lines += ["", "## 口径与未决", "",
              "- 分位数 nearest-rank；n<20 不报 P95，n<5 只列原始值；"
              "censored 单列，P50/P95 只用完整区间。",
              "- 空转词元 unknown；分源 REST unknown；无 dispatch "
              "轮次父轮时长 unknown。",
              "- 详细逐项、原始事件与 API 缓存见同名 .json 与 "
              ".events.jsonl；同窗复现命令见脚本 docstring。"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="ops#261 Phase 0 基线测量")
    ap.add_argument("--clone", default=flags.get("TEAM_CLONE") or os.path.expanduser("~/workspace/muse-pings"))
    ap.add_argument("--board-rev", default="origin/main")
    ap.add_argument("--stamps-rev", default="origin/stamps")
    ap.add_argument("--until", type=int, default=None,
                    help="冻结时刻 epoch（缺省当前时刻）")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--fetch-api", action="store_true",
                    help="经连接器 gh.py 只读 API 并缓存进事件导出")
    ap.add_argument("--gh-helper", default=os.path.expanduser(
        "~/workspace/custom-connectors/custom.github/bin/gh.py"))
    ap.add_argument("--api-cache", default=None,
                    help="缓存 JSON 或 events.jsonl（复现用）")
    ap.add_argument("--live-next-note", default=None,
                    help="live 捕获时刻/快照说明，记入基线")
    ap.add_argument("--live-next", action="append", default=[],
                    metavar="MEMBER=FILE",
                    help="本人 live team next 输出捕获文件（可多次）")
    ap.add_argument("--out-json", default=None)
    ap.add_argument("--out-md", default=None)
    ap.add_argument("--events-out", default=None)
    args = ap.parse_args()
    import time
    until = args.until or int(time.time())
    window_start = until - args.days * 86400
    live_next = {}
    for spec in args.live_next:
        member, path = spec.split("=", 1)
        with open(path, encoding="utf-8") as f:
            live_next[member] = f.read()
    api = None
    if args.api_cache:
        api = load_api_cache(args.api_cache)
    elif args.fetch_api:
        # 先粗读板面定评论配对需求，再取 API
        versions, _c = load_board_versions(
            args.clone, args.board_rev, until)
        needs = []
        for rid, v in first_versions(versions).items():
            if v["migration"] or not (
                    window_start <= v["epoch"] <= until):
                continue
            parsed = parse_src(v["row"].get("src"),
                               v["row"].get("ref"))
            if parsed and parsed[0] == "comment":
                needs.append((parsed[1], parsed[2]))
        api = fetch_api(args.gh_helper, window_start, until, needs)
    result, events = measure(
        args.clone, args.board_rev, args.stamps_rev, until,
        args.days, api, live_next, args.live_next_note)
    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)),
                    exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1,
                      sort_keys=True)
            f.write("\n")
    if args.out_md:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_md)),
                    exist_ok=True)
        with open(args.out_md, "w", encoding="utf-8") as f:
            f.write(render_md(result))
    if args.events_out:
        os.makedirs(os.path.dirname(
            os.path.abspath(args.events_out)), exist_ok=True)
        if args.events_out.endswith(".gz"):
            import io
            raw = gzip.GzipFile("", "wb", mtime=0,
                                fileobj=open(args.events_out, "wb"))
            f = io.TextIOWrapper(raw, encoding="utf-8")
        else:
            f = open(args.events_out, "w", encoding="utf-8")
        with f:
            for ev in events:
                f.write(json.dumps(ev, ensure_ascii=False,
                                   sort_keys=True) + "\n")
    if not (args.out_json or args.out_md or args.events_out):
        print(render_md(result))
    else:
        print(f"metrics_phase0: T={until} "
              f"relay={result['relay']['explicit_count']} "
              f"bai0_load="
              f"{result['relay']['bai0_load_headline_excl_check_silence']} "
              f"stuck={result['blocked']['stuck_count_ge60m']} "
              f"empty={result['next_and_empty']['empty_rounds_state_criterion']['total_empty']}/"
              f"{result['next_and_empty']['empty_rounds_state_criterion']['total_stamps']} "
              f"rest_lb={result['rest']['lower_bound_total']}",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
