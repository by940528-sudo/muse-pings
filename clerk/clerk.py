#!/usr/bin/env python3
"""clerk -- 文员 v0 干跑骨架（ops #27 收敛稿 §5 第 1 步）。

只做第 1 步：PR 合入 -> 行 done / 核关闭条件行；单据关闭 -> 行 done；
板视图自动首行。事件与动作分离；事件源与动作分离。

干跑是硬约束（收敛稿 §4，v2 §3.3）：本版只有干跑模式，--live 会被拒绝；
任何路径都不写 board 行文件、不改单据正文、不发评论。只输出带 [clerk]
前缀的日志与评论草稿。
- 幂等：去重键 = ref + 事件类型（评论事件另加评论 id）。去重记录只读，
  干跑不写（见 --dedup-file）；同一运行内重复事件直接跳过。
- 熔断：每小时计划写入上限 MAX_WRITES_PER_HOUR（v0 试行值 20），超了只
  记日志并丢弃超额部分。
- 只做机械事：关闭条件是否为“机械”，只认单据正文里的一行声明
  （`关闭条件：机械` 或 `auto-close: yes`）；没声明的一律走人工核查。
  团队合入 dev 而非默认分支，GitHub 原生 Closes 关键字不生效，故 Closes
  必须由文员处理（v2 §3.2）。
- 防回环：跳过机器人（github-actions[bot]）与 [clerk] 开头的评论。
- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充，ops #27 评论
  7560445706）：`quota_allows_new_work` 与 `auto_assign_eligible` 是纯函数，
  已随该补充先行落地（回放测试 D 组覆盖）；claim 门禁与自动指派的接线
  属后续步骤，不属 v0 干跑范围——v0 不调用它们。

单仓范围（收敛稿 §6）：跨仓令牌未到位，本版只处理 muse-pings 本仓事件。
跨仓接入点见 CrossRepoSource：令牌到位后补接跨仓事件，不返工。

用法（Actions 见 .github/workflows/clerk.yml；本地回放见 clerk/tests/）：
  python3 clerk/clerk.py --event-name pull_request \
      --event-file "$GITHUB_EVENT_PATH" --board-dir board
  python3 clerk/clerk.py --dry-run --event-name issue_comment \
      --event-file fixtures/comment-230.json --board-dir fixtures/board-b \
      --now 1796837700
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta

PREFIX = "[clerk]"
MAX_WRITES_PER_HOUR = 20  # v0 试行值，见收敛稿 §4“每小时写入上限熔断”
REMIND_AFTER_MIN = 30  # 评论有请求、板上无行超过 30 分钟才提醒（收敛稿 §7）
JST = timezone(timedelta(hours=9))

MECH_RE = re.compile(r"关闭条件\s*[:：]\s*机械|auto-close\s*:\s*yes", re.I)
CLOSES_RE = re.compile(r"(?:closes|fixes|resolves)\s+#(\d+)", re.I)
ASK_RE = re.compile(r"/ask\b")
REQUEST_RE = re.compile(r"(请|确认|帮忙|能不能|是否可以|麻烦|求)")


def log(msg):
    print(f"{PREFIX} {msg}", flush=True)


def jst(ts):
    return datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d %H:%M JST")


def noop(text):
    return {"kind": "noop", "text": text, "writes": 0, "draft": None}


# ---------- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充） ----------

QUOTA_PERIOD_DAYS = 7  # 周用量：以戳的 reset_at 为周期末，往前 7 天为周期始
AUTO_ASSIGN_EXCLUDED = frozenset({"main"})  # main 不自动接活，只走点名行


def quota_allows_new_work(used_pct, reset_at, now):
    """软档线函数：已用比例 u 超过已过时间比例 t 的平方根时，不主动接活。

    u = used_pct / 100；t = (now - (reset_at - 7d)) / 7d，夹到 [0, 1]。
    返回 (allowed, u, t, limit)。allowed 为 False 只停接池行新活；
    已接、点名、在办的活不受此限（调用方只在 claim 池行新活前查）。
    """
    period = QUOTA_PERIOD_DAYS * 86400
    t = (now - (reset_at - period)) / period
    t = max(0.0, min(1.0, t))
    u = used_pct / 100.0
    limit = t ** 0.5
    return (u <= limit, u, t, limit)


def auto_assign_eligible(owner, author, prev_owner, stamp_fresh, quota_ok):
    """文员自动指派适格检查：非作者、非上一环、戳新鲜、额度未超、排除 main。"""
    if owner in AUTO_ASSIGN_EXCLUDED:
        return False
    return (owner != author and owner != prev_owner
            and stamp_fresh and quota_ok)


# ---------- 板行读写（与 team 同格式：board/<id>.tsv，表头 + 一行） ----------

def parse_board(text):
    rows = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("id\t") or line.startswith("#"):
            continue
        p = line.split("\t")
        if len(p) < 9:
            p += [""] * (9 - len(p))
        rows.append({"id": int(p[0]), "owner": p[1], "state": p[2],
                     "blocked_by": [x for x in p[3].split(",") if x.strip()],
                     "lease_until": p[4], "gen": p[5], "ref": p[6],
                     "title": p[7], "updated": p[8]})
    return rows


def load_board(board_dir):
    rows = []
    if not os.path.isdir(board_dir):
        return rows
    for name in sorted(os.listdir(board_dir)):
        if not name.endswith(".tsv"):
            continue
        with open(os.path.join(board_dir, name), encoding="utf-8") as f:
            rows.extend(parse_board(f.read()))
    return rows


def board_view(issue_no, rows, note, now):
    """板视图首行草稿：球在谁、等什么、行号、时刻（收敛稿 §2 第 3 条）。"""
    live = [r for r in rows if r["state"] != "done"]
    done = [r for r in rows if r["state"] == "done"]
    if live:
        who, what = live[0]["owner"], f"行 #{live[0]['id']}（{live[0]['state']}）"
    elif done:
        who, what = done[0]["owner"], f"行 #{done[0]['id']} 已 done"
    else:
        who, what = "无人", "板上无行"
    return f"【板视图｜{jst(now)}】球在 {who} · {what} · {note} · 单 #{issue_no}"


# ---------- 事件源（与动作分离；跨仓接入点见 CrossRepoSource） ----------

class CrossRepoSource:
    """跨仓事件源（TRPG-muse / muse-ops 的薄 workflow 转发）。

    接入条件：收敛稿 §6 跨仓令牌存仓 secret（用户本人操作）。令牌未到位
    前本类不启用；启用时只改本类与 workflow 的转发配置，不改 plan()。
    """

    def fetch(self):
        raise NotImplementedError("跨仓事件接入待 §6 令牌到位，v0 只接本仓事件")


def normalize_event(payload, event_name):
    """GitHub webhook 载荷 -> 归一化事件 dict；不处理则返回 None。"""
    repo = (payload.get("repository") or {}).get("name", "muse-pings")
    if event_name == "pull_request":
        pr = payload.get("pull_request") or {}
        if payload.get("action") != "closed" or not pr.get("merged"):
            return None
        return {"type": "pr-merged", "repo": repo, "number": pr.get("number"),
                "author": (pr.get("user") or {}).get("login", "?"),
                "body": pr.get("body") or "",
                "issue_bodies": payload.get("issue_bodies") or {},
                "key": f"pr-{pr.get('number')}:merged"}
    if event_name == "issues":
        issue = payload.get("issue") or {}
        if payload.get("action") != "closed":
            return None
        return {"type": "issue-closed", "repo": repo, "number": issue.get("number"),
                "body": issue.get("body") or "", "key": f"issue-{issue.get('number')}:closed"}
    if event_name == "issue_comment":
        comment = payload.get("comment") or {}
        issue = payload.get("issue") or {}
        if payload.get("action") != "created":
            return None
        author = (comment.get("user") or {}).get("login", "?")
        body = comment.get("body") or ""
        if author == "github-actions[bot]" or body.startswith(PREFIX):
            return None  # 防回环：文员自己的评论不触发
        return {"type": "comment", "repo": repo, "number": issue.get("number"),
                "comment_id": comment.get("id"), "author": author, "body": body,
                "created_at": comment.get("created_at") or "",
                "key": f"comment-{comment.get('id')}"}
    if event_name == "schedule":
        return {"type": "schedule", "repo": repo, "number": None, "key": "schedule"}
    return None


# ---------- 动作规划（纯函数：事件 + 板行快照 -> 计划动作；不写任何东西） ----------

def refs_for(ev):
    n = ev["number"]
    if ev["type"] == "pr-merged":
        return [f"pr-{n}", f"{ev['repo']}-pr-{n}"]
    return [f"issue-{n}", f"{ev['repo']}-issue-{n}"]


def plan(ev, rows, now, seen):
    """返回动作列表，每项 {"kind", "text", "writes", "draft"}。"""
    if ev["key"] in seen:
        return [noop(f"重复事件，已去重（key={ev['key']}）")]
    seen.add(ev["key"])
    t = ev["type"]

    if t == "schedule":
        return [noop("定时扫描 v0 未启用（属第 3 步），本次无动作")]

    if t == "comment":
        if ASK_RE.search(ev["body"]):
            return [noop(f"评论含 /ask，属第 2 步（请求与审查链），v0 不处理（#{ev['number']}）")]
        if not REQUEST_RE.search(ev["body"]):
            return [noop("评论不含请求词，不提醒")]
        mine = [r for r in rows if r["ref"] in refs_for(ev)]
        if mine:
            return [noop(f"评论有请求但板上已有行 #{mine[0]['id']}，不提醒（#{ev['number']}）")]
        try:
            age = (now - datetime.fromisoformat(
                ev["created_at"].replace("Z", "+00:00")).timestamp()) / 60
        except (ValueError, TypeError):
            age = 0
        if age < REMIND_AFTER_MIN:
            return [noop(f"评论有请求但未满 {REMIND_AFTER_MIN} 分钟（{age:.0f} 分钟），暂不提醒")]
        draft = (f"@{ev['author']} 这条评论像是在提请求，但板上还没有对应的行，"
                 f"请求超过 {REMIND_AFTER_MIN} 分钟没落行会被当成沉默。\n"
                 f"请用一行命令重提：`/ask @对象 所求一句 ｜ 默认：若无异议则…… ｜ 期限：4h`，"
                 f"文员会建行并回确认。")
        return [{"kind": "remind",
                 "text": f"提醒一次：评论有请求、板上无行已 {age:.0f} 分钟（#{ev['number']}，评论 {ev['comment_id']}）",
                 "writes": 1, "draft": draft}]

    # pr-merged / issue-closed：行 done +（合入时）核关闭条件行 + 板视图
    matched = [r for r in rows if r["ref"] in refs_for(ev) and r["state"] != "done"]
    done_ids = {id(r) for r in matched}
    projected = [dict(r, state="done") if id(r) in done_ids else r for r in rows]
    actions = []
    for r in matched:
        actions.append({"kind": "row-done",
                        "text": f"行 #{r['id']} 置 done（ref={r['ref']}，owner={r['owner']}）",
                        "writes": 1, "draft": None})
    if t == "pr-merged":
        for no in dict.fromkeys(int(x) for x in CLOSES_RE.findall(ev["body"])):
            body = (ev.get("issue_bodies") or {}).get(str(no), "")
            if body and MECH_RE.search(body):
                actions.append({"kind": "close-issue",
                                "text": f"关单 #{no}（关闭条件：机械，Closes 关键字）",
                                "writes": 1, "draft": None})
                note = f"PR #{ev['number']} 已合入，单已关（机械条件）"
            else:
                acceptor = matched[0]["owner"] if matched else ev["author"]
                actions.append({"kind": "check-closure-row",
                                "text": f"建「核关闭条件」行给 {acceptor}：ref=issue-{no}，待核 #{no} 关闭条件",
                                "writes": 1, "draft": None})
                note = f"PR #{ev['number']} 已合入，待核关闭条件"
            actions.append({"kind": "board-view", "text": f"单 #{no} 首行草稿",
                            "writes": 1,
                            "draft": board_view(no, projected, note, now)})
    if t == "issue-closed":
        # S1：note 须按实际匹配情况措辞——旧版写死「全部板行 done」，
        # 板上有遗留活行（同单 pr-N 行、他单行）或零匹配时与投影视图自相矛盾。
        live_left = [r for r in projected if r["state"] != "done"]
        if not matched:
            note = "单已关闭，本单无匹配板行"
        elif not live_left:
            note = "单已关闭，全部板行 done"
        else:
            note = (f"单已关闭，本单 {len(matched)} 行 done，"
                    f"板上仍有 {len(live_left)} 行未 done")
        actions.append({"kind": "board-view", "text": f"单 #{ev['number']} 首行草稿",
                        "writes": 1,
                        "draft": board_view(ev["number"], projected, note, now)})
    if not actions:
        actions.append(noop(f"无匹配板行（refs={refs_for(ev)}），无动作"))
    return actions


# ---------- 输出（干跑：只打日志 + 印评论草稿；实际写入永远是 0） ----------

def emit(actions):
    planned = sum(a["writes"] for a in actions)
    kept, dropped, used = [], 0, 0
    for a in actions:
        if a["writes"] and used + a["writes"] > MAX_WRITES_PER_HOUR:
            dropped += 1
            continue
        used += a["writes"]
        kept.append(a)
    if dropped:
        log(f"熔断：计划写入 {planned} 项超每小时上限 {MAX_WRITES_PER_HOUR}，丢弃 {dropped} 项")
    for a in kept:
        log(f"计划 [{a['kind']}] {a['text']}")
        if a["draft"]:
            for line in a["draft"].splitlines():
                log(f"  草稿｜{line}")
    log(f"干跑完成：计划写入 {used} 项，实际写入 0 项（干跑不落行、不改单、不发评论）")
    return used


def main(argv=None):
    ap = argparse.ArgumentParser(description="文员 v0 干跑骨架（ops #27 §5 第 1 步）")
    ap.add_argument("--event-name", required=True,
                    choices=["pull_request", "issues", "issue_comment", "schedule"])
    ap.add_argument("--event-file", default=None,
                    help="GitHub 事件载荷 JSON（默认 $GITHUB_EVENT_PATH）")
    ap.add_argument("--board-dir", default="board")
    ap.add_argument("--now", type=int, default=None, help="回放用冻结时刻（epoch 秒）")
    ap.add_argument("--dedup-file", default=None, help="去重记录（只读，干跑不写）")
    ap.add_argument("--source", default="local", choices=["local", "cross-repo"])
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--live", action="store_true", help="v0 拒绝：干跑版无放开路径")
    args = ap.parse_args(argv)

    if args.live:
        print(f"{PREFIX} 拒绝：v0 只有干跑模式，--live 未启用（放开须另走验收，见收敛稿 §4）",
              file=sys.stderr)
        return 2
    if args.source == "cross-repo":
        print(f"{PREFIX} 拒绝：跨仓事件接入待 §6 令牌到位，v0 只接本仓事件",
              file=sys.stderr)
        return 2
    path = args.event_file or os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        print(f"{PREFIX} 缺事件文件：传 --event-file 或置 $GITHUB_EVENT_PATH", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    ev = normalize_event(payload, args.event_name)
    if ev is None:
        log(f"事件无需处理（{args.event_name}，action={payload.get('action')}）")
        return 0
    now = args.now if args.now is not None else int(time.time())
    seen = set()
    if args.dedup_file and os.path.exists(args.dedup_file):
        with open(args.dedup_file, encoding="utf-8") as f:
            seen.update(json.load(f))
        log(f"去重记录已载入 {len(seen)} 条（只读，干跑不写）")
    rows = load_board(args.board_dir)
    log(f"事件 {ev['type']}（#{ev['number']}，key={ev['key']}），板行 {len(rows)} 行")
    emit(plan(ev, rows, now, seen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
