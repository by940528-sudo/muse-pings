#!/usr/bin/env python3
"""clerk -- 文员干跑（ops #27 收敛稿 §5 第 1-3 步）。

第 1 步：PR 合入 -> 行 done / 核关闭条件行；单据关闭 -> 行 done；
板视图自动首行。第 2 步（请求与审查链）：PR 开出／更新 -> 待审行（读机读行，
缺机读行则评论一次＋建「补机读行」行）；评论 /verdict -> 一审通过即
终审、转合入行给审查者（审查者本人合入），打回行回作者；评论 /ask ->
建行并回确认评论。
第 3 步（老化与告警）：评论 /blocked -> 合法等待登记（行 blocked_by＋对象，
到期动作记入计划文本；静默检出跳过有 blocked_by 的行）。定时扫描已启用老化：
/ask 到期默认生效翻转；等待对象已 done 时回读 /blocked 评论取到期动作。
定时扫描已启用静默检出（S=165 分钟、源戳直读核实、共因检查、/ask 两轮
无应答升级）；每次扫描产出团队状态单。评论 /handoff -> 交接本线程
署名者未 done 的行给对象（gen+1，交接说明必填）。
事件与动作分离；事件源与动作分离。

运行模式（--mode / $CLERK_MODE）：dry-run 为默认且仍是常规态——不写
任何东西，只输出带 [clerk] 前缀的日志与评论草稿。shadow（评审第六节，
转正门 #212 第④项）：计划经 iolive 落到 board-shadow/、草稿落
clerk-drafts/，真实 board/ 与真实评论零写入，供与人工结果逐日 diff。
live：接线已备（iolive.BoardWriter＋REST 传输），但被门禁锁住——
CLERK_LIVE_ENABLE=1 未置时一律拒绝，转正切换日由 bai0 放行（#212）。
- 幂等：去重键 = ref + 事件类型（评论事件另加评论 id）。去重记录只读，
  干跑不写（见 --dedup-file）；plan 只查 seen 不记 seen——记录在写成功
  后才落（外部评审 P0-6）；live 幂等另靠板上判据（新行 src=来源评论
  id，已存在不重建，见 iolive.py）。
- 熔断：每小时写入上限 MAX_WRITES_PER_HOUR（v0 试行值 20）按
  「最近 60 分钟 [clerk] 提交已写数＋本轮计划」合计（emit 的
  recent_writes 参数；iolive.count_recent_clerk_commits），超了只
  记日志并丢弃超额部分。
- 事件源（外部评审 P0-1）：真实载荷没有 comments/issue_bodies 字段；
  --source gh 时由 ghsource.GhSource 只读 API 补齐（近 N 小时评论、
  单据正文、PR 当前头），输出与夹具同形，plan 不感知来源。
- 身份与授权（外部评审 P0-3/P0-5）：成员身份只来自机读行「执行人」
  与评论署名 [代号]，GitHub 登录名（全队同一账号）不当身份；取不到
  落 bai0/pool 并标「身份缺失」，emit/iolive 写入边界再校验 owner。
  评论命令入口先验 author_association 或登录名白名单。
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402  仓根共享库：Row/ref/戳/额度唯一正本（评审第五节）

PREFIX = "[clerk]"
MAX_WRITES_PER_HOUR = 20  # v0 试行值，见收敛稿 §4“每小时写入上限熔断”
REMIND_AFTER_MIN = 30  # 评论有请求、板上无行超过 30 分钟才提醒（收敛稿 §7）
JST = timezone(timedelta(hours=9))

MECH_RE = re.compile(r"关闭条件\s*[:：]\s*机械|auto-close\s*:\s*yes", re.I)
CLOSES_RE = re.compile(r"(?:closes|fixes|resolves)\s+#(\d+)", re.I)
T1_SEC = teamlib.T1_SEC  # 戳新鲜判据（teamlib 常量，唯一正本）

MACHINE_RE = {
    "gen": re.compile(r"代次\s*[:：]\s*(\d+)"),
    "author": re.compile(r"执行人\s*[:：]\s*([^\s｜|]+)"),
    "reviewer": re.compile(r"审查者\s*[:：]\s*([^\s｜|]+)"),
    "acceptor": re.compile(r"验收人\s*[:：]\s*([^\s｜|]+)"),
    "tier": re.compile(r"档位\s*[:：]\s*(小|中|大)"),
    "issue_no": re.compile(r"单\s*[:：]\s*#?(\d+)"),
    "is_last": re.compile(r"末件\s*[:：]\s*(是|否)"),
}
SIGNER_RE = re.compile(r"^\[\s*(bai[0-6])\b")
_SIGNER_PREFIX_RE = re.compile(r"^\[\s*(?:bai[0-6])[^\]]*\]\s*")
VERDICT_REST_RE = re.compile(
    r"^(approve-final|approve|changes)(?:@([0-9a-f]{7,40}))?\s*(?:[｜|]\s*)?(.*)$")
BLOCKED_OBJ_RE = re.compile(r"^@?(bai[0-6]|#?\d+)$")
DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(h|小时|m|分钟|d|天)$")


def clean_body(body):
    """剥掉围栏代码块与 > 引用行（评审 P1-9）：命令与请求词只在正文里认，
    引用别人的模板、贴代码不触发。返回清理后的正文。"""
    out, fence = [], False
    for line in (body or "").splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            continue
        if fence or s.startswith(">"):
            continue
        out.append(line)
    return "\n".join(out)


def find_command(body, name):
    """在清理后的正文里找行首命令（行首可带 [代号] 署名前缀）：
    返回命令之后的同行文本；无此命令返回 None。docs/ask 之类路径、
    句中提及、引用块里的命令一律不认。"""
    for line in clean_body(body).splitlines():
        s = _SIGNER_PREFIX_RE.sub("", line.strip())
        if s == name:
            return ""
        if s.startswith(name) and s[len(name)] in " \t｜|":
            return s[len(name):].strip()
    return None


def has_command(body, name):
    return find_command(body, name) is not None


# ---------- 跨仓引用误链 lint（用户 2026-12-10 指出 ops 单内裸 #N 误链） ----------
# GitHub 裸 #N 只链本仓同号单：「muse-pings PR #21」写在 ops 单里会链到
# ops 的 21 号；活板行不是 GitHub 单，「行 #492」同样误链。口径（BRIEF
# 静态要点 8）：跨仓写 by940528-sudo/<仓>#N 或全 URL，板行写「板行 N」
# 不带 #，同仓才裸 #N。本 lint 只产 needs-human 草稿提示，不拦不改原文。

REPO_ALIASES = {
    "muse-pings": "muse-pings", "pings": "muse-pings",
    "muse-ops": "muse-ops", "ops": "muse-ops",
    "trpg-muse": "TRPG-muse", "trpg": "TRPG-muse",
    "muse-btc": "muse-btc", "btc": "muse-btc",
}
_CROSS_REF_RE = re.compile(
    r"(?<![\w/-])(muse-pings|muse-ops|TRPG-muse|muse-btc|pings|ops|TRPG|btc)"
    r"\b[^\n#]{0,12}?#(\d+)", re.I)
_BOARD_ROW_RE = re.compile(r"(?:活板行|板行|行)\s*#(\d+)")
_INLINE_CODE_RE = re.compile(r"(`+)[^`]*?\1")


def cross_ref_lint(body, current_repo):
    """扫描正文里的误链引用，返回提示字符串列表（去重、保序）。

    仓名＋裸 #N 且目标仓不是本仓 -> 提示改 owner/repo#N；「行 #N」
    -> 提示改「板行 N」。代码块/引用行不扫（clean_body），行内代码段
    也不扫（作者引反例不误报，草稿引文进反引号防自触发）；已写
    owner/repo#N 或 URL 的不命中（仓名前有 / 或 - 的被负向断言排除）。"""
    text = _INLINE_CODE_RE.sub(" ", clean_body(body))
    out = []
    for m in _CROSS_REF_RE.finditer(text):
        repo = REPO_ALIASES[m.group(1).lower()]
        if repo == current_repo:
            continue
        tip = (f"「`{m.group(0).strip()}`」裸 # 号会误链到本仓同号单，"
               f"请改 by940528-sudo/{repo}#{m.group(2)} 或全 URL")
        if tip not in out:
            out.append(tip)
    for m in _BOARD_ROW_RE.finditer(text):
        tip = (f"「`{m.group(0)}`」活板行不是 GitHub 单，裸 # 号会误链，"
               f"请改「板行 {m.group(1)}」不带 #")
        if tip not in out:
            out.append(tip)
    return out


def parse_verdict(body):
    """`/verdict approve[@头sha7] ｜ 理由`（评审 P1-8：verdict 绑头）。
    返回 {"action", "sha", "reason"}；格式不对返回 None。"""
    rest = find_command(body, "/verdict")
    if rest is None:
        return None
    m = VERDICT_REST_RE.match(rest)
    if not m:
        return None
    return {"action": m.group(1), "sha": m.group(2),
            "reason": " ".join(m.group(3).split())}


REQUEST_RE = re.compile(r"(请|确认|帮忙|能不能|是否可以|麻烦|求)")


def log(msg):
    print(f"{PREFIX} {msg}", flush=True)


def jst(ts):
    return datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d %H:%M JST")


def noop(text):
    return {"kind": "noop", "text": text, "writes": 0, "draft": None}


# ---------- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充） ----------

QUOTA_PERIOD_DAYS = teamlib.QUOTA_PERIOD_DAYS
AUTO_ASSIGN_EXCLUDED = teamlib.AUTO_ASSIGN_EXCLUDED
# 额度线函数正本在 teamlib（评审第五节：只留一份）；此处别名供旧调用点。
quota_allows_new_work = teamlib.quota_allows_new_work
auto_assign_eligible = teamlib.auto_assign_eligible


# ---------- 第 2 步：机读行／斜杠命令解析（收敛稿 §5 第 2 步） ----------


def parse_machine_line(body):
    """PR 正文首行机读行：代次／执行人／审查者／验收人（只读首行，见规范）。"""
    lines = (body or "").splitlines()
    first = lines[0] if lines else ""
    out = {}
    for k, rx in MACHINE_RE.items():
        m = rx.search(first)
        out[k] = m.group(1) if m else None
    out["is_last"] = (None if out["is_last"] is None
                      else out["is_last"] == "是")
    # 有效机读行：审查者必填，且审查者不许是执行人（自审无效，见规范 CR 节）。
    out["valid"] = (bool(out["reviewer"])
                   and out["reviewer"] in teamlib.VALID_OWNERS
                   and out["reviewer"] != out["author"])
    return out


def parse_signer(body):
    """评论署名：团队惯例以 [代号] 开头（如 [bai2 一审·打回]）。登录名全队同一账号，不可用。"""
    m = SIGNER_RE.search(body or "")
    return m.group(1) if m else None


def parse_duration(text):
    """期限文本 -> 秒：4h / 30m / 1d / 2小时 / 90分钟；解析失败返回 None。"""
    m = DURATION_RE.match((text or "").strip())
    if not m:
        return None
    n = float(m.group(1))
    return int(n * {"h": 3600, "小时": 3600, "m": 60, "分钟": 60, "d": 86400, "天": 86400}[m.group(2)])


def fmt_duration(sec):
    if sec % 86400 == 0:
        return f"{sec // 86400}d"
    if sec % 3600 == 0:
        return f"{sec // 3600}h"
    if sec % 60 == 0:
        return f"{sec // 60}分钟"
    return f"{sec}秒"


def parse_ask(body):
    """`/ask @对象 所求一句 ｜ 默认：…… ｜ 期限：4h`；默认与期限可省（默认无、期限 4h）。
    只认行首命令（find_command），引用/代码块/句中提及不触发。"""
    rest = find_command(body, "/ask")
    if rest is None:
        return None
    segs = [s.strip() for s in re.split(r"[｜|]", rest)]
    m0 = re.match(r"@(\S+)\s+(.+)$", segs[0], re.S)
    if not m0:
        return None
    out = {"target": m0.group(1), "request": " ".join(m0.group(2).split()),
           "default": None, "deadline_sec": 4 * 3600}
    for s in segs[1:]:
        dm = re.match(r"默认\s*[:：]\s*(.+)$", s, re.S)
        if dm:
            out["default"] = " ".join(dm.group(1).split())
            continue
        tm = re.match(r"期限\s*[:：]\s*(.+)$", s, re.S)
        if tm:
            d = parse_duration(tm.group(1))
            if d:
                out["deadline_sec"] = d
    return out


def parse_blocked(body):
    """`/blocked 对象或单号 ｜ 到期动作`（收敛稿 §4）：合法等待登记。

    对象＝代号（bai0..bai6，可带 @）或单号（#NNN 或 NNN，含板行号）；
    到期动作必填——它是等待的出口，缺了登记就没有到期可执行。
    返回 {"object", "action"}；action 为 None 表示缺到期动作；格式无法解析返回 None。"""
    rest = find_command(body, "/blocked")
    if rest is None:
        return None
    segs = [s.strip() for s in re.split(r"[｜|]", rest)]
    if not segs or not segs[0]:
        return None
    obj = segs[0].split()[0]
    if not BLOCKED_OBJ_RE.match(obj):
        return None
    action = " ".join(" ｜ ".join(segs[1:]).split()) if len(segs) > 1 else None
    return {"object": obj.lstrip("@"), "action": action or None}


# 戳解析正本在 teamlib（统一 dict 形状）；此处别名供旧调用点。
parse_stamp = teamlib.parse_stamp
load_stamps = teamlib.load_stamps_dir


def load_stamps_branch(repo_root):
    """自 muse-pings 孤儿分支 `stamps` 读戳（Q2，2026-12-11）：戳已迁出
    main，本地工作区无 stamps/ 时经 git fetch + git show 直读分支。
    返回 {代号: parse_stamp dict}；分支读不到返回 {}（调用方按戳缺失
    的既有告警口径处理，不静默造数）。"""
    import subprocess

    def _git(*args):
        return subprocess.run(["git", "-C", repo_root] + list(args),
                              capture_output=True, text=True, timeout=120)

    try:
        if _git("fetch", "-q", "origin", "stamps").returncode != 0:
            return {}
        tree = _git("ls-tree", "-r", "origin/stamps")
        if tree.returncode != 0:
            return {}
        out = {}
        for line in tree.stdout.splitlines():
            _meta, path = line.split("\t", 1)
            if path.startswith("stamps/") and path.endswith(".txt"):
                text = _git("show", f"origin/stamps:{path}").stdout
                st = parse_stamp(text)
                if st:
                    out[path[len("stamps/"):-len(".txt")]] = st
        return out
    except Exception:
        return {}


next_row_id = teamlib.next_row_id


def thread_ref(ev):
    """事件所在线程的规范 ref（teamlib.make_ref，唯一实现）。"""
    return teamlib.make_ref(ev["repo"], ev["number"])


# ---------- 板行读写（与 team 同格式：board/<id>.tsv，表头 + 一行） ----------

parse_board = teamlib.parse_board
load_board = teamlib.load_board_dir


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
    head = f"【板视图｜{jst(now)}】球在 {who} · {what} · {note} · 单 #{issue_no}"
    if len(live) > 1:
        rest = "；".join(f"#{r['id']}（{r['state']}，{r['owner']}）{r['title'][:30]}"
                         for r in live[1:])
        head += f"\n  另有未完行 {len(live) - 1} 行：{rest}"
    return head


def board_view_action(no, projected, note, now, ev, key_suffix):
    """板视图动作（M1）：草稿即给人看的回执评论载荷——live 经 iolive
    POST 到单据线程（带 clerk 幂等标记，发前查同 key 跳过）；干跑/影子
    只出草稿与影子文件。提示/催办类不走这里（走板行 meta.note）。"""
    draft = board_view(no, projected, note, now)
    return {"kind": "board-view", "text": f"单 #{no} 首行草稿",
            "writes": 1, "draft": draft,
            "comment": {"repo": ev["repo"], "number": no,
                        "key": f"board-view-{no}-{key_suffix}",
                        "body": draft}}


# ---------- 事件源（与动作分离；跨仓接入点见 CrossRepoSource） ----------

class CrossRepoSource:
    """跨仓事件源（TRPG-muse / muse-ops 的薄 workflow 转发）。

    接入条件：收敛稿 §6 跨仓令牌存仓 secret（用户本人操作）。令牌未到位
    前本类不启用；启用时只改本类与 workflow 的转发配置，不改 plan()。
    """

    def fetch(self):
        raise NotImplementedError("跨仓事件接入待 §6 令牌到位，v0 只接本仓事件")


def normalize_event(payload, event_name):
    """GitHub webhook 载荷 -> 归一化事件 dict；不处理则返回 None。

    身份口径（外部评审 P0-3）：ev["author"] 只是 GitHub 登录名（全队同一
    账号 by940528-sudo），永远不当成员代号用；成员身份只走机读行
    「执行人」与评论署名 [代号]（ev["signer"]）。评论事件另带
    author_association（GitHub 原生字段）供入口授权校验。
    schedule 的 comments 由 GhSource 填（真实 API 数据，与夹具同形）；
    手写夹具里的 comments/issue_bodies 仅为回放兼容，真实载荷没有
    这两个字段，缺失时 plan 走「读不到」分支（--source gh 时由
    GhSource 补齐）。"""
    repo = (payload.get("repository") or {}).get("name", "muse-pings")
    if event_name == "pull_request":
        pr = payload.get("pull_request") or {}
        base = {"repo": repo, "number": pr.get("number"),
                "author": (pr.get("user") or {}).get("login", "?"),
                "author_login": (pr.get("user") or {}).get("login", "?"),
                "body": pr.get("body") or "",
                "head": ((pr.get("head") or {}).get("sha") or ""),
                "base_ref": ((pr.get("base") or {}).get("ref") or "")}
        if payload.get("action") == "closed" and pr.get("merged"):
            return {**base, "type": "pr-merged",
                    "issue_bodies": payload.get("issue_bodies") or {},
                    "key": f"pr-{pr.get('number')}:merged"}
        if payload.get("action") == "closed":
            return {**base, "type": "pr-closed",
                    "key": f"pr-{pr.get('number')}:closed-unmerged"}
        if payload.get("action") in ("opened", "synchronize", "reopened", "edited"):
            return {**base, "type": "pr-opened", "title": pr.get("title") or "",
                    "action": payload.get("action"),
                    "key": f"pr-{pr.get('number')}:{payload.get('action')}"}
        return None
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
                "comment_id": comment.get("id"), "author": author,
                "author_login": author,
                "author_association": comment.get("author_association"),
                "signer": parse_signer(body),
                "body": body,
                "created_at": comment.get("created_at") or "",
                "is_pr": "pull_request" in issue,
                "thread_body": issue.get("body") or "",
                "pr_head": payload.get("pr_head") or "",
                "key": f"comment-{comment.get('id')}"}
    if event_name == "schedule":
        comments = [{"number": c.get("number"), "is_pr": c.get("is_pr"),
                     "body": c.get("body") or "", "author": c.get("author") or "?",
                     "id": c.get("id"), "created_at": c.get("created_at") or "",
                     "repo": c.get("repo")}
                    for c in payload.get("comments") or []]
        return {"type": "schedule", "repo": repo, "number": None,
                "key": "schedule", "comments": comments}
    return None


ALLOWED_ASSOC = ("OWNER", "MEMBER", "COLLABORATOR")


def event_authorized(ev):
    """入口授权（外部评审 P0-5）：评论命令先验作者与仓的关系。
    author_association 在场时以它为准（OWNER/MEMBER/COLLABORATOR）；
    缺失（旧夹具）时退回登录名白名单：仓主账号或成员代号登录。"""
    assoc = ev.get("author_association")
    if assoc:
        return assoc in ALLOWED_ASSOC
    login = ev.get("author_login") or ev.get("author") or ""
    return login == teamlib.ACCOUNT_LOGIN or login in teamlib.MEMBERS


# ---------- 动作规划（纯函数：事件 + 板行快照 -> 计划动作；不写任何东西） ----------

REVIEW_TITLE_MARKS = ("[审]", "[一审]", "[二审]", "[复审]", "[合入]")


def is_review_row(row):
    """待审行判定：kind=review 优先（列是状态机正本，评审 P1-10）；
    旧行无 kind 时回退标题标记（[审]/[一审]/[二审]/[复审]/[合入]，
    或以“审 ”开头的标题）。链位由 meta chain 决定，标题只作旧行回退。"""
    if row.get("kind"):
        return row["kind"] == "review"
    title = row.get("title") or ""
    return any(m in title for m in REVIEW_TITLE_MARKS) or title.startswith("审 ")


def plan_verdict(ev, rows, now, stamps):
    """`/verdict approve[@头sha]｜理由`（收敛稿 §4＋外部评审 P1-7/P1-8；
    2026-12-11 用户新规改一审制）。

    一审制：审查链恒一环，approve 与 approve-final 同义，通过即终审
    转合入（审查者本人合入 dev），不再自动指派二审、不再有链位推进。
    verdict 可绑头：approve@abc1234，与 PR 当前头（GhSource 补的
    pr_head）不一致即拒绝（新头一出旧审作废，机械执行）；审查行被
    synchronize 标 stale 后不受理 verdict，须按新头重新接审。
    理由对 approve 与 changes 都有（v2 §4 格式）。"""
    v = parse_verdict(ev["body"])
    n = ev["number"]
    if v is None:
        return [noop("含 /verdict 但格式无法解析（须为 `/verdict approve|approve-final|changes[@头sha] ｜ 理由`），不执行")]
    action, reason = v["action"], v["reason"]
    signer = parse_signer(ev["body"])
    if not ev.get("is_pr"):
        return [noop(f"/verdict 只在 PR 线程有效（#{n} 不是 PR），不执行")]
    if not signer:
        return [noop(f"/verdict 未署名 [代号]，无法核对审查者身份，不执行（#{n}）")]
    ref = thread_ref(ev)
    row = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and is_review_row(r)), None)
    if row is None:
        return [noop(f"板上无 PR #{n} 的待审行，/verdict 无行可落")]
    if signer != row["owner"]:
        return [noop(f"/verdict 署名 {signer} 非当前审查者（行 #{row['id']} owner={row['owner']}），不执行")]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return [noop(f"PR #{n} 已终审通过、待合入（行 #{row['id']}），/verdict 不再受理")]
    if meta.get("stale") == "1":
        return [noop(f"审查行 #{row['id']} 已因 PR 新头标 stale，/verdict 不受理；"
                     f"请审查者按当前头重新接审（行刷新后清 stale）")]
    if v["sha"]:
        head = ev.get("pr_head") or ""
        if not head:
            return [noop(f"/verdict 标注头 {v['sha']}，但文员未读到 PR #{n} 当前头"
                         f"（需 --source gh 补齐），不执行")]
        if not head.startswith(v["sha"]):
            return [noop(f"/verdict 标注头 {v['sha']} 与 PR #{n} 当前头 {head[:7]} "
                         f"不一致，旧审作废，不执行；请按新头重审")]
    if not reason:
        verb = "打回" if action == "changes" else "通过"
        draft = (f"@{signer} {verb}请附一句理由：`/verdict {action} ｜ 理由`，"
                 f"文员才能把行 #{row['id']} 落到下一步。")
        return [{"kind": "needs-human",
                 "text": f"/verdict {action} 未附理由，行 #{row['id']} 不动，草稿请补理由",
                 "writes": 0, "draft": draft}]
    ml = parse_machine_line(ev.get("thread_body") or "")
    gen1 = int(row["gen"] or 0) + 1
    if action == "changes":
        author = ml["author"]
        if not author:
            draft = (f"@{signer} 打回无法落行：PR #{n} 正文无执行人代号，"
                     f"请作者补机读行首行后重提 /verdict。")
            return [{"kind": "needs-human",
                     "text": f"/verdict changes 无法确定作者代号，行 #{row['id']} 不动",
                     "writes": 0, "draft": draft}]
        newmeta = dict(meta)
        newmeta.pop("stale", None)
        return [{"kind": "verdict-return",
                 "text": f"行 #{row['id']} 回作者 {author}（gen {row['gen']}→{gen1}）：打回——{reason}",
                 "writes": 1, "draft": None,
                 "update": {"id": row["id"],
                            "set": {"owner": author, "gen": gen1,
                                    "meta": teamlib.fmt_meta(newmeta)}}}]
    newmeta = dict(meta)
    newmeta["stage"] = "merge"
    return [{"kind": "verdict-merge",
             "text": f"行 #{row['id']} 终审通过，转合入（owner={signer}，审查者本人合入）",
             "writes": 1, "draft": None,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(newmeta)}}}]


def plan_ask(ev, rows, now):
    """`/ask @对象 所求一句 ｜ 默认：…… ｜ 期限：4h`（收敛稿 §4）：建行并回确认评论（行号、owner）。
    默认与期限记进行标题；期限到期的“默认生效”翻转属第 3 步老化，本步只记录。"""
    a = parse_ask(ev["body"])
    n = ev["number"]
    if not a:
        return [noop("含 /ask 但格式无法解析（须为 `/ask @对象 所求一句`），不建行")]
    if a["target"] not in teamlib.VALID_OWNERS:
        return [noop(f"/ask 对象 {a['target']} 不在成员集合（bai0..bai6/pool），不建行")]
    ref = thread_ref(ev)
    dup = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and r["owner"] == a["target"] and a["request"] in r["title"]), None)
    if dup:
        return [noop(f"同请求行 #{dup['id']} 已在（owner={a['target']}），不再建行")]
    nid = next_row_id(rows)
    deadline = now + a["deadline_sec"]
    default_txt = a["default"] or "无"
    dur = fmt_duration(a["deadline_sec"])
    title = f"[问] {a['request']} ｜ 默认：{default_txt} ｜ 期限：{dur}（至 {jst(deadline)}）"
    signer = parse_signer(ev["body"])
    addr = signer or "bai0"
    miss = "" if signer else "（提问者身份缺失：评论未署名 [代号]，src 记来源评论 id）"
    draft = (f"@{addr} 已建行 #{nid} 给 @{a['target']}：{a['request']}。{miss}\n"
             f"默认：{default_txt}；期限 {dur}（至 {jst(deadline)}，到期未复则默认生效，bai0 有 24 小时否决窗）。")
    meta = {"default": a["default"]} if a["default"] else {}
    if not signer:
        meta["identity"] = "missing"
    row = {"owner": a["target"], "state": "ready", "ref": ref, "title": title,
           "kind": "ask", "src": signer or f"comment-{ev.get('comment_id')}",
           "due": deadline, "meta": teamlib.fmt_meta(meta)}
    return [{"kind": "ask-row",
             "text": f"建行 #{nid} 给 {a['target']}：ref={ref}，标题「{title}」",
             "writes": 1, "draft": draft, "row": row}]


def plan_blocked(ev, rows, now):
    """`/blocked 对象或单号 ｜ 到期动作`（收敛稿 §4，第 3 步首件）：合法等待登记。

    等待挂在署名者本线程未 done 的行上（doing 优先，同态取最小行号）：
    行 blocked_by＋对象，到期动作记入计划文本并回确认评论。
    到期动作的持久化：板行无到期动作列，到期动作只活在 /blocked 评论原文里，
    老化扫描到期时回读本线程最近一条 /blocked 评论取动作（不另增列）。
    静默检出跳过 blocked_by 非空的行（合法等待不被当成沉默）。"""
    b = parse_blocked(ev["body"])
    n = ev["number"]
    if not b:
        return [noop("含 /blocked 但格式无法解析（须为 `/blocked 对象或单号 ｜ 到期动作`），不登记")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/blocked 未署名 [代号]，身份缺失，无法确定署名者的行，不登记（#{n}）")]
    if not b["action"]:
        draft = (f"@{signer} 登记合法等待请补到期动作：`/blocked {b['object']} ｜ 到期动作`，"
                 f"文员才能把等待记到行上（#{n}）。")
        return [{"kind": "needs-human",
                 "text": f"/blocked 未附到期动作，行不动（#{n}）",
                 "writes": 0, "draft": draft}]
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/blocked 无行可登记（#{n}）")]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    row = mine[0]
    if any(str(x) == b["object"] for x in row["blocked_by"]):
        return [noop(f"行 #{row['id']} 已在等 {b['object']}，不再重复登记")]
    new_blocked = row["blocked_by"] + [b["object"]]
    draft = (f"@{signer} 已登记合法等待：行 #{row['id']} blocked_by={','.join(new_blocked)}，"
             f"到期动作：{b['action']}。静默检出将跳过此行直至等待解除。")
    return [{"kind": "blocked-row",
             "text": f"行 #{row['id']} 登记合法等待：blocked_by+={b['object']}（到期动作：{b['action']}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": {"blocked_by": new_blocked}}}]


# ---------- 第 3 步：定时扫描（老化／静默检出／团队状态单） ----------

ASK_ROW_RE = re.compile(r"^\[问\]\s*(.+?)\s*｜\s*默认：(.+?)\s*｜\s*期限：\S+（至 (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) JST）")


def _epoch(s):
    try:
        return int(s or 0)
    except (TypeError, ValueError):
        return 0


def parse_ask_row(row):
    """把一行 /ask 行解析成 {request, default, deadline, defaulted, src}；
    非 /ask 行返回 None。列是正本（评审 P1-6/P1-10）：kind=ask 或带
    due 列的行读 due（到期 epoch）与 meta 的 default/defaulted；
    旧行无列时回退标题解析（[问] … ｜ 默认：… ｜ 期限：…（至 … JST））。
    默认「无」一律归一为 None（无默认到期不翻转，走告警，评审 P1-6）。"""
    meta = teamlib.parse_meta(row.get("meta", ""))
    if row.get("kind") == "ask" or row.get("due"):
        title = row["title"] or ""
        req = title[3:].strip() if title.startswith("[问]") else title
        req = req.split(" ｜ ")[0].strip()
        default = meta.get("default")
        if default in (None, "", "无"):
            default = None
        try:
            deadline = int(row.get("due") or 0) or None
        except ValueError:
            deadline = None
        return {"request": req, "default": default, "deadline": deadline,
                "defaulted": meta.get("defaulted") == "1"
                or "默认已生效" in title,
                "src": row.get("src") or ""}
    m = ASK_ROW_RE.match(row["title"] or "")
    if not m:
        return None
    try:
        dl = int(datetime.strptime(m.group(3), "%Y-%m-%d %H:%M")
                 .replace(tzinfo=JST).timestamp())
    except ValueError:
        return None
    default = m.group(2)
    if default in ("无", ""):
        default = None
    return {"request": m.group(1), "default": default, "deadline": dl,
            "defaulted": "默认已生效" in row["title"],
            "src": row.get("src") or ""}


def ref_number(ref):
    """行 ref -> (仓短名, number)；解析不出返回 None（teamlib.parse_ref）。"""
    return teamlib.parse_ref(ref)


def _comment_in_thread(c, row):
    """扫描载荷评论是否属于行的线程：评论带 repo 时比规范 ref 全等；
    不带（旧夹具）时只比号（同仓内 issue/PR 共用编号空间，号即线程）。"""
    rn = ref_number(row["ref"])
    if rn is None or c.get("number") != rn[1]:
        return False
    if c.get("repo"):
        return teamlib.make_ref(c["repo"], c["number"]) == row["ref"]
    return True


def find_blocked_action(comments, row, obj):
    """回读扫描载荷里本线程最近一条 /blocked 评论，取该对象的到期动作（bai2 接受口径：
    到期动作不另存列，老化时回读评论）。找不到返回 None。"""
    if ref_number(row["ref"]) is None:
        return None
    found = None
    for c in comments or []:
        if not _comment_in_thread(c, row):
            continue
        b = parse_blocked(c.get("body") or "")
        if b and b["object"] == obj and b["action"]:
            found = b["action"]
    return found


def find_blocked_reminder(comments, row, obj):
    """本线程是否已有文员发出的等待到期提醒（跨轮抑制判据）：提醒草稿由执行器
    原样发为本线程评论，扫描载荷回读评论，含「行 #<id> 等待的 <obj> 已 done」
    即判已提醒；回读不到返回 False。"""
    if ref_number(row["ref"]) is None:
        return False
    marker = f"行 #{row['id']} 等待的 {obj} 已 done"
    for c in comments or []:
        if not _comment_in_thread(c, row):
            continue
        if marker in (c.get("body") or ""):
            return True
    return False


def plan_aging(rows, now, comments):
    """老化（收敛稿 §5 第 3 步）：/ask 到期默认生效翻转；/blocked 等待对象已 done
    则回读 /blocked 评论取到期动作，提醒行主执行（等待的出口）。
    跨轮抑制（bai1 一审打回修复）：本线程已有文员提醒评论则不再重复提醒；
    提醒动作文本自带去重键（发提醒后同动作清 blocked_by 中该对象）。"""
    actions = []
    by_id = {r["id"]: r for r in rows}
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["state"] == "done":
            continue
        a = parse_ask_row(r)
        if a is not None:
            if a["defaulted"]:
                continue
            if a["deadline"] and now >= a["deadline"]:
                if a["default"]:
                    veto_until = a["deadline"] + 24 * 3600
                    draft = (f"@{r['owner']} 行 #{r['id']} 的请求已到期未复，默认生效：{a['default']}"
                             f"（原期限至 {jst(a['deadline'])}；bai0 24 小时否决窗至 {jst(veto_until)}）。")
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    meta_r["defaulted"] = "1"
                    upd = {"meta": teamlib.fmt_meta(meta_r)}
                    suffix = ""
                    if a["src"] in teamlib.MEMBERS and a["src"] != r["owner"]:
                        upd["owner"] = a["src"]  # 到期默认生效：行转请求人（P1-6）
                        suffix = f"，行转请求人 {a['src']}"
                    actions.append({
                        "kind": "ask-defaulted",
                        "text": (f"行 #{r['id']} /ask 到期翻转：默认「{a['default']}」生效"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过，"
                                 f"bai0 否决窗至 {jst(veto_until)}）{suffix}"),
                        "writes": 1, "draft": draft,
                        "update": {"id": r["id"], "set": upd}})
                    actions.append({
                        "kind": "veto-row",
                        "text": (f"建 24 小时否决行给 bai0：行 #{r['id']} 默认生效"
                                 f"（否决窗至 {jst(veto_until)}，src=ask-{r['id']} 幂等）"),
                        "writes": 1, "draft": None,
                        "row": {"owner": "bai0", "state": "ready",
                                "ref": r["ref"], "kind": "veto",
                                "src": f"ask-{r['id']}",
                                "due": str(veto_until),
                                "title": f"[否决窗] 行 #{r['id']} 默认已生效：{a['default'][:40]}",
                                "meta": teamlib.fmt_meta({"ask_row": str(r["id"])})}})
                else:
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    if meta_r.get("due_alerted") == "1":
                        continue
                    meta_r["due_alerted"] = "1"
                    actions.append({
                        "kind": "ask-due-alert",
                        "text": (f"行 #{r['id']} /ask 到期无默认：不翻转，升级告警"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过）"),
                        "writes": 1,
                        "draft": (f"@by940528-sudo /ask 行 #{r['id']} 已到期且未写"
                                  f"默认值，文员不自动生效，请裁断：{a['request']}"),
                        "update": {"id": r["id"],
                                   "set": {"meta": teamlib.fmt_meta(meta_r)}}})
            continue
        for obj in [str(x) for x in r["blocked_by"]]:
            if not re.fullmatch(r"#?\d+", obj):
                continue  # 对象是成员代号：其「到期」不可机械判定，跳过
            target = by_id.get(int(obj.lstrip("#")))
            if target is None or target["state"] != "done":
                continue
            action_txt = find_blocked_action(comments, r, obj)
            if action_txt:
                if find_blocked_reminder(comments, r, obj):
                    actions.append(noop(
                        f"行 #{r['id']} 等待到期已提醒过：{obj} 已 done 且本线程"
                        f"已有文员提醒评论，跨轮抑制不重复提醒；请行主执行到期"
                        f"动作后清 blocked_by 中的 {obj}"))
                    continue
                draft = (f"@{r['owner']} 行 #{r['id']} 等待的 {obj} 已 done，"
                         f"到期动作（回读 /blocked 评论）：{action_txt}")
                actions.append({
                    "kind": "blocked-due",
                    "text": (f"行 #{r['id']} 等待到期：{obj} 已 done，"
                             f"到期动作：{action_txt}（owner={r['owner']}）；"
                             f"执行器发提醒后同动作清 blocked_by 中的 {obj}"
                             f"（跨轮去重键：blocked_by 含 {obj} 且本线程无已发提醒才提醒）"),
                    "writes": 1, "draft": draft})
            else:
                actions.append({
                    "kind": "needs-human",
                    "text": (f"行 #{r['id']} 等待的 {obj} 已 done，但扫描载荷无本线程 "
                             f"/blocked 评论，到期动作回读不到，请人工核"),
                    "writes": 0, "draft": None})
    return actions


SILENCE_SEC = teamlib.SILENCE_SEC  # S=165 分钟：只用于单子无进展（状态单标注），不再当成员存活阈值（评审 P1-1）
SCAN_CYCLE_SEC = teamlib.SCAN_CYCLE_SEC  # 定时扫描周期；/ask 两轮无应答 = 已问行龄 >= 2 个周期
COMMON_CAUSE_WINDOW_SEC = 10 * 60  # 多人戳停时刻相近 = 疑似共因（平台停摆代理判据）


def _is_silence_row(r):
    """静默类行（不算成员的「未阻塞活行」）：kind=silence 优先，
    旧行无 kind 时回退标题含「静默」。"""
    if r.get("kind"):
        return r["kind"] == "silence"
    return "静默" in r["title"]


def _silence_ask_row(mine):
    for r in mine:
        if r.get("kind") == "silence":
            if teamlib.parse_meta(r.get("meta", "")).get("esc") != "1":
                return r
        elif r["title"].startswith("[问]") and "静默" in r["title"]:
            return r
    return None


def _silence_esc_row(live, name):
    for r in live:
        if r.get("kind") == "silence":
            m = teamlib.parse_meta(r.get("meta", ""))
            if m.get("esc") == "1" and m.get("member") == name:
                return r
        elif "静默升级" in r["title"] and name in r["title"]:
            return r
    return None


def plan_silence(rows, now, stamps):
    """静默检出（收敛稿 §5 第 3 步＋外部评审 P1-1..P1-4）。

    存活判定按轮次周期：T1=1 小时（teamlib.T1_SEC；白 2026-12-10 亲示，配合超软档 45 分钟／未超 15 分钟自适应周期），
    对所有戳持有者一视同仁（P1-2：不再「先有活行才算静默」）；板行只
    决定严重度：有未阻塞活行 -> /ask 升级链；全在合法等待或无行 ->
    只留观察注记（writes=0）。S=165 分钟只用于单子无进展（P1-1）。
    硬约束 1（源数据核实）：戳整体缺失 = 监控面失联 -> 只发监控面告警。
    共因（P1-3）：≥2 人有活行静默即 L2 最高级，源戳直读核实后不降级；
    共因代理信号（戳停相近／重置窗口）只在告警里加一句「可能共因」。
    告警草稿 @by940528-sudo 发到人（P1-4）；/ask 草稿仍 @本人（那是
    给本人的回岗确认，不是告警）。跨轮抑制：已问未满两轮不重复 /ask、
    升级行已建未关闭不重复升级；判据走 kind/meta 列（旧行回退标题）。"""
    if not stamps:
        return [{"kind": "monitor-alert",
                 "text": ("监控面告警：戳源数据整体缺失（stamps 为空），无法核实成员新鲜度；"
                          "只报监控面，不点名成员、不触发 L1/L2（硬约束 1）"),
                 "writes": 1,
                 "draft": "@by940528-sudo 戳源数据整体缺失（监控面告警），请修同步链；本轮静默检出跳过。"}]
    live = [r for r in rows if r["state"] != "done"]
    actions = []
    severe = []
    for name in sorted(stamps):
        st = stamps[name]
        if st is None:
            continue
        age = now - st["epoch"]
        if age <= teamlib.T1_SEC:
            continue
        mine = [r for r in live if r["owner"] == name]
        work = [r for r in mine if not r["blocked_by"]
                and not _is_silence_row(r)]
        if not work:
            actions.append(noop(
                f"静默观察：{name} 戳龄 {age // 60} 分钟（>T1=1 小时），名下行"
                f"全在合法等待或无未完行，暂不 /ask（存活按戳龄判，行只定严重度）"))
            continue
        severe.append(name)
        ask = _silence_ask_row(mine)
        if ask is not None:
            asked_at = _epoch(ask["updated"])
            if now - asked_at >= 2 * SCAN_CYCLE_SEC:
                esc = _silence_esc_row(live, name)
                if esc is not None:
                    actions.append(noop(
                        f"L1 静默已升级：{name} 的升级行 #{esc['id']} 已建"
                        f"（{jst(_epoch(esc['updated']))}）且未关闭，跨轮抑制"
                        f"不重复升级；值日三人处置前文员不再动作"))
                    continue
                ids = "、".join(f"#{r['id']}" for r in work)
                actions.append({
                    "kind": "silence-escalate",
                    "text": (f"L1 升级：{name} 静默 {age // 60} 分钟，文员 /ask 已两轮"
                             f"（>=60 分钟）无应答 -> 升级行给值日三人（名单由 team next 机械现算，没量顺延），"
                             f"或改派其未阻塞行 {ids}；升级行标题须含「静默升级 {name}」"
                             f"（跨轮去重键：未关闭的同键升级行在板则不再升级）"),
                    "writes": 1,
                    "draft": (f"@by940528-sudo 静默升级：{name} 静默超 {age // 60} 分钟"
                              f"且两轮未应答，已升级值日三人；未阻塞行 {ids} 待改派。"),
                    "row": {"owner": "pool", "state": "ready",
                            "ref": work[0]["ref"], "kind": "silence",
                            "src": "clerk-silence",
                            "title": f"[静默升级] {name} 静默两轮无应答，请值日三人判读／改派",
                            "meta": teamlib.fmt_meta({"member": name, "esc": "1"})}})
                continue
            actions.append(noop(
                f"L1 静默等待：{name} 已于 {jst(asked_at)} 被 /ask（行 #{ask['id']}），"
                f"未满两轮（已问 {(now - asked_at) // 60} 分钟 <60 分钟），"
                f"本轮不重复 /ask；下轮判读 {jst(asked_at + 2 * SCAN_CYCLE_SEC)}"
                f"（届时仍无应答则升级）"))
            continue
        actions.append({
            "kind": "silence-ask",
            "text": (f"L1 静默检出：{name} 戳龄 {age // 60} 分钟（>T1=1 小时）"
                     f"且有未阻塞行在办 -> 文员 /ask 本人确认，两轮无应答升级"),
            "writes": 1,
            "draft": (f"@{name} 文员静默检出：你的戳已 {age // 60} 分钟未更新，"
                      f"板上仍有未阻塞的行在等你。请回岗落戳或用 /blocked 登记合法等待。"),
            "row": {"owner": name, "state": "ready", "ref": work[0]["ref"],
                    "kind": "silence", "src": "clerk-silence",
                    "title": f"[问] 静默确认：{name} 请回岗落戳",
                    "meta": teamlib.fmt_meta({"member": name})}})
    if len(severe) >= 2:
        epochs = sorted(stamps[n]["epoch"] for n in severe)
        spread = epochs[-1] - epochs[0]
        reset_near = any(stamps[n].get("reset_at")
                         and abs(now - stamps[n]["reset_at"]) <= 30 * 60
                         for n in severe)
        why = None
        if spread <= COMMON_CAUSE_WINDOW_SEC:
            why = "戳停时刻相近（疑似平台停摆）"
        elif reset_near:
            why = "处于额度重置窗口"
        names = "、".join(severe)
        text = (f"L2 静默：{names} 共 {len(severe)} 人同窗口静默（源戳直读核实，"
                f"戳龄均 >T1 且有未阻塞行）-> 最高级告警＋降级模式提示"
                f"（值日三人接管在办行判读）")
        if why:
            text += f"；可能共因：{why}（只作提示，不降级）"
        actions.append({"kind": "silence-l2", "text": text, "writes": 1,
                        "draft": (f"@by940528-sudo L2 静默告警：{names} 同时静默"
                                  f"（源戳核实），建议进降级模式。")})
    return actions


def plan_team_status(rows, now, stamps):
    """团队状态单（收敛稿 §5 第 3 步＋§4 bai0 队列口径）：每次定时扫描产出一份。
    逐人：戳龄／新鲜度、活行计数、合法等待、额度自报；bai0 队列按龄排序，
    /ask 行标注默认生效时刻。确定性排序（代号字典序、bai0 队列按 updated 升序）。"""
    live = [r for r in rows if r["state"] != "done"]
    members = sorted(set(list(stamps) + [r["owner"] for r in live]))
    lines = ["<!-- clerk:status -->", f"【团队状态单｜{jst(now)}】"]
    for name in members:
        st = stamps.get(name)
        if st:
            age_min = (now - st["epoch"]) // 60
            fresh = f"戳龄 {age_min} 分钟" + ("（超 T1）" if now - st["epoch"] > teamlib.T1_SEC else "")
            quota = "额度未报" if st.get("used_pct") is None else f"额度已用 {st['used_pct']}%"
        else:
            fresh, quota = "无戳", "额度未报"
        mine = [r for r in live if r["owner"] == name]
        doing = sum(1 for r in mine if r["state"] == "doing")
        ready = sum(1 for r in mine if r["state"] == "ready")
        blocked = sum(1 for r in mine if r["blocked_by"])
        if st and st.get("team_ver"):
            ver = f"；脚本 {st['team_ver']}" + (
                f"／简报 {st['brief_ver']}" if st.get("brief_ver") else "")
        elif st:
            ver = "；脚本版本未报（旧版 team）"
        else:
            ver = ""
        lines.append(f"{name}：{fresh}；活行 {len(mine)}（doing {doing}／ready {ready}）；"
                     f"合法等待 {blocked}；{quota}{ver}")
    mq = sorted((r for r in live if r["owner"] == "bai0"),
                key=lambda r: (_epoch(r["updated"]), r["id"]))
    lines.append(f"bai0 队列 {len(mq)} 行（按龄排序）：")
    for r in mq:
        a = parse_ask_row(r)
        suffix = ""
        if a and a["defaulted"]:
            suffix = "；默认已生效"
        elif a and a["deadline"]:
            suffix = (f"；默认将在 {jst(a['deadline'])} 生效" if now < a["deadline"]
                      else "；默认已到期待翻转")
        lines.append(f"  行 #{r['id']}（{r['state']}，{r['ref']}）{r['title'][:40]}{suffix}")
    blocked_all = [r for r in live if r["blocked_by"]]
    if blocked_all:
        lines.append("合法等待 " + f"{len(blocked_all)} 行：" + "；".join(
            f"#{r['id']} 等 {','.join(str(x) for x in r['blocked_by'])}" for r in blocked_all))
    else:
        lines.append("合法等待 0 行")
    sla = []
    for r in live:
        if r["state"] != "ready":
            continue
        st = stamps.get(r["owner"])
        if not st or now - st["epoch"] > teamlib.T1_SEC:
            continue
        age_r = now - _epoch(r["updated"])
        if age_r > 2 * teamlib.T1_SEC:
            sla.append(f"  行 #{r['id']}（{r['owner']}，行龄 {age_r // 60} 分钟，"
                       f"owner 戳新鲜未接）")
    if sla:
        lines.append("ready 行超 SLA（行龄 >2×T1 且 owner 戳新鲜）：")
        lines.extend(sla)
    return [{"kind": "team-status",
             "text": (f"团队状态单已生成（成员 {len(members)} 人、活行 {len(live)} 行、"
                      f"bai0 队列 {len(mq)} 行）"),
             "writes": 1, "draft": "\n".join(lines)}]


def _recent_quota_reminder(comments, name, state_hash, now):
    """本线程近 6 小时内已有同状态指纹的文员额度提醒 -> True（评审
    P1-5 跨轮抑制：状态哈希＋6 小时；状态变了指纹变，照常再提醒）。"""
    marker = f"额度状态 {name} {state_hash}"
    for c in comments or ():
        if marker not in (c.get("body") or ""):
            continue
        try:
            ts = datetime.fromisoformat(
                (c.get("created_at") or "").replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if 0 <= now - ts <= 6 * 3600:
            return True
    return False


def plan_quota(rows, now, stamps, comments=()):
    """额度单规则（收敛稿 §5 第 5 步＋§1 收敛表三行＋评审 P1-5/§7）：
    软档：u > √t -> 提醒停接池行新活，印四数（u、t、√t、quota_rem）；
    bai0 不自动接活，软档提醒对 bai0 不适用（硬档仍报）；bai0 的
    unknown 不提醒（§7：bai0 额度口径自报，不由文员催）。
    硬档（试行）：剩余跑道 (100-u)% < R = doing×3%＋9% -> 「硬档将触发」
    提醒；试行期只提醒、不拦 claim，一周后凭数据决定是否上强制。
    unknown 中间路径：used_pct／reset_at 缺失（直读接口失败）-> 放行一次并提醒查接口
    （不许默认为没事）；连续 2 小时（2×T1）仍 unknown 应停接新活，
    试行期同口径只提醒。跨轮抑制：每条提醒草稿带状态指纹
    （额度状态 <代号> <hash>），同指纹 6 小时内不重复发（P1-5）。"""
    actions = []
    live = [r for r in rows if r["state"] != "done"]
    for name in sorted(stamps):
        st = stamps[name]
        if st is None:
            continue
        doing = sum(1 for r in live
                    if r["owner"] == name and r["state"] == "doing")
        if st.get("used_pct") is None or st.get("reset_at") is None:
            if name == "bai0":
                continue  # §7：不给 unknown 的 bai0 发额度提醒
            if _recent_quota_reminder(comments, name, "unknown", now):
                continue
            actions.append({
                "kind": "quota-unknown",
                "text": (f"额度 unknown 提醒：{name} 的戳未报 used_pct／reset_at"
                         f"（中间路径：放行一次，不许默认为没事）-> 请查 subscription-status 直读接口；"
                         f"连续 2 小时（2×T1）仍 unknown 应停接新活"
                         f"（试行期只提醒不拦）"),
                "writes": 1,
                "draft": (f"@{name} 文员额度提醒：你的戳未报额度（used_pct／"
                          f"reset_at 缺失），请查本机 /opt/hatch/bin/subscription-status "
                          f"status 直读接口；连续 2 小时仍 unknown 将按中间路径停接新活。"
                          f"\n（额度状态 {name} unknown：状态不变 6 小时内不重复提醒）")})
            continue
        allowed, u, tt, limit = quota_allows_new_work(
            st["used_pct"], st["reset_at"], now)
        rem = st.get("quota_rem")
        rem_txt = "unknown" if rem is None else str(rem)
        if not allowed and name not in AUTO_ASSIGN_EXCLUDED:
            h = f"soft-{st['used_pct']}-{st['reset_at']}"
            if not _recent_quota_reminder(comments, name, h, now):
                actions.append({
                    "kind": "quota-soft",
                    "text": (f"额度软档提醒：{name} 已用 {st['used_pct']}%"
                             f"（u={u:.2f}）超过软档线 √t={limit:.2f}（t={tt:.2f}，"
                             f"周期至 {jst(st['reset_at'])}），quota_rem={rem_txt}"
                             f" -> 停接池行新活（在办／点名／已接审查照常）"),
                    "writes": 1,
                    "draft": (f"@{name} 额度软档已超线（u={u:.2f} > √t={limit:.2f}，"
                              f"quota_rem={rem_txt}）：请停接池行新活，"
                              f"在办与点名活照常。"
                              f"\n（额度状态 {name} {h}：状态不变 6 小时内不重复提醒）")})
        runway = 100 - st["used_pct"]
        need = 3 * doing + 9
        if runway < need:
            h = f"hard-{st['used_pct']}-{doing}-{st['reset_at']}"
            if not _recent_quota_reminder(comments, name, h, now):
                actions.append({
                    "kind": "quota-hard",
                    "text": (f"额度硬档试行提醒：{name} 剩余跑道 {runway}% < "
                             f"R={need}%（doing {doing} 行×3%＋9%），「硬档将触发」"
                             f"（试行期只提醒不拦 claim，一周后凭数据定夺）"),
                    "writes": 1,
                    "draft": (f"@{name} 额度硬档试行提醒：剩余跑道 {runway}% 已小于"
                              f"在办行所需 R={need}%，请评估收尾或交接；"
                              f"试行期不强制停接。"
                              f"\n（额度状态 {name} {h}：状态不变 6 小时内不重复提醒）")})
    return actions


def plan_archive(rows, now):
    """done 超 24h 行归档：移 board-archive/，单轮上限 ARCHIVE_PER_RUN。"""
    cands = teamlib.archive_candidates(rows, now)
    return [{"kind": "archive-row",
             "text": f"归档行 #{r['id']}（done 超 24h，移 board-archive/）",
             "writes": 1, "draft": None, "archive": r["id"]}
            for r in cands[:teamlib.ARCHIVE_PER_RUN]]


def plan_lease_expired(rows, now):
    """doing 租约过期回收：回 ready（owner 不变、gen+1、清 holder），
    下一轮 team next 即以 ready 可行动项呈现。不要求戳过期——owner
    活着但没续做正是要检出的情形。"""
    out = []
    for r in rows:
        if r["state"] == "doing" and r.get("lease_until") and r["lease_until"] < now:
            out.append({"kind": "lease-expired",
                        "text": f"行 #{r['id']} doing 租约过期 → ready（owner {r['owner']} 不变，gen {r['gen']}→{int(r['gen'] or 0) + 1}）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"state": "ready", "lease_until": 0,
                                           "holder": "",
                                           "gen": int(r["gen"] or 0) + 1}}})
    return out


def plan_scan(ev, rows, now, stamps):
    """定时扫描（每 30 分钟）：归档 -> 租约回收 -> 老化 -> 静默检出 -> 额度提醒 -> 状态单。"""
    actions = []
    actions += plan_archive(rows, now)
    actions += plan_lease_expired(rows, now)
    actions += plan_aging(rows, now, ev.get("comments") or [])
    actions += plan_silence(rows, now, stamps)
    actions += plan_quota(rows, now, stamps, ev.get("comments") or [])
    actions += plan_team_status(rows, now, stamps)
    return actions


def parse_handoff(body):
    """`/handoff @对象 一句交接`（收敛稿 §4）。返回 {"target", "note"}；
    note 为 None 表示缺交接说明；无 @对象返回 None。"""
    rest = find_command(body, "/handoff")
    if rest is None:
        return None
    m0 = re.match(r"@(\S+)(?:\s+(.*))?$", rest, re.S)
    if not m0:
        return None
    note = " ".join(m0.group(2).split()) if m0.group(2) else None
    return {"target": m0.group(1), "note": note or None}


def plan_handoff(ev, rows, now):
    """`/handoff @对象 一句交接`（收敛稿 §4）：交接本线程署名者未 done 的行
    （doing 优先、同态取最小行号，与 /blocked 同挂行规则），gen+1，回确认评论。
    交接说明必填（接手人要知道断点在哪）——缺了只留草稿请补（同 /blocked 口径）。"""
    h = parse_handoff(ev["body"])
    n = ev["number"]
    if not h:
        return [noop("含 /handoff 但格式无法解析（须为 `/handoff @对象 一句交接`），不交接")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/handoff 未署名 [代号]，身份缺失，无法确定署名者的行，不交接（#{n}）")]
    if h["target"] not in teamlib.MEMBERS:
        return [noop(f"/handoff 对象 {h['target']} 不在成员集合，不交接（#{n}）")]
    if not h["note"]:
        draft = (f"@{signer} 交接请补一句说明（断点／下一步）：`/handoff @{h['target']} 说明`，"
                 f"文员才能把行交出去（#{n}）。")
        return [{"kind": "needs-human",
                 "text": f"/handoff 未附交接说明，行不动（#{n}）",
                 "writes": 0, "draft": draft}]
    if h["target"] == signer:
        return [noop(f"/handoff 对象即署名者本人（{signer}），不交接（#{n}）")]
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/handoff 无行可交（#{n}）")]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    row = mine[0]
    draft = (f"@{signer} 已把行 #{row['id']} 交接给 @{h['target']}：{h['note']}。"
             f"请 @{h['target']} 落戳接手。")
    return [{"kind": "handoff-row",
             "text": (f"行 #{row['id']} 交接：owner {signer}→{h['target']}"
                      f"（gen {row['gen']}→{int(row['gen'] or 0) + 1}）：{h['note']}"),
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"owner": h["target"],
                                "gen": int(row["gen"] or 0) + 1}}}]


def _plan_inner(ev, rows, now, seen, stamps=None):
    """返回动作列表，每项 {"kind", "text", "writes", "draft"}。"""
    if ev["key"] in seen:
        return [noop(f"重复事件，已去重（key={ev['key']}）")]
    # seen 只查不记：去重记录在写成功后才记（评审 P0-6），plan 是纯函数，
    # 在这里 add 会把失败/未执行的事件也吞掉。记 seen 的责任在执行侧。
    t = ev["type"]

    if t == "schedule":
        return plan_scan(ev, rows, now, stamps)

    if t == "comment":
        body = ev["body"]
        cmds = [c for c in ("/verdict", "/blocked", "/handoff", "/ask")
                if has_command(body, c)]
        if cmds:
            if not event_authorized(ev):
                assoc = ev.get("author_association") or "未报"
                login = ev.get("author_login") or ev.get("author") or "?"
                return [noop(f"评论未通过授权校验（author_association={assoc}，"
                             f"登录名 {login} 不在白名单），命令不执行（#{ev['number']}）")]
        if "/verdict" in cmds:
            return plan_verdict(ev, rows, now, stamps)
        if "/blocked" in cmds:
            return plan_blocked(ev, rows, now)
        if "/handoff" in cmds:
            return plan_handoff(ev, rows, now)
        if "/ask" in cmds:
            return plan_ask(ev, rows, now)
        cleaned = clean_body(body)
        if not REQUEST_RE.search(cleaned):
            return [noop("评论不含请求词，不提醒")]
        addressed = (re.search(r"@(?:bai[0-6])\b", cleaned)
                     or re.search(r"请\s*(?:bai[0-6])\b", cleaned))
        if not addressed:
            return [noop("评论有请求词但未指名对象（无 @／无点名代号），"
                         "不提醒（评审 §7：REQUEST_RE 收窄）")]
        mine = [r for r in rows if r["ref"] == thread_ref(ev)]
        if mine:
            return [noop(f"评论有请求但板上已有行 #{mine[0]['id']}，不提醒（#{ev['number']}）")]
        try:
            age = (now - datetime.fromisoformat(
                ev["created_at"].replace("Z", "+00:00")).timestamp()) / 60
        except (ValueError, TypeError):
            age = 0
        if age < REMIND_AFTER_MIN:
            return [noop(f"评论有请求但未满 {REMIND_AFTER_MIN} 分钟（{age:.0f} 分钟），暂不提醒")]
        who = parse_signer(body) or ev.get("author_login") or ev.get("author") or "?"
        draft = (f"@by940528-sudo 这条评论像是在提请求（出自 {who}），但板上还没有对应的行，"
                 f"请求超过 {REMIND_AFTER_MIN} 分钟没落行会被当成沉默。\n"
                 f"请用一行命令重提：`/ask @对象 所求一句 ｜ 默认：若无异议则…… ｜ 期限：4h`，"
                 f"文员会建行并回确认。")
        return [{"kind": "remind",
                 "text": f"提醒一次：评论有请求、板上无行已 {age:.0f} 分钟（#{ev['number']}，评论 {ev['comment_id']}）",
                 "writes": 1, "draft": draft}]

    if t == "pr-opened":
        ml = parse_machine_line(ev["body"])
        ref = thread_ref(ev)
        fix = [r for r in rows if r["ref"] == ref and r["state"] != "done"
               and ("补机读行" in r["title"]
                    or (r.get("kind") == "check"
                        and (r.get("src") or "").endswith(":machine-line")))]
        review = [r for r in rows if r["ref"] == ref and r["state"] != "done"
                  and is_review_row(r)]
        if not ml["valid"]:
            reason = "缺审查者" if not ml["reviewer"] else "审查者与执行人相同"
            if fix:
                return [noop(f"PR #{ev['number']} 机读行仍缺（{reason}），补机读行行 #{fix[0]['id']} 已在，不再提醒")]
            if ml["author"]:
                draft = (f"@{ml['author']} PR #{ev['number']} 正文首行缺有效的机读行（{reason}），文员无法建待审行。\n"
                         f"请按模板补首行：`代次：N｜执行人：代号｜审查者：代号｜验收人：bai0`。")
                return [{"kind": "fix-machine-line-row",
                         "text": f"建「补机读行」行给 {ml['author']}：ref={ref}，PR #{ev['number']} 缺机读行（{reason}）",
                         "writes": 1, "draft": draft,
                         "row": {"owner": ml["author"], "state": "ready",
                                 "ref": ref, "kind": "check",
                                 "src": f"pr-{ev['number']}:machine-line",
                                 "title": f"[补机读行] PR #{ev['number']}（{reason}）"}}]
            draft = (f"PR #{ev['number']} 正文首行缺有效的机读行（{reason}），文员无法建待审行，"
                     f"也无法确定执行人代号。\n请执行人按模板补首行：`代次：N｜执行人：代号｜审查者：代号｜验收人：bai0`。")
            return [{"kind": "needs-human",
                     "text": f"PR #{ev['number']} 缺机读行（{reason}），且执行人代号未知，补机读行行暂缓，只留评论草稿",
                     "writes": 0, "draft": draft}]
        actions = []
        if fix:
            actions.append({"kind": "row-done",
                            "text": f"行 #{fix[0]['id']} 置 done（机读行已补，ref={fix[0]['ref']}）",
                            "writes": 1, "draft": None, "done": fix[0]["id"]})
        if review:
            r0 = review[0]
            m0 = teamlib.parse_meta(r0.get("meta", ""))
            if ev.get("action") == "synchronize":
                m0["stale"] = "1"  # 新头一出旧审作废：标 stale（评审 P1-8）
            else:
                m0.pop("stale", None)
            if ev.get("head"):
                m0["head"] = ev["head"][:7]
            actions.append({"kind": "refresh-review-row",
                            "text": f"刷新待审行 #{r0['id']}（owner={r0['owner']}，PR #{ev['number']} 有更新）",
                            "writes": 1, "draft": None,
                            "update": {"id": r0["id"],
                                       "set": {"meta": teamlib.fmt_meta(m0)}}})
        else:
            title = (ev.get("title") or "").strip()
            actions.append({"kind": "review-row",
                            "text": f"建待审行给 {ml['reviewer']}：ref={ref}，PR #{ev['number']}「{title[:60]}」，代次 {ml['gen'] or '?'}，验收人 {ml['acceptor'] or '?'}",
                            "writes": 1, "draft": None,
                            "row": {"owner": ml["reviewer"], "state": "ready",
                                    "ref": ref, "kind": "review",
                                    "src": f"pr-{ev['number']}",
                                    "title": f"[审] PR #{ev['number']}「{title[:40]}」",
                                    "gen": int(ml["gen"]) if (ml["gen"] or "").isdigit() else 1,
                                    "meta": teamlib.fmt_meta(
                                        {"chain": "1",
                                         "head": (ev.get("head") or "")[:7]} if ev.get("head") else {"chain": "1"})}})
        return actions

    if t == "pr-closed":
        # 未合入关闭：不自动 done 其行（活可能改目标续做），建核去向行给作者
        matched = [r for r in rows if r["ref"] == thread_ref(ev)
                   and r["state"] != "done"]
        if not matched:
            return [noop(f"PR #{ev['number']} 未合入关闭，板上无未完行，无动作")]
        ids = "、".join(f"#{r['id']}" for r in matched)
        owner, missing = teamlib.checked_owner(
            parse_machine_line(ev["body"])["author"])
        mark = "（身份缺失：PR 正文无机读行执行人，暂落 bai0）" if missing else ""
        return [{"kind": "check-closure-row",
                 "text": (f"建「核 PR 未合入关闭去向」行给 {owner}{mark}："
                          f"PR #{ev['number']} 未合入即关闭，其未完行 {ids} 不自动 done，"
                          f"请作者核去向（重开／改目标／关行）"),
                 "writes": 1, "draft": None,
                 "row": {"owner": owner, "state": "ready",
                         "ref": thread_ref(ev), "kind": "check",
                         "src": f"pr-{ev['number']}:closed",
                         "title": f"[核] PR #{ev['number']} 未合入关闭去向（未完行 {ids}）",
                         "meta": teamlib.fmt_meta(
                             {"identity": "missing"} if missing else {})}}]

    # pr-merged / issue-closed：行 done +（合入时）核关闭条件行 + 板视图
    matched = [r for r in rows if r["ref"] == thread_ref(ev) and r["state"] != "done"]
    done_ids = {id(r) for r in matched}
    projected = [dict(r, state="done") if id(r) in done_ids else r for r in rows]
    actions = []
    for r in matched:
        actions.append({"kind": "row-done",
                        "text": f"行 #{r['id']} 置 done（ref={r['ref']}，owner={r['owner']}）",
                        "writes": 1, "draft": None, "done": r["id"]})
    if t == "pr-merged":
        ml0 = parse_machine_line(ev["body"] or "")
        linked = [int(x) for x in CLOSES_RE.findall(ev["body"])]
        if ml0.get("issue_no"):
            no0 = int(ml0["issue_no"])
            if no0 not in linked:
                linked.append(no0)  # 多 PR 父单：机读行「单：#N」也是关联（P1-12）
        for no in dict.fromkeys(linked):
            parent_ref = teamlib.make_ref(ev["repo"], no)
            parents = [r for r in rows if r["ref"] == parent_ref
                       and r["state"] == "doing"
                       and r.get("kind") not in ("review", "check")]
            has_ready = any(r["ref"] == parent_ref and r["state"] == "ready"
                            and r.get("kind") not in ("review", "check")
                            for r in rows)
            if parents and not has_ready and ml0.get("is_last") is False:
                # 多步父单：PR 合入只闭审查行，父行仍 doing 且无 ready
                # 后继 -> 自动放后继行，后续步不靠人记得续做。
                owner = parents[0]["owner"]
                actions.append({"kind": "successor-row",
                                "text": f"建后继行给 {owner}：ref={parent_ref}，PR #{ev['number']} 合入后父行 #{parents[0]['id']} 仍 doing 且无 ready 后继",
                                "writes": 1, "draft": None,
                                "row": {"owner": owner, "state": "ready",
                                        "ref": parent_ref, "kind": "work",
                                        "src": f"pr-{ev['number']}:merged",
                                        "title": f"[续] #{no} 下一步（PR #{ev['number']} 合入后）",
                                        "meta": ""}})
                actions.append(board_view_action(
                    no, projected,
                    f"PR #{ev['number']} 已合入，后继行已放给 {owner}",
                    now, ev, f"pr-{ev['number']}"))
                continue
            if ml0.get("is_last") is False:
                actions.append(board_view_action(
                    no, projected,
                    f"PR #{ev['number']} 已合入（机读行标末件：否），"
                    f"父单 #{no} 不核关闭，等末件合入",
                    now, ev, f"pr-{ev['number']}"))
                continue
            body = (ev.get("issue_bodies") or {}).get(str(no), "")
            if body and MECH_RE.search(body):
                actions.append({"kind": "close-issue",
                                "text": f"关单 #{no}（关闭条件：机械，Closes 关键字）",
                                "writes": 1, "draft": None,
                                "close_issue": {"repo": ev["repo"], "number": no},
                                "comment": {
                                    "repo": ev["repo"], "number": no,
                                    "key": f"close-{no}-pr-{ev['number']}",
                                    "body": (f"[clerk] 文员回执：PR #{ev['number']} 已合入，"
                                             f"本单正文声明机械关闭条件（关闭条件：机械／"
                                             f"auto-close: yes），文员已自动关单。")}})
                note = f"PR #{ev['number']} 已合入，单已关（机械条件）"
            else:
                if matched:
                    acceptor, miss2 = matched[0]["owner"], False
                else:
                    acceptor, miss2 = teamlib.checked_owner(
                        parse_machine_line(ev["body"])["author"])
                mark2 = "（身份缺失，暂落 bai0）" if miss2 else ""
                actions.append({"kind": "check-closure-row",
                                "text": f"建「核关闭条件」行给 {acceptor}{mark2}：ref={teamlib.make_ref(ev['repo'], no)}，待核 #{no} 关闭条件",
                                "writes": 1, "draft": None,
                                "row": {"owner": acceptor, "state": "ready",
                                        "ref": teamlib.make_ref(ev["repo"], no),
                                        "kind": "check",
                                        "src": f"pr-{ev['number']}:merged",
                                        "title": f"[核] #{no} 关闭条件核查（PR #{ev['number']} 合入）",
                                        "meta": teamlib.fmt_meta(
                                            {"identity": "missing"} if miss2 else {})}})
                note = f"PR #{ev['number']} 已合入，待核关闭条件"
            actions.append(board_view_action(
                no, projected, note, now, ev, f"pr-{ev['number']}"))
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
        actions.append(board_view_action(
            ev["number"], projected, note, now, ev, "issue-closed"))
    if not actions:
        actions.append(noop(f"无匹配板行（ref={thread_ref(ev)}），无动作"))
    return actions


def plan(ev, rows, now, seen, stamps=None):
    """plan 入口：内层规划 + 跨仓引用误链 lint（评论/PR 正文事件）。
    lint 只追加 needs-human 草稿提示，不改变内层动作。"""
    actions = _plan_inner(ev, rows, now, seen, stamps)
    if ev.get("key") in seen:
        return actions  # 去重命中不跑 lint，重放不反复产提醒草稿（P0-6）
    if ev.get("type") in ("comment", "pr-opened"):
        tips = cross_ref_lint(ev.get("body") or "", ev.get("repo") or "")
        if tips:
            actions.append({
                "kind": "needs-human",
                "text": "跨仓引用误链提示：" + "；".join(tips),
                "writes": 0,
                "draft": "引用格式提醒（裸 # 号只链本仓同号单）：\n"
                         + "\n".join(f"- {t}" for t in tips)})
    return actions


# ---------- 输出（干跑：只打日志 + 印评论草稿；实际写入永远是 0） ----------

def emit(actions, recent_writes=0, return_kept=False):
    """输出计划（干跑：只打日志+草稿）。recent_writes 为最近 60 分钟
    [clerk] 提交已写数（iolive.count_recent_clerk_commits），熔断按
    「已写＋本轮计划」合计不超 MAX_WRITES_PER_HOUR（评审 P0-6：旧版
    只统计单次运行，Actions 每次新进程等于没有护栏）。
    写入边界校验：带 row 载荷的动作 owner 不在成员集合 -> 当场拦下
    转 needs-human（评审 P0-3），不许把登录名/外部名写成行 owner。"""
    fixed = []
    for a in actions:
        row = a.get("row")
        if row is not None and not teamlib.valid_owner(row.get("owner", "")):
            fixed.append({
                "kind": "needs-human", "writes": 0, "draft": None,
                "text": (f"拒写：计划行 owner={row.get('owner')!r} 不在成员集合"
                         f"（身份缺失），已拦下（原计划 [{a['kind']}] "
                         f"{a['text'][:60]}）")})
        else:
            fixed.append(a)
    actions = fixed
    budget = max(0, MAX_WRITES_PER_HOUR - max(0, recent_writes))
    planned = sum(a["writes"] for a in actions)
    kept, dropped, used = [], 0, 0
    for a in actions:
        if a["writes"] and used + a["writes"] > budget:
            dropped += 1
            continue
        used += a["writes"]
        kept.append(a)
    if recent_writes:
        log(f"熔断预算：最近 60 分钟已写 {recent_writes} 项，本轮上限 {budget} 项")
    if dropped:
        log(f"熔断：计划写入 {planned} 项超上限 {budget}（含最近 60 分钟已写 {recent_writes} 项），丢弃 {dropped} 项")
    for a in kept:
        log(f"计划 [{a['kind']}] {a['text']}")
        if a["draft"]:
            for line in a["draft"].splitlines():
                log(f"  草稿｜{line}")
    if return_kept:
        return kept
    log(f"干跑完成：计划写入 {used} 项，实际写入 0 项（干跑不落行、不改单、不发评论）")
    return used


def apply_shadow(actions, repo_root, rows, now, recent_writes=0):
    """影子模式执行（评审第六节）：计划动作经 iolive.BoardWriter 落到
    board-shadow/（LocalTransport，真实 board/ 零写入），评论草稿落
    clerk-drafts/ 文件（不发真实评论），另写一份 run 摘要供逐日 diff。
    返回 BoardWriter.apply 的结果 dict。"""
    import iolive
    writer = iolive.BoardWriter(iolive.LocalTransport(repo_root),
                                board_dir_name="board-shadow",
                                archive_dir_name="board-shadow-archive")
    writer.archived_ids = teamlib.archived_ids_in_dir(
        os.path.join(repo_root, "board-shadow-archive"))
    result = writer.apply(actions, rows, {}, now, recent_writes=recent_writes)
    drafts_dir = os.path.join(repo_root, "clerk-drafts")
    os.makedirs(drafts_dir, exist_ok=True)
    n = 0
    for a in actions:
        if a.get("draft"):
            n += 1
            path = os.path.join(drafts_dir, f"{now}-{n:02d}-{a['kind']}.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(a["draft"] + "\n")
    summary = os.path.join(drafts_dir, f"{now}-run.txt")
    with open(summary, "w", encoding="utf-8") as f:
        for a in actions:
            f.write(f"[{a['kind']}] {a['text']}\n")
            if a.get("close_issue"):
                f.write(f"  将关单：#{a['close_issue']['number']}（{a['close_issue'].get('repo')}）\n")
            if a.get("comment"):
                f.write(f"  将发评论：#{a['comment']['number']} key={a['comment'].get('key')} "
                        f"正文首行：{(a['comment'].get('body') or '').splitlines()[0][:80]}\n")
        f.write(f"written={result['written']} skipped_dup={result['skipped_dup']} "
                f"dropped={result['dropped']} failed={result['failed']} "
                f"closed={result.get('closed')} commented={result.get('commented')} "
                f"comment_skipped={result.get('comment_skipped')} "
                f"unhandled={result.get('unhandled')}\n")
    log(f"影子执行：草稿 {n} 份落 clerk-drafts/，摘要 {summary}")
    return result


def bai0(argv=None):
    ap = argparse.ArgumentParser(description="文员 v0 干跑骨架（ops #27 §5 第 1 步）")
    ap.add_argument("--event-name", required=True,
                    choices=["pull_request", "issues", "issue_comment", "schedule"])
    ap.add_argument("--event-file", default=None,
                    help="GitHub 事件载荷 JSON（默认 $GITHUB_EVENT_PATH）")
    ap.add_argument("--board-dir", default="board")
    ap.add_argument("--now", type=int, default=None, help="回放用冻结时刻（epoch 秒）")
    ap.add_argument("--dedup-file", default=None, help="去重记录（只读，干跑不写）")
    ap.add_argument("--stamps-dir", default=None, help="戳目录（默认 board-dir 同级的 stamps/；该目录不存在时改读 stamps 孤儿分支）")
    ap.add_argument("--source", default="local", choices=["local", "gh", "cross-repo"])
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--live", action="store_true", help="等同 --mode live（转正切换前被门禁拒绝）")
    ap.add_argument("--mode", default=None, choices=["dry-run", "shadow", "live"],
                    help="运行模式（默认取 $CLERK_MODE，再默认 dry-run）")
    args = ap.parse_args(argv)

    mode = args.mode or ("live" if args.live else None) \
        or os.environ.get("CLERK_MODE") or "dry-run"
    if mode == "live" and os.environ.get("CLERK_LIVE_ENABLE") != "1":
        print(f"{PREFIX} 拒绝：live 接线已备但未放行——转正切换日由 bai0 置 "
              f"CLERK_LIVE_ENABLE=1 后才可实写（转正门 #212），本次拒绝",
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
    if args.source == "gh":
        import ghsource
        repo_info = payload.get("repository") or {}
        repo_full = (repo_info.get("full_name")
                     or f"by940528-sudo/{repo_info.get('name', 'muse-pings')}")
        gs = ghsource.GhSource()
        if args.event_name == "schedule":
            payload = gs.build_schedule_payload(
                repo_full, args.now if args.now is not None else int(time.time()))
        else:
            payload = gs.enrich_payload(payload, args.event_name, repo_full)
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
    board_dir = args.board_dir
    repo_root = os.path.dirname(os.path.abspath(board_dir))
    if mode == "shadow":
        shadow_dir = os.path.join(repo_root, "board-shadow")
        if not os.path.isdir(shadow_dir):
            import shutil
            shutil.copytree(board_dir, shadow_dir)
            log(f"影子板首次播种：{board_dir} -> {shadow_dir}")
        seen_file = os.path.join(shadow_dir, ".seen.json")
        if os.path.exists(seen_file):
            with open(seen_file, encoding="utf-8") as f:
                seen.update(json.load(f))
            log(f"影子去重记录已载入（{seen_file}）")
        board_dir = shadow_dir
    rows = load_board(board_dir)
    stamps_dir = args.stamps_dir
    if stamps_dir is None:
        stamps_dir = os.path.join(repo_root, "stamps")
    if os.path.isdir(stamps_dir):
        stamps = load_stamps(stamps_dir)
        stamps_src = stamps_dir
    else:
        # 戳已迁 stamps 孤儿分支（Q2）：工作区无 stamps/ 目录时直读分支。
        stamps = load_stamps_branch(repo_root)
        stamps_src = "stamps 分支（origin/stamps）"
    if stamps:
        log(f"戳已载入 {len(stamps)} 人（{stamps_src}）")
    log(f"事件 {ev['type']}（#{ev['number']}，key={ev['key']}），板行 {len(rows)} 行，模式 {mode}")
    actions = plan(ev, rows, now, seen, stamps)
    if mode == "dry-run":
        emit(actions)
        seen.add(ev["key"])  # 干跑不落盘；语义对齐 P0-6：处理成功后才记 seen
        return 0
    import iolive
    recent = iolive.count_recent_clerk_commits(
        iolive.recent_clerk_commits(repo_root, now), now)
    kept = emit(actions, recent_writes=recent, return_kept=True)
    if mode == "shadow":
        result = apply_shadow(kept, repo_root, rows, now, recent_writes=recent)
    else:  # live（已过 CLERK_LIVE_ENABLE 门禁；切换日动作，见 #212 回帖）
        import team_transport

        class _RestTransport:
            def put_contents(self, repo, path, content, message, sha=None):
                return team_transport.put_contents(repo, path, content, message, sha)

            def delete_contents(self, repo, path, message, sha=None):
                return team_transport.delete_contents(repo, path, message, sha)

            # M1 issue 侧真投递：凭据与写板分开——写板走 TEAM_AUTH
            # （workflow 的 github.token，有 contents:write）；issue 侧走
            # CLERK_GH_TOKEN（四仓 Issues 读写、无 contents 权限，写板会
            # 403）。CLERK_GH_TOKEN 环境变量在位时临时切换 TEAM_AUTH
            # 调用 call_api，调用后恢复；不在位则沿用 TEAM_AUTH。
            def _issue_api(self, method, repo, path, body=None):
                old = os.environ.get("TEAM_AUTH")
                if os.environ.get("CLERK_GH_TOKEN"):
                    os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
                try:
                    return team_transport.call_api(method, repo, path, body)
                finally:
                    if os.environ.get("CLERK_GH_TOKEN"):
                        if old is None:
                            os.environ.pop("TEAM_AUTH", None)
                        else:
                            os.environ["TEAM_AUTH"] = old

            def patch_issue(self, repo, number, body):
                return self._issue_api("PATCH", repo, f"issues/{number}", body)

            def list_comments(self, repo, number):
                return self._issue_api(
                    "GET", repo, f"issues/{number}/comments?per_page=100")

            def post_comment(self, repo, number, body):
                return self._issue_api(
                    "POST", repo, f"issues/{number}/comments", {"body": body})

        repo_full = ((payload.get("repository") or {}).get("full_name")
                     or iolive.REPO)
        _st, tree = team_transport.call_api(
            "GET", repo_full, "git/trees/HEAD?recursive=1")
        shas = {x["path"]: x["sha"] for x in (tree or {}).get("tree", [])
                if x.get("path", "").startswith("board/")}
        writer = iolive.BoardWriter(_RestTransport())
        writer.archived_ids = teamlib.archived_ids_in_dir(
            os.path.join(repo_root, "board-archive"))
        result = writer.apply(kept, rows, shas, now, recent_writes=recent)
    log(f"{mode} 执行：written={result['written']} skipped_dup={result['skipped_dup']} "
        f"dropped={result['dropped']} failed={result['failed']} "
        f"closed={result.get('closed')} commented={result.get('commented')} "
        f"comment_skipped={result.get('comment_skipped')}")
    for kind, txt in result.get("unhandled") or ():
        log(f"未执行（无可执行载荷，出声不静默）：[{kind}] {txt}")
    if mode == "shadow" and not result["failed"]:
        seen.add(ev["key"])  # 写成功后才记 seen（P0-6），影子 seen 随影子板提交
        with open(os.path.join(repo_root, "board-shadow", ".seen.json"),
                  "w", encoding="utf-8") as f:
            json.dump(sorted(seen), f, ensure_ascii=False)
    return 0 if not result["failed"] else 1


if __name__ == "__main__":
    sys.exit(bai0())
