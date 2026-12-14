#!/usr/bin/env python3
"""clerk -- 文员干跑（ops #27 收敛稿 §5 第 1-3 步）。

第 1 步：PR 合入 -> 行 done / 核关闭条件行；单据关闭 -> 行 done；
板视图自动首行。第 2 步（请求与审查链）：PR 开出／更新 -> 待审行（读机读行，
缺机读行则建「补机读行」行，提示进 meta.note）；评论 /verdict -> 一审通过即
终审、转合入行给审查者（审查者本人合入），打回行回作者；评论 /ask ->
建行，确认文本进新行 meta.note。
第 3 步（老化与告警）：评论 /blocked -> 合法等待登记（行 blocked_by＋对象，
到期动作记入计划文本）。定时扫描已启用老化：
/ask 到期默认生效翻转。定时扫描已启用静默检出（戳龄超阈值——戳内预定间隔＋15 分钟宽限、
无间隔字段回退 T1——即落问行，源戳直读核实，/ask 两轮无应答升级落池行）。评论 /handoff -> 交接本线程
署名者未 done 的行给对象（gen+1，交接说明必填）。
第 5 步（机械记账，ops#83 [T2]）：M10 轮次机械计数——/verdict 打回
自动累加审查行 meta.rounds 并发轮次账评论到关联单（异议往返／改派
重开走 /round 声明、工具计数落账），已用=2 落池行调和、>=3 落
decide 行进池裁；跨仓 PR 的 /verdict changes 与 /round 由对账侧
评论扫描同口径计轮（plan_xrepo_rounds，C5 T1 板行 1729，旧 S5
边界已出清）。M11 状态块免手工——单据与 PR 首帖状态块（B 档：
一句叙事＋板行指针）由文员在事件与 schedule 对账时自动维护，
保留人工叙事句、只更新板行指针与轮次栏，缺块自动插入（纯函数
在 bookkeep.py，写入侧 iolive PATCH 前重读正文再拼防覆盖）。
墙钟预算（C5 T2，板行 1729）：定时扫描按开单时刻与大小类机械
判定 50%/100%/次日升 bai0 并自动落行（plan_wallclock_scan，
纯判定在 mech.wallclock_stage）。
机械化三件（板行 1187）：轻单 1/3 抽查哈希判定
（by940528-sudo/muse-ops#211 之 2.5）、状态块首行板况自动刷新
（by940528-sudo/muse-ops#212 之 3.1，并入 M11）、复盘计数校验
报告（同单 3.5）；纯函数在 mech.py，全挂定时轮询扫描、不依赖
事件触发（与只留轮询同向，by940528-sudo/muse-ops#209）。
第 4 步（跨仓对账，M7）：定时扫描加一段对账——其余仓（注册表全仓，
teamlib.REPO_REGISTRY）无本仓事件可达，改由 xrepos 每轮只读
列现状与活板对账：开放 PR 缺审查行的补建池子审查行；已合入 PR 关联到
声明机械关闭条件的同仓单据，走第 1 步同款关单＋回执。2026-12-11 起
muse-pings 本仓亦入对账（只补开放 PR 的审查行）：本仓事件轮曾静默
丢行且无重试（熔断丢弃，PR #40/#41/#42/#44），对账兜底补缺；本仓
合入关单仍走事件链第 1 步，不由对账代关。跨仓事件转发不做（旧桩
已删），对账只补缺、不覆盖人工已处理状态。
同段含 ops#84 B：muse-ops 开放 Issue 建单超 2h 仍无对应 ref 板行
（仅 T0 后新建、总单/档案豁免）建 kind=check 池行。
事件与动作分离；事件源与动作分离。

运行模式（--mode / $CLERK_MODE）：workflow 自动事件默认 live 且置
CLERK_LIVE_ENABLE=1，真写板行／关单／回执评论（iolive.BoardWriter＋
REST 传输）；本地无 --mode/$CLERK_MODE 时默认 dry-run。--dry-run 旗标
强制 dry-run（覆盖 $CLERK_MODE/--mode/--live）：零写入，只输出带
[clerk] 前缀的日志与草稿。shadow：计划经 iolive 落到 board-shadow/、
草稿落 clerk-drafts/，真实 board/ 与真实评论零写入，供逐日 diff。
live 仍须 CLERK_LIVE_ENABLE=1，未置一律拒绝（退出码 2）。
needs-human 不是日志草稿：live/shadow 下经 BoardWriter 真建板行给
收件人（kind=ask、src 去重键、draft 进 meta.note），失败进 failed。
- 幂等：去重键 = ref + 事件类型（评论事件另加评论 id）。去重记录只读，
  干跑不写（见 --dedup-file）；plan 只查 seen 不记 seen——记录在写成功
  后才落（外部评审 P0-6）；live 幂等另靠板上判据（新行 src=来源评论
  id，已存在不重建，见 iolive.py）。
- 不设写入上限（2026-12-11 删熔断，用户亲示）：旧版每小时 20 项
  熔断按 [clerk] 提交数计数、超额只记日志并静默丢弃——归档一轮
  双倍计数即吃光额度，待审行被饿死且无从察觉。计划有几项写几项，
  失败走 iolive 的 failed 出声＋整轮分级退出（B 方案）。
  计轮动作组（B2 的 group 标记）随之整组执行、不再被熔断拆散
  丢弃——B2「整组保留」由不设上限直接满足。
- 事件源（外部评审 P0-1）：真实载荷没有 comments/issue_bodies 字段；
  --source gh 时由 ghsource.GhSource 只读 API 补齐（近 N 小时评论、
  单据正文、PR 当前头），输出与夹具同形，plan 不感知来源。
- 身份与授权（外部评审 P0-3/P0-5）：成员身份只来自机读行「执行人」
  与评论署名 [代号]，GitHub 登录名（全队同一账号）不当身份；取不到
  落 bai0/pool 并标「身份缺失」；owner 合法性计划层现算成员闸先拦
  （拦下转 needs-human 真投递给 pool），iolive 写入边界形状回退兜底。
  评论命令入口先验 author_association 或登录名白名单。
- 只做机械事：关闭条件是否为“机械”，只认单据正文里的一行声明
  （`关闭条件：机械` 或 `auto-close: yes`）；没声明的一律走人工核查。
  M8 三段化（ops#82）：建核关闭条件行时按正文「证据／转交／判断」
  三段拆分呈现（teamlib.closure_section_owners）——机械可判段标文员
  判、不可判段明示归验收人，解析不到三段明示未结构化归验收人，
  三段归属记入行 meta（closure_*）；不静默、不代判判断段。
  有 dev 的仓（注册表 base=dev 者）团队合入 dev 而非默认分支，GitHub
  原生 Closes 关键字在合入时不生效；无 dev 的仓（注册表
  base=main 者，直合 main）虽合入默认分支，关单也统一由文员机械处理（保幂等
  与回执），故 Closes 一律由文员处理（v2 §3.2）。
- 防回环：跳过机器人（github-actions[bot]）与 [clerk] 开头的评论。
- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充，ops #27 评论
  7560445706）：`quota_allows_new_work` 与 `auto_assign_eligible` 是纯函数，
  已随该补充先行落地（回放测试 D 组覆盖）；claim 门禁与自动指派的接线
  属后续步骤，不属 v0 干跑范围——v0 不调用它们。

Phase 3 斜杠命令（by940528-sudo/muse-ops#302，设计 §5/§9）：
/hold 暂停（meta hold，derive 义务 suspended、回收跳过）、/ready
恢复、/close 销行关单、/handoff 回池（@对象 交接保留）、/done
human: 落痕（derive human 谓词求值）。命令与义务变更对应表见
plan_hold 上方留档段。

事件范围：workflow 自动运行只有 schedule 定时轮询（ops#209）；
schedule 轮带跨仓对账（第 4 步，覆盖全仓的 PR 与关联单；本仓
只补开放 PR 的审查行）与斜杠命令扫描（近 3 小时评论，
plan_slash_scan：muse-pings 本仓现行四命令＋五命令、muse-ops
开放单与全仓开放 PR 只五命令，复用快照评论零新增 REST）。
pull_request／issues／issue_comment 事件型保留供本地回放。
transfer 暂存区（ops#87）：schedule 轮另扫 transfer/，按文件名内嵌的
JST 时间戳加 48 小时判过期，过期文件计划删除（iolive 执行，影子模式
只模拟不真删）；README 永不清，命名不合规不删、只出声提醒。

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
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402  仓根共享库：Row/ref/戳/额度/JST 唯一正本
import bookkeep  # noqa: E402  同目录：M10/M11 机械记账纯函数
import mech  # noqa: E402  同目录：文员机械化三件纯函数（板行 1187）
import ghsource  # noqa: E402  linked_issue_numbers 唯一正本
import iolive  # noqa: E402  执行层 BoardWriter（影子/真写）
import xrepos  # noqa: E402  跨仓快照源；仓清单正本在 teamlib.REPO_REGISTRY

PREFIX = "[clerk]"
JST = teamlib.JST

MECH_RE = re.compile(r"关闭条件\s*[:：]\s*机械|auto-close\s*:\s*yes", re.I)
T1_SEC = teamlib.T1_SEC  # 戳新鲜判据（teamlib 常量，唯一正本）

MACHINE_RE = {
    "gen": re.compile(r"代次\s*[:：]\s*(\d+)"),
    "author": re.compile(r"执行人\s*[:：]\s*([^\s｜|]+)"),
    "reviewer": re.compile(r"审查者\s*[:：]\s*([^\s｜|]+)"),
    "acceptor": re.compile(r"验收人\s*[:：]\s*([^\s｜|]+)"),
    "tier": re.compile(r"档位\s*[:：]\s*(小|中|大)"),
    "issue_no": re.compile(r"(?:^|[｜|])\s*单\s*[:：]\s*#?(\d+)"),  # 锚定字段首，「清单：」子串不认（B4）
    "is_last": re.compile(r"末件\s*[:：]\s*(是|否)"),
}
SIGNER_RE = re.compile(r"^\[\s*(" + teamlib.MEMBER_SHAPE + r")\b")
_SIGNER_PREFIX_RE = re.compile(
    r"^\[\s*(?:" + teamlib.MEMBER_SHAPE + r")[^\]]*\]\s*")
VERDICT_REST_RE = re.compile(
    r"^(approve-final|approve|changes)(?:@([0-9a-f]{7,40}))?\s*(?:[｜|]\s*)?(.*)$")
BLOCKED_OBJ_RE = re.compile(r"^@?(" + teamlib.MEMBER_SHAPE + r"|#?\d+)$")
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
# 不带 #，同仓才裸 #N。本 lint 产 needs-human 行提示作者，不拦不改原文。

# 别名表由仓注册表派生（teamlib.REPO_REGISTRY 单一正本）：全名与
# ref 短名各一份，muse-trpg 另有大写短名 TRPG（正则不分大小写，
# 短名 trpg 已覆盖）。
REPO_ALIASES = {}
for _name, _short, _base in teamlib.REPO_REGISTRY:
    REPO_ALIASES[_name.lower()] = _name
    REPO_ALIASES[_short] = _name
_CROSS_REF_RE = re.compile(
    r"(?<![\w/-])("
    + "|".join(re.escape(a) for a in
               sorted(REPO_ALIASES, key=len, reverse=True))
    + r")\b[^\n#]{0,12}?#(\d+)", re.I)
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


def log(msg):
    print(f"{PREFIX} {msg}", flush=True)


def emit_rest_counts(repo_root, ev_type, mode, now):
    """REST 打点计数捎带（by940528-sudo/muse-ops#437 行 A）：计数
    在 team_transport 收口纯本地完成（零新增 REST），本函数只读
    进程内快照。每轮打结构化日志行 REST_COUNTS；schedule live 轮
    另把 metrics/rest-clerk.json 随轮写回仓（Contents API，凭据
    走写板同路 github.token 不占共享池；事件轮不落文件防提交
    刷屏，其计数只进日志、汇总侧记残差，PR 未决点已披露）。
    写回自身的 GET sha＋PUT 两次调用预记进桶（actions-token
    身份），计数不漏报。凭据身份已在桶键前缀区分（clerk-pat
    在共享池、actions-token 不在）。任何失败只记日志，不拖垮
    文员轮次。"""
    try:
        import team_transport
        snap = team_transport.snapshot_counts()
    except Exception as e:
        log(f"REST 打点快照读取失败（{type(e).__name__}: {e}），本轮不捎带")
        return None
    doc = {"generated_at": now, "source": "clerk", "event": ev_type,
           "mode": mode, "buckets": snap["buckets"],
           "total": snap["total"], "last_used": snap["last_used"],
           "last_remaining": snap["last_remaining"],
           # GraphQL 池单列（by940528-sudo/muse-ops#452 挪池），不进 REST total/分桶
           "graphql_total": snap.get("graphql_total", 0)}
    if ev_type == "schedule" and mode == "live":
        # 预记写回自身两次调用（GET sha＋PUT，actions-token 身份）
        for key in ("actions-token|GET contents/{path}@muse-pings",
                    "actions-token|PUT contents/{path}@muse-pings"):
            doc["buckets"][key] = doc["buckets"].get(key, 0) + 1
        doc["total"] += 2
        text = json.dumps(doc, ensure_ascii=False, sort_keys=True) + "\n"
        try:
            path = os.path.join(repo_root, "metrics", "rest-clerk.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            log(f"REST 打点文件写入失败（{e}），本轮只留日志行")
        try:
            import team_transport
            repo = os.environ.get("GITHUB_REPOSITORY",
                                  "by940528-sudo/muse-pings")
            _st, sha = team_transport.get_sha(repo, "metrics/rest-clerk.json")
            status, _data = team_transport.put_contents(
                repo, "metrics/rest-clerk.json", text,
                "[clerk] rest counts schedule (ops#437)", sha)
            if status not in (200, 201):
                log(f"REST 打点写回仓失败 status={status}，本轮只留日志行")
        except Exception as e:
            log(f"REST 打点写回仓异常（{type(e).__name__}: {e}），"
                "本轮只留日志行")
    log("REST_COUNTS " + json.dumps(doc, ensure_ascii=False,
                                    sort_keys=True))
    return doc


def jst(ts):
    return datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d %H:%M JST")


def noop(text):
    return {"kind": "noop", "text": text, "writes": 0, "draft": None}


# 评审链驱动开关（by940528-sudo/muse-ops#297）：derive 档文员不再
# 预落待审/返工/复审/CI 返工/审查升级行，义务由 derive 派生进
# 收件箱与池（认领时 team claim <ref> 落租约行）；legacy 档为回滚
# 路径，旧落行判读全保留（删旧归 2D）。判读正本 teamlib。
REVIEW_CHAIN_ROW_KINDS = frozenset({
    "review-row", "rework-row", "rereview-row", "ci-rework-row",
    "review-esc-row"})


def review_chain_mode():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return teamlib.review_chain_mode(root)


B_PROPOSAL_SRC_PREFIX = "b-proposal-"


def is_b_proposal_row(row):
    """文员 B 级提议行（ops#438）：src=b-proposal-<ops 单号>、kind=check、
    pool 待判。它是提议本身的义务载体，不算「有人在办」的活行覆盖——
    活行判据（提议生成／采纳关单／自动关单催办）一律排除它，否则
    提议行一落就把后续提议与采纳关单挡死。"""
    return str((row or {}).get("src") or "").startswith(
        B_PROPOSAL_SRC_PREFIX)


def needs_human(text, draft, owner, ref, src, kind="ask", title=None):
    """needs-human 真投递（ops#94）：带 row 载荷，live/shadow 经
    BoardWriter 真建板行给 owner（draft 进新行 meta.note），同
    (kind, src) 未 done 行在板则 skipped_dup 不重建；写失败进
    failed/failed_detail 并参与退出码分级。不许再产 writes:0
    只打日志的草稿动作——收件人永远收不到即假执行。"""
    return {"kind": "needs-human", "text": text, "writes": 1,
            "draft": draft,
            "row": {"owner": owner, "state": "ready", "ref": ref,
                    "kind": kind, "src": src,
                    "title": title or f"[问] {text[:60]}", "meta": ""}}


# ---------- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充） ----------

# 额度线函数正本在 teamlib（评审第五节：只留一份）；此处别名供旧调用点。
quota_allows_new_work = teamlib.quota_allows_new_work
auto_assign_eligible = teamlib.auto_assign_eligible


def _members(rows, stamps=None):
    """本轮人员集合现算（teamlib.derive_members 唯一推导）：计划层
    校验成员身份一律用它，新人落戳／落行即入集，不读静态名单。"""
    return teamlib.derive_members(rows, (stamps or {}).keys())


# ---------- 第 2 步：机读行／斜杠命令解析（收敛稿 §5 第 2 步） ----------


MACHINE_LINE_WINDOW = 5  # 机读行查找窗口：正文前 5 行（见 parse_machine_line）


def parse_machine_line(body, members=None):
    """members 为 teamlib.derive_members 现算人员集合（计划层调用点
    必传）；None 时 valid_owner 退形状准入——只许无板/戳上下文的
    纯解析调用点（如单测直调）用。"""
    """PR 正文机读行：代次／执行人／审查者／验收人。

    在正文前 MACHINE_LINE_WINDOW 行内查找（2026-12-11 放宽）：实测
    作者常把首行写成引用行（> 交件待审｜板行…）、或把机读字段分
    两行写（首行只有代次、审查者在第二行），只认首行会把合格机读
    行判缺、待审行漏建（PR #39/#45/#46）。逐行剥引用前缀后拼接
    查找，字段可跨行分布；窗口外不认，防正文后文随口提及的字段
    被误取（与 ghsource.linked_issue_numbers 的保守口径分工不同：
    那边是机械关单的关联判据，仍只认首行）。
    状态块行不参与查找（B1，ops#83）：文员自己维护的 M11 状态块
    在正文最上方、机读行随其后，块叙事里随口写的字段不许误认；
    首部判据与 bookkeep 共用——可解析的状态块行、及形似块（>
    开头含板行/活板行）但解析不准的行都跳过、不误认。"""
    lines = []
    for ln in (body or "").splitlines()[:MACHINE_LINE_WINDOW]:
        stripped = ln.strip()
        if bookkeep.parse_block_line(stripped) is not None:
            continue
        if stripped.startswith(">") and ("板行" in stripped
                                         or "活板行" in stripped):
            continue
        lines.append(re.sub(r"^\s*>\s?", "", ln))
    head = "\n".join(lines)
    out = {}
    for k, rx in MACHINE_RE.items():
        m = rx.search(head)
        out[k] = m.group(1) if m else None
    out["is_last"] = (None if out["is_last"] is None
                      else out["is_last"] == "是")
    # 有效机读行：审查者必填，且审查者不许是执行人（自审无效，见规范 CR 节）。
    # 审查者须在成员集合内：计划层传 derive_members 现算集合，新人自动入集。
    out["valid"] = (bool(out["reviewer"])
                   and teamlib.valid_owner(out["reviewer"], members)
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

    对象＝代号（bai+数字，可带 @）或单号（#NNN 或 NNN，含板行号）；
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
    返回 (stamps, degraded)：degraded 为降级说明列表（fetch/ls-tree/
    show 失败逐项计数），调用方随运行结果披露——戳源坏与没人静默
    必须可区分，不许静默返回 {}。"""
    import subprocess

    def _git(*args):
        return subprocess.run(["git", "-C", repo_root] + list(args),
                              capture_output=True, text=True, timeout=120)

    degraded = []
    try:
        r = _git(*teamlib.fetch_args("stamps"))  # 显式 refspec，防单分支克隆冻结 origin/stamps
        if r.returncode != 0:
            return {}, [f"stamps 分支 fetch 失败（rc={r.returncode}）"]
        tree = _git("ls-tree", "-r", "origin/stamps")
        if tree.returncode != 0:
            return {}, [f"stamps 分支 ls-tree 失败（rc={tree.returncode}）"]
        out = {}
        for line in tree.stdout.splitlines():
            _meta, path = line.split("\t", 1)
            if path.startswith("stamps/") and path.endswith(".txt"):
                shown = _git("show", f"origin/stamps:{path}")
                if shown.returncode != 0:
                    degraded.append(f"stamps 文件 {path} 读取失败"
                                    f"（rc={shown.returncode}）")
                    continue
                st = parse_stamp(shown.stdout)
                if st:
                    out[path[len("stamps/"):-len(".txt")]] = st
                else:
                    degraded.append(f"stamps 文件 {path} 解析不出戳")
        return out, degraded
    except Exception as e:
        return {}, degraded + [f"stamps 分支读取异常（{type(e).__name__}: {e}）"]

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


# ---------- 第 5 步：机械记账（M10 轮次计数＋M11 状态块，ops#83） ----------

def status_block_action(repo, number, body, rows_for_ref, used=None):
    """M11：正文状态块与活板不一致（缺块/指针旧/轮次栏旧）时产
    patch-body 动作；已一致返回 None（幂等，schedule 每轮重扫不重复
    写）。动作只带目标指针，iolive 写入前重读正文再拼（防覆盖人工
    同期改帖）；body 快照仅作 planner 侧判据。"""
    ids = bookkeep.pointer_ids(rows_for_ref)
    if not ids:
        return None  # 板上无行则指针无所指，不编造（建行归其他机制）
    rows_snap = [{"id": r["id"], "owner": r.get("owner"),
                  "state": r.get("state")} for r in rows_for_ref]
    try:
        if bookkeep.splice_status_block(body, ids, used,
                                        rows=rows_snap) is None:
            return None
    except bookkeep.AmbiguousStatusBlock as e:
        # B1：形似块认不准宁可不出 patch 并出声，不盲插双块。
        return noop(f"状态块维护跳过 {repo}#{number}：{e}，请人工核正文首部")
    return {"kind": "status-block",
            "text": (f"维护状态块 {repo}#{number}：板行指针 -> "
                     f"{'、'.join(str(i) for i in ids)}"
                     + (f"，轮次 {used}/{bookkeep.ROUND_LIMIT}" if used else "")),
            "writes": 1, "draft": None,
            "patch_body": {"repo": repo, "number": number,
                           "row_ids": ids, "used": used,
                           "rows": rows_snap}}


def _round_src_key(ev):
    """计轮来源键：来源评论 id（无 id 时退事件 key）。meta.rounds_src
    记已处理来源，同一评论重放 plan 层判重不再 +1（B2）。"""
    cid = ev.get("comment_id")
    return f"c{cid}" if cid is not None else f"k{ev.get('key')}"


def _tag_round_group(actions, ev):
    """计轮动作组标记（B2）：计数/账/耗尽池行/状态块同组标记。
    熔断已删（2026-12-11，main）：不再有超额丢弃，整组动作全数
    执行，B2「不拆散」由不设写入上限直接满足；group 标记保留
    作同组识别（日志/排障）。"""
    gid = f"rounds-{ev['repo']}-{ev['number']}-{_round_src_key(ev)}"
    for a in actions:
        if a.get("writes"):
            a["group"] = gid
    return actions


def rounds_actions(ev, row, used, event, signer):
    """M10 计轮后的落账动作组：轮次账评论（落关联单，无关联落 PR
    线程；幂等 key 带来源评论 id）＋两段升级落行（已用=2 落池
    check 行请认领者调和，已用>=上限落 decide 行进池裁，当事人
    作者＋经手人写入 meta.parties 走当事人门）。计数本身由调用
    方写进审查行 meta.rounds（活板正本）。"""
    body = ev.get("thread_body") or ev.get("body") or ""
    # 关联单（B4）：只认首部区（bookkeep.head_lines）行首/字段锚定
    # 的「单：<仓>#N」跨仓写法或「单：#N」同仓写法；正文深处提及、
    # 「清单：…」子串、示例引用一律不认，防账被劫持到无关单据。
    target_repo, target_no = ev["repo"], ev["number"]
    for _i, line in bookkeep.head_lines(body):
        if bookkeep.parse_block_line(line) is not None:
            continue
        m_link = re.search(
            r"(?:^|[｜|])\s*单\s*[:：]\s*(?:by940528-sudo/)?"
            r"(" + teamlib.repo_ref_alt() + r")#(\d+)", line)
        if m_link:
            target_repo, target_no = m_link.group(1), int(m_link.group(2))
            break
        m_same = re.search(r"(?:^|[｜|])\s*单\s*[:：]\s*#?(\d+)\b", line)
        if m_same:
            target_no = int(m_same.group(1))
            break
    repo_full = teamlib.REPO_FULL.get(
        teamlib.parse_ref(thread_ref(ev))[0], ev["repo"]) \
        if teamlib.parse_ref(thread_ref(ev)) else ev["repo"]
    actions = [{"kind": "rounds-ledger",
                "text": (f"轮次账 {used}/{bookkeep.ROUND_LIMIT}（{event}，"
                         f"经手 {signer}）落 {target_repo}#{target_no}，"
                         f"PR 链 by940528-sudo/{repo_full}#{ev['number']}"),
                "writes": 1, "draft": None,
                "comment": {"repo": target_repo, "number": target_no,
                            "key": (f"rounds-{ev['repo']}-{ev['number']}-"
                                    f"{ev.get('comment_id')}"),
                            "body": bookkeep.ledger_body(
                                used, event, signer, repo_full,
                                ev["number"])}}]
    if used == bookkeep.ROUND_LIMIT - 1:
        actions.append({
            "kind": "rounds-warning-row",
            "text": (f"轮次预警（{used}/{bookkeep.ROUND_LIMIT}），"
                     f"落池行请认领者调和：ref={thread_ref(ev)}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": thread_ref(ev), "kind": "check",
                    "src": f"rounds-warning-{thread_ref(ev)}",
                    "title": (f"[轮次预警] by940528-sudo/{repo_full}"
                              f"#{ev['number']} 已用 {used} 轮，"
                              f"请认领者介入调和（两段升级第一段）"),
                    "meta": teamlib.fmt_meta({"rounds": str(used)})}})
    if used >= bookkeep.ROUND_LIMIT:
        author = parse_machine_line(body).get("author")
        parties = [x for x in (author, signer)
                   if x and teamlib.valid_owner(x)]
        actions.append({
            "kind": "rounds-exhausted-row",
            "text": (f"轮次预算耗尽（{used}/{bookkeep.ROUND_LIMIT}），"
                     f"落 decide 行进池裁：ref={thread_ref(ev)}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": thread_ref(ev), "kind": "decide",
                    "src": f"rounds-exhausted-{thread_ref(ev)}",
                    "title": (f"[轮次耗尽] by940528-sudo/{repo_full}"
                              f"#{ev['number']} 已用 {used} 轮，"
                              f"不再打回，请非当事人认领裁决"),
                    "meta": teamlib.fmt_meta(
                        {"rounds": str(used),
                         "parties": ",".join(dict.fromkeys(parties)),
                         "author": author or ""})}})
    return actions


def plan_round(ev, rows, now, stamps=None):
    """`/round 异议往返|改派重开 [｜理由]`（M10）：两类非机械可观测
    计轮事件由经手人声明，计数（meta.rounds+1）与轮次账由工具做。
    打回不走这里（/verdict changes 自动计，防双计）。
    校验（B3）：署名须为当事人（审查行 owner 或机读行作者），
    stage=merge（终审已通过）拒绝；无关署名不得灌轮次。
    幂等（B2）：来源评论已记 meta.rounds_src 时不再 +1，只重产
    账/耗尽池行动作组供补缺失（账 key 与池行 src 去重，已落的
    自动跳过）。"""
    rest = find_command(ev["body"], "/round") or ""
    event = next((e for e in ("异议往返", "改派重开")
                  if rest.startswith(e)), None)
    n = ev["number"]
    if event is None:
        return [noop(f"/round 格式无法解析（须为 `/round 异议往返|改派重开`；"
                     f"打回由 /verdict 自动计、不走 /round），不执行（#{n}）")]
    if not ev.get("is_pr"):
        return [noop(f"/round 只在 PR 线程有效（#{n} 不是 PR），不执行")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/round 未署名 [代号]，无法记经手，不执行（#{n}）")]
    ref = thread_ref(ev)
    row = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and is_review_row(r)), None)
    if row is None:
        return [noop(f"板上无 PR #{n} 的待审行，/round 无计数器可加")]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if "[合入]" in row["title"] or meta.get("stage") == "merge":
        return [noop(f"PR #{n} 已终审通过、待合入（行 #{row['id']}），"
                     f"/round 不再受理")]
    author = parse_machine_line(ev.get("thread_body") or "",
                                _members(rows, stamps)).get("author")
    if signer not in (row["owner"], author):
        return [noop(f"/round 署名 {signer} 非当事人（审查行 #{row['id']} "
                     f"owner={row['owner']}、作者={author or '未知'}），不执行")]
    src_key = _round_src_key(ev)
    seen_used = bookkeep.rounds_srcs(meta).get(src_key)
    if seen_used is not None:
        used = seen_used or bookkeep.rounds_of(row)
        actions = [noop(f"/round 来源评论已计过轮（行 #{row['id']} "
                        f"已用 {used}），不重复计数；仅补缺失账/池行")]
        actions += rounds_actions(ev, row, used, event, signer)
        return _tag_round_group(actions, ev)
    used = bookkeep.rounds_of(row) + 1
    meta["rounds"] = str(used)
    bookkeep.with_round_src(meta, src_key, used)
    actions = [{"kind": "rounds-count",
                "text": (f"行 #{row['id']} 轮次计数 {used - 1}->{used}"
                         f"（{event}，经手 {signer}）"),
                "writes": 1, "draft": None,
                "update": {"id": row["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}}]
    actions += rounds_actions(ev, row, used, event, signer)
    sb = status_block_action(ev["repo"], n, ev.get("thread_body") or "",
                             [r for r in rows if r["ref"] == ref], used)
    if sb:
        actions.append(sb)
    return _tag_round_group(actions, ev)


# ---------- 事件源（与动作分离） ----------

def normalize_event(payload, event_name):
    """GitHub webhook 载荷 -> 归一化事件 dict；不处理则返回 None。

    身份口径（外部评审 P0-3）：ev["author"] 只是 GitHub 登录名（全队同一
    账号 by940528-sudo），永远不当成员代号用；成员身份只走机读行
    「执行人」与评论署名 [代号]（ev["signer"]）。评论事件另带
    author_association（GitHub 原生字段）供入口授权校验。
    手写夹具里的 issue_bodies 仅为回放兼容，真实载荷没有这个字段，
    缺失时 plan 走「读不到」分支（--source gh 时由 GhSource 补齐）。"""
    repo = (payload.get("repository") or {}).get("name", "muse-pings")
    if event_name == "pull_request":
        pr = payload.get("pull_request") or {}
        base = {"repo": repo, "number": pr.get("number"),
                "author": (pr.get("user") or {}).get("login", "?"),
                "author_login": (pr.get("user") or {}).get("login", "?"),
                "body": pr.get("body") or "",
                "head": ((pr.get("head") or {}).get("sha") or ""),
                "base_ref": ((pr.get("base") or {}).get("ref") or ""),
                # PR 状态（板行 1713 防滞后审查行）：载荷 state 是事件
                # 时刻快照，迟到/排队的 pr-opened 事件处理时 PR 可能
                # 已合入；--source gh 时 enrich_payload 现查当前状态
                # 挂 pr_current 覆盖之，plan 再以对账快照复核。
                "pr_state": ((payload.get("pr_current") or {}).get("state")
                             or pr.get("state") or ""),
                "pr_merged": bool(
                    (payload.get("pr_current") or {}).get("merged")
                    if payload.get("pr_current") else pr.get("merged")),
                # 事件轮对账（ops#195）：main 在 gh 源下为 pull_request
                # 事件构建跨仓快照挂入载荷；缺失为空 dict，对账不跑。
                "xrepo": payload.get("xrepo") or {}}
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
                "body": issue.get("body") or "", "key": f"issue-{issue.get('number')}:closed",
                "xrepo": payload.get("xrepo") or {}}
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
        # xrepo：跨仓对账快照（M7）——真实运行由 bai0 经 xrepos 构建后
        # 挂入载荷，回放夹具直接在载荷里给同形 dict；缺失为空 dict，
        # plan 对账段整段跳过。
        return {"type": "schedule", "repo": repo, "number": None,
                "xrepo": payload.get("xrepo") or {},
                # transfer_files：暂存区文件清单 [{name, sha}]（ops#87）——
                # --source gh 时 ghsource 列 contents/transfer 挂入，
                # 回放夹具同形注入；缺失为 None，bai0 回退读本地 transfer/。
                "transfer_files": payload.get("transfer_files"),
                # archived_refs：归档行 ref 集（ops#84 B）——回放夹具注入，
                # live 由 main() 读 board-archive 覆盖；缺失为空。
                "archived_refs": payload.get("archived_refs") or [],
                # archived_ids/archived_done：归档行 id 集与 ref->done
                # 行 id（文员自动关单的板行证据），同上注入/覆盖口径。
                "archived_srcs": payload.get("archived_srcs") or [],
                "archived_ids": payload.get("archived_ids") or [],
                "archived_done": payload.get("archived_done") or {},
                "key": "schedule"}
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
    return (login == teamlib.ACCOUNT_LOGIN
            or bool(re.fullmatch(teamlib.MEMBER_SHAPE, login)))


# ---------- 动作规划（纯函数：事件 + 板行快照 -> 计划动作；不写任何东西） ----------

REVIEW_TITLE_MARKS = ("[审]", "[审查]", "[审合]", "[一审]", "[二审]",
                      "[复审]", "[合入]")


def is_review_row(row):
    """待审行判定：kind=review 优先（列是状态机正本，评审 P1-10）；
    旧行无 kind 时回退标题标记（[审]/[审查]/[审合]/[一审]/[二审]/
    [复审]/[合入]，
    或以“审 ”开头的标题）。链位由 meta chain 决定，标题只作旧行回退。"""
    if row.get("kind"):
        return row["kind"] == "review"
    title = row.get("title") or ""
    return any(m in title for m in REVIEW_TITLE_MARKS) or title.startswith("审 ")


def plan_verdict(ev, rows, now, stamps):
    """`/verdict approve[@头sha]｜理由`（收敛稿 §4＋外部评审 P1-7/P1-8；
    2026-12-11 用户新规改一审制）。

    一审制：审查链恒一环，approve 与 approve-final 同义，通过即终审
    转合入（审查者本人合入目标分支：目标分支以仓注册表 base 为准），不再自动指派二审、不再有链位推进。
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
        if review_chain_mode() == "derive":
            # 派生驱动：verdict 评论本身即事实，derive 据头绑定派生
            # rework（打回进作者收件箱）/merge-ready（通过进审查者
            # 收件箱），文员不落返工/复审行（by940528-sudo/muse-ops#297）。
            return [noop(f"派生驱动档：PR #{n} /verdict 已记为事实，"
                         "rework/re-review 由 derive 派生呈现，文员不落行")]
        return [noop(f"板上无 PR #{n} 的待审行，/verdict 无行可落")]
    # B2 重放补账：本评论的打回已计过轮（meta.rounds_src 有来源键）
    # 时 owner 已转作者、正常路径会 noop，账/耗尽池行若上次部分
    # 失败便永远补不上——此处只重产账组（key/src 去重），不重复
    # 计数、不再转行。仅 changes 计轮，approve 无此路径。
    if action == "changes":
        seen_used = bookkeep.rounds_srcs(
            teamlib.parse_meta(row.get("meta", ""))).get(_round_src_key(ev))
        if seen_used is not None:
            used = seen_used or bookkeep.rounds_of(row)
            actions = [noop(f"/verdict 来源评论已计过轮（行 #{row['id']} "
                            f"已用 {used}），不重复计数；仅补缺失账/池行")]
            actions += rounds_actions(ev, row, used, "打回", signer)
            return _tag_round_group(actions, ev)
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
        return [needs_human(
            f"/verdict {action} 未附理由，行 #{row['id']} 不动，建行请 {signer} 补理由",
            draft, signer, ref, f"needs-human:verdict-no-reason:{ref}:{row['id']}")]
    if review_chain_mode() == "derive":
        # 认领租约行收口：verdict 已成事实，行 done 撤下；下一步
        # 义务（rework 进作者收件箱 / merge-ready 进审查者收件箱）
        # 由 derive 派生，不再转行给作者/标 merge 阶段。
        meta = dict(teamlib.parse_meta(row.get("meta", "")))
        meta["verdict"] = action
        meta["verdict_by"] = signer
        return [{"kind": "row-done",
                 "text": (f"派生驱动档：认领行 #{row['id']} /verdict "
                          f"{action} 收口 done，下一步义务由 derive 派生"),
                 "writes": 1, "draft": None, "done": row["id"],
                 "update": {"id": row["id"],
                            "set": {"meta": teamlib.fmt_meta(meta)}}}]
    ml = parse_machine_line(ev.get("thread_body") or "",
                            _members(rows, stamps))
    gen1 = int(row["gen"] or 0) + 1
    if action == "changes":
        author = ml["author"]
        if not author:
            draft = (f"@{signer} 打回无法落行：PR #{n} 正文无执行人代号，"
                     f"请作者补机读行首行后重提 /verdict。")
            return [needs_human(
                f"/verdict changes 无法确定作者代号，行 #{row['id']} 不动，建行请 {signer} 补机读行",
                draft, signer, ref,
                f"needs-human:verdict-no-author:{ref}:{row['id']}")]
        newmeta = dict(meta)
        newmeta.pop("stale", None)
        used = bookkeep.rounds_of(row) + 1  # M10：打回机械计数
        newmeta["rounds"] = str(used)
        bookkeep.with_round_src(newmeta, _round_src_key(ev), used)  # B2 幂等
        actions = [{"kind": "verdict-return",
                    "text": (f"行 #{row['id']} 回作者 {author}"
                             f"（gen {row['gen']}→{gen1}）：打回——{reason}"
                             f"（轮次 {used}/{bookkeep.ROUND_LIMIT}）"),
                    "writes": 1, "draft": None,
                    "update": {"id": row["id"],
                               "set": {"owner": author, "gen": gen1,
                                       "meta": teamlib.fmt_meta(newmeta)}}}]
        actions += rounds_actions(ev, row, used, "打回", signer)
        sb = status_block_action(
            ev["repo"], n, ev.get("thread_body") or "",
            [r for r in rows if r["ref"] == ref], used)
        if sb:
            actions.append(sb)
        return _tag_round_group(actions, ev)
    newmeta = dict(meta)
    newmeta["stage"] = "merge"
    return [{"kind": "verdict-merge",
             "text": f"行 #{row['id']} 终审通过，转合入（owner={signer}，审查者本人合入）",
             "writes": 1, "draft": None,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(newmeta)}}}]


def plan_ask(ev, rows, now, stamps=None):
    """`/ask @对象 所求一句 ｜ 默认：…… ｜ 期限：4h`（收敛稿 §4）：建行，确认文本进新行 meta.note（行号以落盘实号填）。
    默认与期限记进行标题；期限到期的“默认生效”翻转属第 3 步老化，本步只记录。"""
    a = parse_ask(ev["body"])
    n = ev["number"]
    if not a:
        return [noop("含 /ask 但格式无法解析（须为 `/ask @对象 所求一句`），不建行")]
    if not teamlib.valid_owner(a["target"], _members(rows, stamps)):
        return [noop(f"/ask 对象 {a['target']} 不在现算成员集合/pool，不建行")]
    ref = thread_ref(ev)
    src = f"comment-{ev['comment_id']}" if ev.get("comment_id") else None
    if src and any(r.get("src") == src and r.get("kind") == "ask"
                   for r in rows):
        return [noop(f"来源评论已建过 /ask 行（src={src}），不再建行")]
    dup = next((r for r in rows if r["ref"] == ref and r["state"] != "done"
                and r["owner"] == a["target"] and a["request"] in r["title"]), None)
    if dup:
        return [noop(f"同请求行 #{dup['id']} 已在（owner={a['target']}），不再建行")]
    deadline = now + a["deadline_sec"]
    default_txt = a["default"] or "无"
    dur = fmt_duration(a["deadline_sec"])
    title = f"[问] {a['request']} ｜ 默认：{default_txt} ｜ 期限：{dur}（至 {jst(deadline)}）"
    signer = parse_signer(ev["body"])
    addr = signer or "bai0"
    miss = "" if signer else "（提问者身份缺失：评论未署名 [代号]，src 记来源评论 id）"
    draft = (f"@{addr} 已建行 #{{row_id}} 给 @{a['target']}：{a['request']}。{miss}\n"
             f"默认：{default_txt}；期限 {dur}（至 {jst(deadline)}，到期未复则默认生效，bai0 有 24 小时否决窗）。")
    meta = {"default": a["default"]} if a["default"] else {}
    if not signer:
        meta["identity"] = "missing"
    row = {"owner": a["target"], "state": "ready", "ref": ref, "title": title,
           "kind": "ask", "src": src or signer or "comment-None",
           "due": deadline, "meta": teamlib.fmt_meta(meta)}
    return [{"kind": "ask-row",
             "text": f"建行给 {a['target']}（行号以落盘实号为准）：ref={ref}，标题「{title}」",
             "writes": 1, "draft": draft, "row": row}]


def _needs_human_src(ev, tag, signer):
    """needs-human 来源键：ref＋署名＋来源评论 id。带评论 id 后
    同一评论重扫（含轮询扫描 3 小时窗内逐轮重扫）按 src 精确
    判重，建出的行 done 后也不重建；无评论 id 时退 ref＋署名。"""
    src = f"needs-human:{tag}:{thread_ref(ev)}:{signer}"
    cid = ev.get("comment_id")
    return f"{src}:c{cid}" if cid is not None else src


def _src_already_built(rows, src):
    """同 src 行已在板（含已 done）-> 该来源已建过行，不再建。"""
    return any(r.get("src") == src for r in rows)


def _handoff_srcs(meta):
    """meta.handoff_src -> 已处理 /handoff 来源评论键列表。"""
    return [t.strip() for t in (meta.get("handoff_src") or "").split(",")
            if t.strip()]


def plan_blocked(ev, rows, now):
    """`/blocked 对象或单号 ｜ 到期动作`（收敛稿 §4，第 3 步首件）：合法等待登记。

    等待挂在署名者本线程未 done 的行上（doing 优先，同态取最小行号）：
    行 blocked_by＋对象，到期动作记入计划文本，确认文本进该行 meta.note。
    到期动作的持久化：板行无到期动作列，到期动作只活在 /blocked 评论原文里，
    供行主本人回看（文员不代发到期提醒）。
    静默检出跳过 blocked_by 非空的行（合法等待不被当成沉默）。"""
    b = parse_blocked(ev["body"])
    n = ev["number"]
    if not b:
        return [noop("含 /blocked 但格式无法解析（须为 `/blocked 对象或单号 ｜ 到期动作`），不登记")]
    signer = parse_signer(ev["body"])
    if not signer:
        return [noop(f"/blocked 未署名 [代号]，身份缺失，无法确定署名者的行，不登记（#{n}）")]
    if not b["action"]:
        src = _needs_human_src(ev, "blocked-no-action", signer)
        if _src_already_built(rows, src):
            return [noop(f"/blocked 来源评论已建过补到期动作行（src={src}），不再建行")]
        draft = (f"@{signer} 登记合法等待请补到期动作：`/blocked {b['object']} ｜ 到期动作`，"
                 f"文员才能把等待记到行上（#{n}）。")
        return [needs_human(
            f"/blocked 未附到期动作，行不动（#{n}），建行请 {signer} 补到期动作",
            draft, signer, thread_ref(ev), src)]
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
    # 硬依赖门控校验（ops#415 裁定）：等待对象是工作行而已有对应
    # 审查行/含硬依赖语义时，确认帖附提示改挂审查行（判据正本
    # teamlib.hard_dep_warnings，与 team add/gate 同口径）
    if str(b["object"]).isdigit():
        for w in teamlib.hard_dep_warnings(
                rows, row.get("title") or "", [int(b["object"])]):
            draft += "\n" + w
    return [{"kind": "blocked-row",
             "text": f"行 #{row['id']} 登记合法等待：blocked_by+={b['object']}（到期动作：{b['action']}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": {"blocked_by": new_blocked}}}]


# ---------- Phase 3 斜杠命令（by940528-sudo/muse-ops#302，设计 §5/§9） ----------
# 命令与义务变更对应关系（留档，验收口径）：
#   /hold <原因>      本线程署名者行 meta hold 落痕 -> derive 该行
#                     work/stale-lease/unblock 义务 suspended，不进
#                     池建议/收件箱催办；team reap 改派/租约回收/SLA
#                     跳过 held 行。原因必填，缺了建行请补。
#   /ready            清除 hold -> 义务恢复呈现（claim 同样清 hold）。
#   /close [理由]     署名者本线程行置 done；无他人未 done 行时关本单
#                     ＋回执评论（幂等标记）。他人行在办只销自己行、
#                     等其余行主各自 /close，最后一手触发关单。PR
#                     线程不受理（合入/关闭走审查链）。close_when
#                     自动关单引擎属子单 3C，不在此重复。
#   /handoff [说明]   无 @对象＝回池（owner=pool、ready、gen+1、清
#                     租约/holder/hold）；/handoff @对象 说明＝交接
#                     给人（现行格式保留，见 plan_handoff）。
#   /done human:<事项> 落痕进行 meta.human_done（JSON 条目：who/item/
#                     by/src/at/ref 全称）-> derive human(谁:事项)
#                     谓词求值，供 close_when 消费。显式 who 只许
#                     本人，或 who=user 由 bai0 转达落痕。
# 共用规则：署名认 [baiN] 或 Agent: baiN 机读行（设计 §5）；挂行＝
# 本线程署名者未 done 行（doing 优先、同态最小行号，同 /blocked）；
# 来源评论标记与主体变更同批落进行 meta（EXP-0013），轮询扫描 3
# 小时窗重扫靠标记短路，不重复执行。扫描面复用快照已取评论
# （muse-ops 开放单、全仓开放 PR、muse-pings 开放单），零新增 REST；
# 现行四命令（/blocked /ask /round 及 /verdict 对账）扫描面不变。

def parse_command_signer(body):
    """斜杠命令署名：[baiN] 前缀或 Agent: baiN 机读行（设计 §5）。
    引用块/代码块里的署名不认（clean_body 同口径）。"""
    signer = parse_signer(body)
    if signer:
        return signer
    m = re.search(r"^Agent:\s*(" + teamlib.MEMBER_SHAPE + r")\s*$",
                  clean_body(body), re.M)
    return m.group(1) if m else None


def _cmd_src_key(ev):
    cid = ev.get("comment_id")
    return f"c{cid}" if cid is not None else None


def _meta_srcs(meta, key):
    return [t.strip() for t in (meta.get(key) or "").split(",")
            if t.strip()]


def _cmd_seen(rows, key, src_key):
    """来源评论已执行过该命令（标记在任一行 meta，含已 done 行）。"""
    return bool(src_key) and any(
        src_key in _meta_srcs(teamlib.parse_meta(r.get("meta", "")), key)
        for r in rows)


def _with_cmd_src(meta, key, src_key):
    if src_key:
        meta[key] = ",".join((_meta_srcs(meta, key) + [src_key])[-20:])
    return meta


def _signer_rows(ev, rows, signer):
    """本线程署名者未 done 行，doing 优先、同态最小行号。"""
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    return mine


def _cmd_rest(body, name):
    """命令后同行文本：剥首部 ｜ 分隔、压空白；无命令返回 None。"""
    rest = find_command(body, name)
    if rest is None:
        return None
    return " ".join(rest.lstrip("｜| ").split())


def plan_hold(ev, rows, now, stamps=None):
    """/hold <原因>：暂停本线程署名者行的义务呈现（见上表）。"""
    reason = _cmd_rest(ev["body"], "/hold")
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/hold 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"无法确定署名者的行，不暂停（#{n}）")]
    src_key = _cmd_src_key(ev)
    if _cmd_seen(rows, "hold_src", src_key):
        return [noop(f"/hold 来源评论已执行过（meta.hold_src={src_key}），"
                     f"不再暂停")]
    if not reason:
        src = _needs_human_src(ev, "hold-no-reason", signer)
        if _src_already_built(rows, src):
            return [noop(f"/hold 来源评论已建过补原因行（src={src}），"
                         f"不再建行")]
        draft = (f"@{signer} 暂停请附一句原因：`/hold 原因`，"
                 f"文员才能把暂停记到行上（#{n}）；恢复用 /ready。")
        return [needs_human(
            f"/hold 未附原因，行不动（#{n}），建行请 {signer} 补原因",
            draft, signer, thread_ref(ev), src)]
    mine = _signer_rows(ev, rows, signer)
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/hold 无行可暂停（#{n}）")]
    row = mine[0]
    meta = teamlib.parse_meta(row.get("meta", ""))
    if meta.get("hold") == reason:
        return [noop(f"行 #{row['id']} 已在 hold（{reason}），不再重复登记")]
    meta["hold"] = reason
    meta["hold_by"] = signer
    meta["hold_at"] = str(now)
    # 全称 ref 供 derive 把 PR/合同义务与 held 行对齐挂起
    meta["hold_ref"] = (f"{ev['repo']}#{n}" if "/" in str(ev["repo"])
                        else f"by940528-sudo/{ev['repo']}#{n}")
    _with_cmd_src(meta, "hold_src", src_key)
    draft = (f"@{signer} 已暂停行 #{row['id']}：{reason}。"
             f"义务呈现挂起、回收跳过；恢复发 /ready。")
    return [{"kind": "hold-row",
             "text": f"行 #{row['id']} hold 暂停：{reason}（{signer}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def plan_ready(ev, rows, now, stamps=None):
    """/ready：清除本线程署名者 held 行的 hold，义务恢复呈现。"""
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/ready 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"无法确定署名者的行，不恢复（#{n}）")]
    src_key = _cmd_src_key(ev)
    if _cmd_seen(rows, "ready_src", src_key):
        return [noop(f"/ready 来源评论已执行过（meta.ready_src={src_key}），"
                     f"不再恢复")]
    mine = _signer_rows(ev, rows, signer)
    held = [r for r in mine if teamlib.is_held(r)]
    if not held:
        return [noop(f"本线程 {signer} 无 hold 中的行，/ready 无行可恢复（#{n}）")]
    row = held[0]
    meta = teamlib.parse_meta(row.get("meta", ""))
    reason = meta.pop("hold", "")
    meta.pop("hold_by", None)
    meta.pop("hold_at", None)
    meta.pop("hold_ref", None)
    meta["ready_by"] = signer
    meta["ready_at"] = str(now)
    _with_cmd_src(meta, "ready_src", src_key)
    draft = (f"@{signer} 已恢复行 #{row['id']}（原 hold：{reason}），"
             f"义务呈现恢复。")
    return [{"kind": "ready-row",
             "text": f"行 #{row['id']} /ready 恢复（原 hold：{reason}）",
             "writes": 1, "draft": draft,
             "update": {"id": row["id"],
                        "set": {"meta": teamlib.fmt_meta(meta)}}}]


def plan_close_cmd(ev, rows, now, stamps=None):
    """/close [理由]：销署名者本线程行；无他人未 done 行时关单。

    关单动作与行销账分两写：行先 done（close_src 同批落痕），关单
    PATCH 后置；关单失败时下轮重扫见 close_src 且无未 done 行，
    只重发关单动作（回执评论带幂等标记不重复发），不重复销行。"""
    reason = _cmd_rest(ev["body"], "/close") or ""
    n = ev["number"]
    if ev.get("is_pr"):
        return [noop(f"/close 只在工单线程有效（#{n} 是 PR），"
                     f"PR 合入/关闭走审查链，不执行")]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/close 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"不关单（#{n}）")]
    ref = thread_ref(ev)
    live = [r for r in rows if r["ref"] == ref and r["state"] != "done"]
    mine = [r for r in live if r["owner"] == signer]
    others = [r for r in live if r["owner"] != signer]
    src_key = _cmd_src_key(ev)
    seen = _cmd_seen(rows, "close_src", src_key)
    if seen and mine:
        return [noop(f"/close 来源评论已执行过（meta.close_src={src_key}），"
                     f"新行不凭旧命令销账")]
    if not mine and not seen:
        return [noop(f"本线程无 {signer} 未 done 的行，/close 无行可销、"
                     f"不代关（#{n}）")]
    actions = []
    for row in sorted(mine, key=lambda r: r["id"]):
        meta = teamlib.parse_meta(row.get("meta", ""))
        for k in ("hold", "hold_by", "hold_at", "hold_ref"):
            meta.pop(k, None)
        meta["close_by"] = signer
        meta["close_at"] = str(now)
        # 销行 meta 必记理由（板行 2671）：未附理由也落明示缺省，
        # 不留无理由销账。
        meta["close_reason"] = reason or "（/close 未附理由）"
        _with_cmd_src(meta, "close_src", src_key)
        actions.append({
            "kind": "close-row",
            "text": f"行 #{row['id']} /close 销账 done（{signer}"
                    f"{'：' + reason if reason else ''}）",
            "writes": 1,
            "draft": f"@{signer} 已销行 #{row['id']}（/close）。",
            "update": {"id": row["id"],
                       "set": {"state": "done", "lease_until": 0,
                               "holder": "",
                               "meta": teamlib.fmt_meta(meta)}}})
    if others:
        ids = "、".join(f"行 {r['id']}（{r['owner']}）" for r in others)
        actions.append(noop(
            f"/close 已销 {signer} 的行，本单仍有未 done 行 {ids}，"
            f"等其行主各自 /close 后最后一手关单（#{n}）"))
        return actions
    done_ids = "、".join(str(r["id"]) for r in sorted(mine, key=lambda r: r["id"]))
    body = (f"[clerk] /close 回执：{signer} 已销本单板行"
            f"{(' ' + done_ids) if done_ids else ''}"
            f"{'，理由：' + reason if reason else ''}，"
            f"本单无未 done 行，文员关单。")
    actions.append({
        "kind": "close-issue",
        "text": f"关单 #{n}（/close，{signer}）",
        "writes": 1, "draft": None,
        "close_issue": {"repo": ev["repo"], "number": n},
        "comment": {"repo": ev["repo"], "number": n,
                    "key": f"slash-close-{ev['repo']}-{n}-{src_key or 'nosrc'}",
                    "body": body}})
    return actions


def _human_done_entries(meta):
    try:
        parsed = json.loads(meta.get("human_done") or "[]")
    except (ValueError, TypeError):
        return []
    return [e for e in parsed if isinstance(e, dict)] \
        if isinstance(parsed, list) else []


def plan_done_human(ev, rows, now, stamps=None):
    """/done human:<事项>：人工事项完成落痕（见上表）。"""
    rest = find_command(ev["body"], "/done")
    n = ev["number"]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/done 未署名 [代号]/Agent: 机读行，身份缺失，"
                     f"不落痕（#{n}）")]
    m = re.match(r"^human\s*[:：]\s*(.+)$", (rest or "").strip(), re.S)
    if not m:
        return [noop(f"含 /done 但格式无法解析（须为 `/done human:<事项>`），"
                     f"不落痕（#{n}）")]
    item_part = re.split(r"[｜|]", m.group(1))[0].strip()
    who, item = signer, " ".join(item_part.split())
    wm = re.match(r"^(user|bai\d+)\s*[:：]\s*(.+)$", item)
    if wm:
        who, item = wm.group(1), wm.group(2).strip()
    if not item:
        return [noop(f"/done human: 未附事项，不落痕（#{n}）")]
    if who != signer and not (who == "user" and signer == "bai0"):
        return [noop(f"/done human:{who}:{item} 署名 {signer} 与事项"
                     f"当事人不符（user 事项由 bai0 转达），不落痕（#{n}）")]
    ref = thread_ref(ev)
    src_key = _cmd_src_key(ev)
    # 用户点名义务完成判据（设计 §2.4 第 5 点）：/done human:<评论id>:<目标>
    # 直接销对应 user-mention 行（src 尾缀即义务 id）；只认本线程、
    # 未 done、owner 为署名者或 pool（pool 行认领后 owner 即认领者）。
    if re.fullmatch(r"\d+:(?:bai\d+|pool)", item):
        for r in rows:
            if (r["ref"] == ref and r["state"] != "done"
                    and (r.get("src") or "").startswith("user-mention:")
                    and (r.get("src") or "").endswith(":" + item)
                    and r.get("owner") in (signer, "pool")):
                meta = dict(teamlib.parse_meta(r.get("meta", "")))
                meta["human_done_by"] = signer
                return [{"kind": "row-done",
                         "text": (f"用户点名义务 {item} 完成：行 #{r['id']} "
                                  f"置 done（{signer} /done human: 落痕）"),
                         "writes": 1, "draft": None, "done": r["id"],
                         "update": {"id": r["id"],
                                    "set": {"meta": teamlib.fmt_meta(meta)}}}]
    for r in rows:
        if r["ref"] != ref:
            continue
        for e in _human_done_entries(teamlib.parse_meta(r.get("meta", ""))):
            if src_key and e.get("src") == src_key:
                return [noop(f"/done 来源评论已落痕（行 {r['id']} "
                             f"meta.human_done src={src_key}），不再落痕")]
            if e.get("who") == who and e.get("item") == item:
                return [noop(f"human({who}:{item}) 已落痕（行 {r['id']}），"
                             f"不再重复")]
    full_ref = (f"{ev['repo']}#{n}" if "/" in str(ev["repo"])
                else f"by940528-sudo/{ev['repo']}#{n}")
    entry = {"who": who, "item": item, "by": signer,
             "src": src_key or "", "at": now, "ref": full_ref}
    mine = _signer_rows(ev, rows, signer)
    draft = (f"@{signer} 已落痕 human({who}:{item})，"
             f"close_when 谓词可求值。")
    if mine:
        row = mine[0]
        meta = teamlib.parse_meta(row.get("meta", ""))
        entries = _human_done_entries(meta) + [entry]
        meta["human_done"] = json.dumps(entries, ensure_ascii=False)
        return [{"kind": "done-human-row",
                 "text": f"行 #{row['id']} 落痕 human({who}:{item})（{signer}）",
                 "writes": 1, "draft": draft,
                 "update": {"id": row["id"],
                            "set": {"meta": teamlib.fmt_meta(meta)}}}]
    # 署名者本线程无行（如 bai0 转达 user 事项）：建 done 落痕行，
    # src 带来源评论去重，derive 读其 meta.human_done 求值。
    meta = {"human_done": json.dumps([entry], ensure_ascii=False)}
    return [{"kind": "done-human-row",
             "text": f"建落痕行 human({who}:{item})（{signer} 本线程无行）",
             "writes": 1, "draft": draft,
             "row": {"owner": signer, "state": "done", "ref": ref,
                     "kind": "check",
                     "src": f"slash-done-human:{ref}:{src_key or signer}",
                     "title": f"[human] {who}:{item} 已完成（{signer} 落痕）",
                     "meta": teamlib.fmt_meta(meta)}}]

# ---------- 第 3 步：定时扫描（老化／静默检出） ----------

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
    # 只认 kind=ask 或无 kind 旧行：decide 等带 due 的行到期默认归 team
    # reap（by940528-sudo/muse-ops#348），文员不误翻、不建否决行。
    if row.get("kind") == "ask" or (not row.get("kind") and row.get("due")):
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


def plan_aging(rows, now, stamps=None):
    """老化（收敛稿 §5 第 3 步）：/ask 到期默认生效翻转；
    到期无默认则只置 due_alerted 标记并留行内提示，不自动生效。"""
    actions = []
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
                    if a["src"] in _members(rows, stamps) and a["src"] != r["owner"]:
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
    return actions


SCAN_CYCLE_SEC = teamlib.SCAN_CYCLE_SEC  # 定时扫描周期；/ask 两轮无应答 = 已问行龄 >= 2 个周期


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


SILENCE_GRACE_MIN = 15  # 静默阈值宽限：阈值 = 戳内预定间隔 + 宽限（ops#198）
SILENCE_REF = "ops#198"  # 成员名下无活行可挂时，静默问行/升级行的 ref 正本单


def _silence_threshold(st, name=None):
    """静默阈值（秒）与来源文案：按戳 next_interval_min 机算
    （15 档 -> 30 分钟、45 档 -> 60 分钟）；戳无该字段回退 T1。"""
    if name in teamlib.AUTO_ASSIGN_EXCLUDED:
        # bai0 恒 45 分钟档：静默阈值按 45 档放宽 ≥2 小时
        # （by940528-sudo/muse-ops#361），漏一轮不误判缺席。
        return 2 * teamlib.T1_SEC, "阈值 120 分钟（≥2 小时）＝bai0 恒 45 档放宽（ops#309/#361）"
    interval = st.get("next_interval_min")
    if isinstance(interval, int) and interval > 0:
        thr_min = interval + SILENCE_GRACE_MIN
        return thr_min * 60, (f"阈值 {thr_min} 分钟＝预定间隔 {interval} 分钟"
                              f"＋{SILENCE_GRACE_MIN} 分钟宽限")
    return teamlib.T1_SEC, "阈值回退 T1=1 小时（戳无 next_interval_min）"


def plan_silence(rows, now, stamps):
    """静默检出（收敛稿 §5 第 3 步＋外部评审 P1-1/P1-2/P1-4，ops#198）。

    阈值按戳内预定间隔机算：next_interval_min + 15 分钟宽限（15 档
    30 分钟、45 档 60 分钟），戳无该字段回退 T1=1 小时。戳龄超阈值
    即落问行给当事人走 /ask 升级链（两轮无应答升级落池行，涉事成员除外），不以
    名下有未阻塞活行为前提：无未完行、全行合法等待同样落行，文案
    注明行况——断戳本身即须有人处置，不等用户发现。戳整体缺失 =
    无从核实，本轮跳过只留注记。跨轮抑制：已问未满两轮不重复
    /ask、升级行已建未关闭不重复升级；判据走 kind/meta 列（旧行
    回退标题）。问行/升级行 src 按人分键（clerk-silence-<代号>／
    clerk-silence-esc-<代号>）：iolive 以 src+kind 判重，全队共用
    一键会把第二人的问行与本人的升级行当重复吞掉。"""
    if not stamps:
        return [noop("静默检出跳过：戳源数据整体缺失（stamps 为空），"
                     "无法核实成员新鲜度，本轮不点名、不建行")]
    live = [r for r in rows if r["state"] != "done"]
    actions = []
    for name in sorted(stamps, key=teamlib.member_sort_key):
        st = stamps[name]
        if st is None:
            continue
        age = now - st["epoch"]
        thr_sec, thr_src = _silence_threshold(st, name)
        if age <= thr_sec:
            continue
        mine = [r for r in live if r["owner"] == name]
        work = [r for r in mine if not r["blocked_by"]
                and not _is_silence_row(r)]
        if work:
            row_state = ("有未阻塞行 " + "、".join(f"#{r['id']}" for r in work)
                         + " 在办")
        elif mine:
            row_state = "名下行全在合法等待"
        else:
            row_state = "名下无未完行"
        ref = (work[0]["ref"] if work
               else mine[0]["ref"] if mine else SILENCE_REF)
        ask = _silence_ask_row(mine)
        if ask is not None:
            asked_at = _epoch(ask["updated"])
            if now - asked_at >= 2 * SCAN_CYCLE_SEC:
                esc = _silence_esc_row(live, name)
                if esc is not None:
                    actions.append(noop(
                        f"L1 静默已升级：{name} 的升级行 #{esc['id']} 已建"
                        f"（{jst(_epoch(esc['updated']))}）且未关闭，跨轮抑制"
                        f"不重复升级；池内认领者处置前文员不再动作"))
                    continue
                actions.append({
                    "kind": "silence-escalate",
                    "text": (f"L1 升级：{name} 静默 {age // 60} 分钟（{thr_src}），"
                             f"文员 /ask 已两轮（>=60 分钟）无应答 -> 升级行进池"
                             f"（涉事成员 {name} 除外，有量者认领处置）；行况：{row_state}；"
                             f"升级行标题须含「静默升级 {name}」"
                             f"（跨轮去重键：未关闭的同键升级行在板则不再升级）"),
                    "writes": 1,
                    "draft": (f"@by940528-sudo 静默升级：{name} 静默超 {age // 60} 分钟"
                              f"且两轮未应答，已升级落池行；行况：{row_state}。"),
                    "row": {"owner": "pool", "state": "ready",
                            "ref": ref, "kind": "silence",
                            "src": f"clerk-silence-esc-{name}",
                            "title": f"[静默升级] {name} 静默两轮无应答，请池内认领者判读／改派（涉事 {name} 除外）",
                            "meta": teamlib.fmt_meta({"member": name, "esc": "1",
                                                              "exclude": name})}})
                continue
            actions.append(noop(
                f"L1 静默等待：{name} 已于 {jst(asked_at)} 被 /ask（行 #{ask['id']}），"
                f"未满两轮（已问 {(now - asked_at) // 60} 分钟 <60 分钟），"
                f"本轮不重复 /ask；下轮判读 {jst(asked_at + 2 * SCAN_CYCLE_SEC)}"
                f"（届时仍无应答则升级）"))
            continue
        actions.append({
            "kind": "silence-ask",
            "text": (f"L1 静默检出：{name} 戳龄 {age // 60} 分钟（>{thr_src}），"
                     f"{row_state} -> 文员 /ask 本人确认，两轮无应答升级"),
            "writes": 1,
            "draft": (f"@{name} 文员静默检出：你的戳已 {age // 60} 分钟未更新"
                      f"（{thr_src}），{row_state}。请回岗落戳；退避/限流只停从 pool "
                      f"认领新活，不得停跑 team next 落戳，已分配活照常推进。"),
            "row": {"owner": name, "state": "ready", "ref": ref,
                    "kind": "silence", "src": f"clerk-silence-{name}",
                    "title": f"[问] 静默确认：{name} 请回岗落戳",
                    "meta": teamlib.fmt_meta({"member": name})}})
    return actions


def plan_archive(rows, now):
    """done 超 24h 行归档：移 board-archive/，单轮上限 ARCHIVE_PER_RUN。"""
    cands = teamlib.archive_candidates(rows, now)
    return [{"kind": "archive-row",
             "text": f"归档行 #{r['id']}（done 超 24h，移 board-archive/）",
             "writes": 1, "draft": None, "archive": r["id"]}
            for r in cands[:teamlib.ARCHIVE_PER_RUN]]


def _branch_pushed_from_xrepo(ev):
    """跨仓快照 PR 头 -> {分支名: 最新头时刻 epoch}。xrepos 快照
    pr_heads/pr_checks 带 head_branch＋ts（by940528-sudo/muse-ops
    #309）；无开放 PR 的分支不在面内，判读记 unknown 不送池。"""
    out = {}
    for data in ((ev or {}).get("xrepo") or {}).values():
        if not data or data.get("error"):
            continue
        for key in ("pr_heads", "pr_checks"):
            for info in (data.get(key) or {}).values():
                if not info or not info.get("head_branch"):
                    continue
                ts = _epoch(info.get("ts"))
                if not ts and info.get("ts"):
                    try:
                        from datetime import timezone as _tz
                        ts = int(datetime.strptime(
                            str(info["ts"]), "%Y-%m-%dT%H:%M:%SZ"
                        ).replace(tzinfo=_tz.utc).timestamp())
                    except ValueError:
                        ts = 0
                if ts and ts > out.get(info["head_branch"], 0):
                    out[info["head_branch"]] = ts
    return out


def plan_lease_expired(rows, now, branch_pushed=None, stale_auto=None):
    """doing 租约判读回收（by940528-sudo/muse-ops#309，判据正本
    teamlib.lease_verdict）：分支推送续期中不回收；双条件 stale
    时影子期回 ready（owner 不变、meta stale_shadow 留痕），自动
    期送回 pool（meta returned_from/stale_lease 留痕）；分支事实
    unknown 只回 ready owner 不变、不送池。stale_auto 缺省读
    开关判读 teamlib.stale_lease_auto_resolve（env 紧急 override
    > 仓内文件 clerk/stale-lease-auto 正本 > 影子满一周门）。"""
    if stale_auto is None:
        stale_auto = teamlib.stale_lease_auto_from_env("CLERK", now)
    branch_pushed = branch_pushed or {}
    out = []
    for r in rows:
        if teamlib.is_held(r):
            continue  # /hold 暂停行不回收租约（ops#302，同 team reap）
        if r["state"] != "doing" or not r.get("lease_until") \
                or r["lease_until"] >= now:
            continue
        branch = r.get("branch") or ""
        pushed = branch_pushed.get(branch) if branch else None
        verdict = teamlib.lease_verdict(
            r, now, branch_pushed_at=pushed,
            branch_fact_known=bool(pushed))
        if not verdict["stale"] and not verdict["unknown"]:
            continue  # 推送续期/派单保护：零写保行
        meta = teamlib.parse_meta(r.get("meta") or "")
        meta.pop("dispatched", None)
        gen = int(r["gen"] or 0) + 1
        if verdict["stale"] and stale_auto:
            meta.update({"returned_from": r["owner"],
                         "returned_at": str(now),
                         "stale_lease": "returned"})
            out.append({"kind": "stale-lease-return",
                        "text": f"行 #{r['id']} stale-lease（租约过期且分支无新推送）→ 送回 pool（原 owner {r['owner']}，gen {r['gen']}→{gen}，meta returned_from 留痕）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"owner": "pool",
                                           "state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
        else:
            if verdict["stale"]:
                meta.update({"stale_shadow_from": r["owner"],
                             "stale_shadow_at": str(now)})
            why = ("影子期 would-return 留痕" if verdict["stale"]
                   else "分支事实 unknown 不送池")
            out.append({"kind": "lease-expired",
                        "text": f"行 #{r['id']} doing 租约过期 → ready（owner {r['owner']} 不变，gen {r['gen']}→{gen}；{why}）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
    return out


# ---------- transfer 暂存区清理（ops#87，T6） ----------

TRANSFER_DIR = "transfer"
TRANSFER_TTL_SEC = 48 * 3600  # 暂存时限：文件名时间戳 +48 小时过期
TRANSFER_KEEP = ("README.md",)  # 永不清
# 命名契约（transfer/README.md）：<from>-to-<to>-<YYYYMMDDHHMM JST>-<slug>.<ext>
# 过期判据只认文件名内嵌时间戳，机械可判、不查 git 历史。
TRANSFER_NAME_RE = re.compile(
    r"^(bai\d+)-to-(bai\d+)-(\d{12})-"
    r"([A-Za-z0-9][A-Za-z0-9_-]*)\.([A-Za-z0-9]+)$")


def parse_transfer_name(name):
    """暂存文件名 -> {from,to,placed(epoch),slug}；不合规返回 None。
    from==to、时间戳非真实日期均不合规。"""
    m = TRANSFER_NAME_RE.match(name or "")
    if not m or m.group(1) == m.group(2):
        return None
    try:
        placed = int(datetime.strptime(m.group(3), "%Y%m%d%H%M")
                     .replace(tzinfo=JST).timestamp())
    except ValueError:
        return None
    return {"from": m.group(1), "to": m.group(2),
            "placed": placed, "slug": m.group(4)}


def plan_transfer_cleanup(files, now):
    """transfer/ 过期清理（ops#87）：files 为 [{name, sha}] 或文件名列表，
    None 表示清单未取到（计划层跳过并出声，不当空目录；入口层
    bai0() 在 transfer_files 为 None 时回退读本地 transfer/ 目录
    清单、删除 sha 由 tree 快照补，故 gh 清单取失败实际走本地回退
    而非跳过——本地 checkout 即仓内现状，sha 校验兜底）。过期（放置时刻
    +48h <= now）-> transfer-expired 删除动作（iolive 走 Contents API
    DELETE 带 sha，提交信息留痕）；README 与未过期不动；命名不合规或
    时间戳在未来 1 小时以上 -> 不删、needs-human 真建行请处置
    （ops#94：带 row 载荷投递，owner 取可解析的放置者、解析不出
    落 pool，src 带文件名去重，同文件未 done 行在板不重建；无对应
    单据 ref 为空，与 emit 非法 owner 行同口径），直到放文件的人
    改名或自删后关行。"""
    if files is None:
        return [noop("transfer 清理跳过：暂存区文件清单未取到"
                     "（transfer_files 缺失），本轮不判过期")]
    actions = []
    for f in files:
        name = f.get("name") if isinstance(f, dict) else f
        sha = f.get("sha") if isinstance(f, dict) else None
        if not name or name in TRANSFER_KEEP:
            continue
        info = parse_transfer_name(name)
        if info is None or info["placed"] > now + 3600:
            why = ("命名不合规" if info is None
                   else f"时间戳 {jst(info['placed'])} 在未来")
            actions.append(needs_human(
                f"transfer/{name} {why}，文员不删；"
                f"请放文件的人按 transfer/README.md 命名改名或自删",
                f"transfer/{name} {why}，文员不会自动清理。"
                f"合规命名：<from>-to-<to>-<YYYYMMDDHHMM JST>"
                f"-<slug>.<ext>，48 小时过期即删。"
                f"改名或自删后关本行。",
                info["from"] if info else "pool", "",
                f"needs-human:transfer:"
                f"{'future' if info else 'badname'}:{name}",
                title=f"[问] transfer/{name} {why}，请改名或自删"))
            continue
        expires = info["placed"] + TRANSFER_TTL_SEC
        if now >= expires:
            actions.append({
                "kind": "transfer-expired",
                "text": (f"清 transfer/{name}（{info['from']}->{info['to']}，"
                         f"放置 {jst(info['placed'])}，48 小时已过期于 "
                         f"{jst(expires)}，过期即删不留档）"),
                "writes": 1, "draft": None,
                "delete_file": {"path": f"{TRANSFER_DIR}/{name}",
                                "sha": sha}})
    return actions


SLASH_SCAN_WINDOW_SEC = 3 * 3600  # 斜杠命令轮询扫描回看窗（见下）


def _comment_epoch(c):
    ts = c.get("created_at") or ""
    try:
        return int(datetime.fromisoformat(
            ts.replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None


def plan_slash_scan(ev, rows, now, stamps=None):
    """斜杠命令轮询扫描（ops#209＋by940528-sudo/muse-ops#302）：
    文员只有定时轮询后，近期评论里的斜杠命令由 schedule 轮扫描
    执行（/verdict 后果已由跨仓对账落行，不在此重复处理，EXP-0008）。
    证据面复用对账快照已取评论、零新增 REST：muse-pings 开放
    PR/Issue 评论（现行四命令 /blocked /handoff /ask /round＋
    Phase 3 五命令）、muse-ops 开放单评论与全仓开放 PR 评论
    （只执行 Phase 3 五命令 /hold /ready /close /handoff /done，
    工单正本在 muse-ops，命令须在工单线程可用；现行四命令扫描面
    不扩，/round 跨仓已有 plan_xrepo_rounds）。

    回看窗 3 小时：覆盖 schedule 投递延迟/丢弃造成的轮次间隔；
    窗外旧命令不重放（文员停机超窗的命令须重发或直接落板行）。
    窗内每轮重扫，幂等靠各 handler 的板上判据：/blocked 已登记
    不重登、/handoff 与五命令按行 meta 的来源评论标记短路（署名者
    同 ref 多行不逐轮级联）、/ask 按来源评论 src 去重（含已 done
    行）、/round 按 meta.rounds_src 去重、needs-human 的 src 带
    来源评论 id、含已 done 行去重。一条评论只执行优先级最高的一
    个命令（同现行口径）。同轮多条命令按评论时刻顺序规划，动作
    投影回本地行副本，后一条看到前一条的效果。noop 不产出
    （重扫日志不刷屏）；格式错误同事件时代只留 noop，不执行。"""
    xrepo = ev.get("xrepo") or {}
    legacy = ("/blocked", "/handoff", "/ask", "/round")
    phase3 = ("/hold", "/ready", "/close", "/handoff", "/done")
    priority = ("/blocked", "/hold", "/ready", "/close", "/done",
                "/handoff", "/ask", "/round")
    surfaces = []  # (repo, is_pr, comments dict, 允许命令, pr 正文表)
    for repo in sorted(xrepo):
        snap = xrepo.get(repo) or {}
        if snap.get("error"):
            continue
        pr_bodies = {str(pr.get("number")): pr.get("body") or ""
                     for pr in snap.get("open_prs") or []}
        if repo == "muse-pings":
            surfaces.append((repo, True, snap.get("pr_comments") or {},
                             legacy + phase3, pr_bodies))
            surfaces.append((repo, False, snap.get("issue_comments") or {},
                             legacy + phase3, {}))
        else:
            surfaces.append((repo, True, snap.get("pr_comments") or {},
                             phase3, pr_bodies))
            if repo == "muse-ops":
                surfaces.append((repo, False,
                                 snap.get("issue_comments") or {},
                                 phase3, {}))
    found = []
    for repo, is_pr, comments_by_num, allowed, pr_bodies in surfaces:
        for num, comments in comments_by_num.items():
            if not comments:
                continue
            for c in comments:
                body = c.get("body") or ""
                cmds = [cmd for cmd in priority
                        if cmd in allowed and has_command(body, cmd)]
                if not cmds:
                    continue
                ts = _comment_epoch(c)
                if ts is None or not (now - SLASH_SCAN_WINDOW_SEC
                                      <= ts <= now + 300):
                    continue
                if c.get("author_login") == "github-actions[bot]" \
                        or body.lstrip().startswith(PREFIX):
                    continue
                found.append((ts, c.get("id") or 0, repo, is_pr, num, c,
                              cmds, pr_bodies))
    found.sort(key=lambda x: (x[0], x[1]))
    projected = [dict(r) for r in rows]
    actions = []
    for _ts, _cid, repo, is_pr, num, c, cmds, pr_bodies in found:
        cev = {"repo": repo, "number": int(num),
               "body": c.get("body") or "",
               "comment_id": c.get("id"),
               "author_association": c.get("author_association"),
               "author_login": c.get("author_login"),
               "is_pr": is_pr,
               "thread_body": pr_bodies.get(str(num), "")}
        if not event_authorized(cev):
            continue
        cmd = cmds[0]
        if cmd == "/blocked":
            acts = plan_blocked(cev, projected, now)
        elif cmd == "/hold":
            acts = plan_hold(cev, projected, now, stamps)
        elif cmd == "/ready":
            acts = plan_ready(cev, projected, now, stamps)
        elif cmd == "/close":
            acts = plan_close_cmd(cev, projected, now, stamps)
        elif cmd == "/done":
            acts = plan_done_human(cev, projected, now, stamps)
        elif cmd == "/handoff":
            acts = plan_handoff(cev, projected, now, stamps)
        elif cmd == "/ask":
            acts = plan_ask(cev, projected, now, stamps)
        else:
            acts = plan_round(cev, projected, now, stamps)
        for a in acts:
            if a.get("kind") == "noop":
                continue
            row = a.get("row") or {}
            if row.get("src") and any(
                    r.get("src") == row["src"]
                    and r.get("kind") == row.get("kind")
                    and r["state"] != "done" for r in projected):
                continue
            actions.append(a)
            upd = a.get("update") or {}
            if upd.get("id") is not None:
                for r in projected:
                    if r["id"] == upd["id"]:
                        r.update(upd.get("set") or {})
            if a.get("done") is not None:
                for r in projected:
                    if r["id"] == a["done"]:
                        r["state"] = "done"
            if row:
                projected.append({"id": -len(projected) - 1,
                                  "state": "ready", "gen": 1,
                                  "blocked_by": [], "meta": "",
                                  "title": "", "ref": "", "owner": "",
                                  **row})
    return actions

def plan_scan(ev, rows, now, stamps):
    """定时扫描（每 30 分钟轮询）：斜杠命令扫描 -> 归档 -> 租约回收
    -> 老化 -> 静默检出 -> 跨仓对账（M7）-> 状态块维护（M11，含
    板况刷新）-> 轻单抽查判定 -> 复盘计数校验 -> transfer 过期清理
    （ops#87）-> ops 自动关单/催办（2026-12-12）-> 墙钟预算
    （C5 T2）。"""
    actions = []
    actions += plan_slash_scan(ev, rows, now, stamps)
    actions += plan_archive(rows, now)
    actions += plan_lease_expired(
        rows, now, branch_pushed=_branch_pushed_from_xrepo(ev))
    actions += plan_aging(rows, now, stamps)
    actions += plan_silence(rows, now, stamps)
    actions += plan_xrepo_reconcile(ev, rows, now, stamps)
    actions += plan_ops_issue_coverage(ev, rows, now)
    actions += plan_ops_comment_escalation(ev, rows, now, stamps)
    actions += plan_user_mention_scan(ev, rows, now, stamps)
    autoclose = plan_ops_autoclose(ev, rows, now, stamps)
    actions += autoclose
    actions += plan_close_when(
        ev, rows, now, stamps,
        exclude={(a.get("close_issue") or {}).get("number")
                 for a in autoclose if a.get("close_issue")})
    actions += plan_bookkeep_scan(ev, rows, now)
    actions += plan_light_sample_scan(ev, rows, now, stamps)
    actions += plan_recap_scan(ev, rows, now, stamps)
    actions += plan_wallclock_scan(ev, rows, now, stamps)
    actions += plan_transfer_cleanup(ev.get("transfer_files"), now)
    # 同轮去重（ops#438）：认领者 /close 时斜杠路径已销提议行＋关单，
    # B 级采纳/自收口不重复发关单与 row-done（二者不重复）。
    slash_closed = {(a.get("close_issue") or {}).get("number")
                    for a in actions
                    if str((a.get("comment") or {}).get("key") or "")
                    .startswith("slash-close-")}
    slash_done = {(a.get("update") or {}).get("id") for a in actions
                  if ((a.get("update") or {}).get("set") or {})
                  .get("state") == "done"}
    actions = [a for a in actions if not (
        (a.get("kind") == "row-done" and a.get("done") in slash_done)
        or (str((a.get("comment") or {}).get("key") or "")
            .startswith("b-proposal-accept-")
            and (a.get("close_issue") or {}).get("number")
            in slash_closed))]
    return actions


def plan_light_sample_scan(ev, rows, now, stamps=None):
    """轻单 1/3 抽查哈希判定（by940528-sudo/muse-ops#211 之 2.5，
    板行 1187）：轮询扫 muse-ops 开放单评论，见「轻单交件」声明
    （mech.LIGHT_T0 后）即按单号哈希 mod 3 机械判定，回判定评论
    写明抽中与否；抽中同动作落池行请认领者核证据关单（交件人
    涉事排除，meta exclude），未抽中判定评论即自关留痕依据。幂等双键：
    判定评论 key（已判定不重发）与落行 src（板+归档双查）；评论
    已发而落行失败时下轮只补行、不重发评论。评论读不到（None）
    的单本轮跳过，degraded 已由快照侧披露。只扫 muse-ops：轻单
    是非 PR 记录单、单据正本在 muse-ops，其余仓无开放单评论
    快照面（xrepos 只补 muse-ops），不新增 API 调用。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        comments = (data.get("issue_comments") or {}).get(str(n))
        if not comments:
            continue
        delivery = [c for c in comments
                    if mech.is_light_delivery(c.get("body") or "")
                    and (_iso_epoch(c.get("created_at")) or 0)
                    > mech.LIGHT_T0]
        if not delivery:
            continue
        sampled = mech.light_sampled("muse-ops", n)
        key = f"light-sample:muse-ops#{n}"
        judged = any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
                     for c in comments)
        if not judged:
            actions.append({
                "kind": "light-sample-verdict",
                "text": (f"轻单抽查判定 by940528-sudo/muse-ops#{n}："
                         f"{'抽中，落池行请认领者核证据关单' if sampled else '未抽中，可自关留痕'}"),
                "writes": 1, "draft": None,
                "comment": {"repo": "muse-ops", "number": n, "key": key,
                            "body": mech.light_verdict_body(
                                "muse-ops", n, sampled)}})
        src = f"light-sample-check:muse-ops#{n}"
        if sampled and src not in known_srcs:
            signer = parse_signer(delivery[0].get("body") or "")
            actions.append({
                "kind": "light-sample-row",
                "text": ("轻单抽中落池行请认领者核证据关单："
                         f"by940528-sudo/muse-ops#{n} 核证据关单"),
                "writes": 1, "draft": None,
                "row": {"owner": "pool", "state": "ready",
                        "ref": teamlib.make_ref("muse-ops", n),
                        "kind": "check", "src": src,
                        "title": (f"[轻单抽查] by940528-sudo/muse-ops#{n} "
                                  "哈希抽中，请池内认领者核证据关单（交件人涉事除外）"
                                  "（by940528-sudo/muse-ops#211 之 2.5）"),
                        "meta": teamlib.fmt_meta(
                            {"exclude": signer} if signer else {})}})
            known_srcs.add(src)
    return actions


def plan_recap_scan(ev, rows, now, stamps=None):
    """复盘计数校验报告（by940528-sudo/muse-ops#212 之 3.5，
    板行 1187）：轮询扫 muse-ops 已关闭单快照（xrepos 同一次
    closed 列表带出，零新增 API 调用）里的一档复盘结构化行，
    mech.recap_report 机械校验计数算术；每轮出报告一行（noop
    日志：校验数/异常数/按归口窗内累计），异常逐单落池行请认领者
    处置（src 幂等，板+归档双查），只看异常、不再每日全查。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    report = mech.recap_report(data.get("closed_issues") or [])
    if not report["checked"]:
        return []
    totals = "、".join(f"{k}＋{v}"
                       for k, v in sorted(report["totals"].items()))
    actions = [noop(
        f"复盘计数校验报告：校验 {report['checked']} 单，"
        f"异常 {len(report['anomalies'])} 单"
        + (f"，窗内累计 {totals}" if totals else ""))]
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    for an in report["anomalies"]:
        src = f"recap-check:muse-ops#{an['number']}"
        if src in known_srcs:
            continue
        problems = "；".join(an["problems"])
        actions.append({
            "kind": "recap-check-row",
            "text": ("复盘计数异常落池行请认领者处置："
                     f"by940528-sudo/muse-ops#{an['number']} {problems}"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready",
                    "ref": teamlib.make_ref("muse-ops", an["number"]),
                    "kind": "check", "src": src,
                    "title": (f"[复盘计数异常] by940528-sudo/muse-ops"
                              f"#{an['number']} {problems}，请池内认领者改账留痕"
                              "（by940528-sudo/muse-ops#212 之 3.5）"),
                    "meta": ""}})
        known_srcs.add(src)
    return actions


WALLCLOCK_PER_RUN = 10  # 单轮墙钟落行上限：存量超龄单分轮消化（同状态块节流口径）


def plan_wallclock_scan(ev, rows, now, stamps=None):
    """墙钟预算机械触发（C5 T2，板行 1729）：定时扫描 muse-ops
    开放单（新单统一开 muse-ops，墙钟正本在此；其余仓存量单
    不扫），按开单时刻＋大小类（mech.parse_size_class 机读
    声明，无声明中件 48h）判定阶段：50% 落池 check 行请认领
    者在单内留「墙钟过半」，100% 落池 check 行请认领者处置，
    100% 后次日仍未关落行给 bai0 升级。幂等：src 带单号＋
    阶段，板+归档双查，同阶段只落一次；阶段推进（50->100->
    bai0）逐级新落。轮次已耗尽（同 ref 链 rounds>=上限）的
    单不进墙钟段（spec：直接按轮次段走，不重复升级）。标题
    含总单/档案豁免（与无板行检出同口径）。单轮上限分轮消化
    并出声披露余量。边界：已分类停摆/停跳窗口扣除需事故
    台账开账面入快照，本期不扣——停摆期超龄单会照常落行，
    认领者在单内注明扣除即可销行，不静默误判关单。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or ())
    rounds_by_ref = {}
    for r in rows:
        rounds_by_ref[r["ref"]] = max(
            rounds_by_ref.get(r["ref"], 0), bookkeep.rounds_of(r))
    candidates = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        title = (issue.get("title") or "").strip()
        if any(mark in title for mark in OPS_ISSUE_COVERAGE_EXEMPT):
            continue
        ref = teamlib.make_ref("muse-ops", n)
        if rounds_by_ref.get(ref, 0) >= bookkeep.ROUND_LIMIT:
            continue
        size = mech.parse_size_class(title, issue.get("body") or "")
        stage, limit_h, age_h = mech.wallclock_stage(
            _iso_epoch(issue.get("created_at")), now, size)
        if stage is None:
            continue
        src = f"wallclock-{stage}:muse-ops#{n}"
        if src in known_srcs:
            continue
        candidates.append((age_h, n, title, ref, size, stage,
                           limit_h, src))
    candidates.sort(reverse=True)  # 最老先落，分轮消化不饿死老单
    actions = []
    for age_h, n, title, ref, size, stage, limit_h, src in \
            candidates[:WALLCLOCK_PER_RUN]:
        if stage == 50:
            owner, mark = "pool", "墙钟过半"
            ask = "请认领者在单内留「墙钟过半」并判读推进/拆分/关单"
        elif stage == 100:
            owner, mark = "pool", "墙钟到期"
            ask = "请认领者处置（推进/拆分/关单），次日仍未关文员升 bai0"
        else:
            owner, mark = "bai0", "墙钟升级"
            ask = "墙钟到期后次日仍未关，升 bai0 处置"
        actions.append({
            "kind": "wallclock-row",
            "text": (f"{mark}落行给 {owner}：by940528-sudo/muse-ops"
                     f"#{n} {size}上限 {limit_h}h，已开 {age_h:.0f}h"),
            "writes": 1, "draft": None,
            "row": {"owner": owner, "state": "ready", "ref": ref,
                    "kind": "check", "src": src,
                    "title": (f"[{mark}] by940528-sudo/muse-ops#{n}"
                              f"「{title[:40]}」{size}墙钟上限 "
                              f"{limit_h}h 已开 {age_h:.0f}h，{ask}"
                              f"（文员墙钟机械触发，"
                              f"by940528-sudo/muse-ops#349 T2）"),
                    "meta": teamlib.fmt_meta(
                        {"wallclock_stage": str(stage),
                         "size": size})}})
    capped = len(candidates) - WALLCLOCK_PER_RUN
    if capped > 0:
        actions.append(noop(
            f"墙钟落行本轮上限 {WALLCLOCK_PER_RUN} 项，"
            f"余 {capped} 项下轮续办（最老优先）"))
    return actions


BOOKKEEP_PER_RUN = 10  # 单轮状态块维护上限：存量补块分轮消化（熔断已删，此为单轮工作量节流）


def plan_bookkeep_scan(ev, rows, now):
    """M11 定时对账维护：拿跨仓快照（全仓开放单/PR 正文，xrepos 构建）
    与活板对账，状态块缺失/指针与活板不一致的产 patch-body 动作。
    只维护板上有对应行的线程（指针有所指）；单轮上限分轮消化。
    出声口径（B5）：全仓 error 已由对账段出声（main 2026-12-11
    起 muse-pings 本仓亦入对账），此处不重复报；任一仓 degraded
    （ops#94 起 truncated 改名逐项降级：列表超上限/非 list，后半截
    未维护）此处出声披露，不静默（旧 truncated 键兼容认）。
    轮次栏 live 优先（B5 防旧链覆盖）：有 live 审查行时只取其
    rounds（done 旧链不得覆盖 live 现值，返工/复审新行已继承
    链上计数）；无 live 审查行时才取同 ref 全部行最大值——跨
    仓计轮的计数可能只落在已 done 的承载行上，此时链最大值
    即现值，无 live 且全零时 used=None 保留块上原栏（live 行
    rounds=0 时 used=0，块上轮次栏随之抹除，B5 既有口径）。
    公平轮转（S3）：候选按轮次时刻旋转起点，持续失败的前排不
    永久堵住后排——每轮从不同位置开始消化上限。"""
    snap = ev.get("xrepo") or {}
    if not snap:
        return []
    by_ref = {}
    for r in rows:
        by_ref.setdefault(r["ref"], []).append(r)
    actions, candidates = [], []
    for repo in sorted(snap):
        data = snap.get(repo) or {}
        if data.get("error"):
            if repo not in XREPO_REPOS:
                actions.append(noop(
                    f"状态块对账：{repo} 快照读取失败（{data['error']}），"
                    f"本轮跳过该仓"))
            continue
        if data.get("truncated") or data.get("degraded"):
            deg = "；".join(data.get("degraded") or [])
            actions.append(noop(
                f"状态块对账：{repo} 列表命中上限被截断"
                + (f"／降级（{deg}）" if deg else "")
                + "，超出部分本轮未维护（下轮按 updated 序续扫）"))
        threads = [(it, False) for it in data.get("open_issues") or []]
        threads += [(it, True) for it in data.get("open_prs") or []]
        for it, is_pr in sorted(threads, key=lambda x: x[0].get("number") or 0):
            n = it.get("number")
            if n is None:
                continue
            ref = teamlib.make_ref(repo, n)
            mine = by_ref.get(ref) or []
            if not mine:
                continue
            used = None
            if is_pr:
                live_rev = [r for r in mine if is_review_row(r)
                            and r["state"] != "done"]
                if live_rev:
                    used = bookkeep.rounds_of(
                        max(live_rev, key=lambda r: r["id"]))
                else:
                    chain_used = max(
                        (bookkeep.rounds_of(r) for r in mine),
                        default=0)
                    if chain_used:
                        used = chain_used
            sb = status_block_action(repo, n, it.get("body") or "",
                                     mine, used)
            if sb is not None:
                candidates.append(sb)
    if candidates:
        rot = (now // 1800) % len(candidates)
        candidates = candidates[rot:] + candidates[:rot]
    actions += candidates[:BOOKKEEP_PER_RUN]
    capped = len(candidates) - BOOKKEEP_PER_RUN
    if capped > 0:
        actions.append(noop(
            f"状态块对账维护本轮上限 {BOOKKEEP_PER_RUN} 项，"
            f"余 {capped} 项下轮续办（候选起点按轮轮转）"))
    return actions


# ---------- 第 4 步：跨仓对账（M7，2026-12-11） ----------

XREPO_REPOS = xrepos.XREPO_REPOS  # 派生自仓注册表（teamlib.REPO_REGISTRY）：对账范围全仓（含 muse-pings 本仓只补开放 PR 审查行，见 plan_xrepo_reconcile）


_xrepo_linked = ghsource.linked_issue_numbers  # 唯一正本，不另立解析


def _xrepo_expected_reviewer(ref_rows, author):
    """该 PR 当前审查链的审查人：活审查/复审行优先，其次最近的
    done 审查行；owner=pool（未认领）或作者本人（打回转移后）
    不算审查人。认不出返回 None——池行未认领时任一成员（作者
    除外）的 /verdict 都算数，与 plan_verdict 只认行 owner 的
    本仓口径互补（池行 verdict 在本仓事件路因署名非 pool 而
    noop，ops#197）。"""
    cands = [r for r in ref_rows if is_review_row(r)
             and r["owner"] not in ("pool", author)]
    if not cands:
        return None
    cands.sort(key=lambda r: (r["state"] == "done",
                              -(r.get("updated") or 0)))
    return cands[0]["owner"]


def _xrepo_verdicts(comments, author, members, expected):
    """PR 评论 -> 有效 /verdict 列表（时刻升序）。有效＝格式可
    解析、附理由、署名是现算成员、非作者自审、评论作者与仓的
    关系过授权门（author_association 在场时判，缺失不拦——真实
    快照恒带该字段）、且署名与当前审查链审查人一致（expected
    为 None 时不限）。判读走 parse_verdict 唯一实现。"""
    out = []
    for c in comments or []:
        v = parse_verdict(c.get("body") or "")
        if not v or not v["reason"]:
            continue
        signer = parse_signer(c.get("body") or "")
        if not signer or signer not in members:
            continue
        assoc = c.get("author_association")
        if assoc and assoc not in ALLOWED_ASSOC:
            continue
        if author and signer == author:
            continue
        if expected and signer != expected:
            continue
        out.append({**v, "signer": signer, "cid": c.get("id"),
                    "ts": _iso_epoch(c.get("created_at"))})
    out.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
    return out


def _xrepo_row_covers(ref_rows, owner, mark, src, cid, sha7s, since_ts):
    """已有行是否已覆盖本次义务（文员自造行与手工兜底行同判，
    ops#197「手工兜底行已在板时不重落」）：同 ref 同 owner，且
    src 全等（文员行幂等键，done 亦算人工已处置不复活），或
    标题带 [返工]/[复审] 标记且含来源评论 id／相关头 sha7
    （手工行惯例写法），或标记行在事件时刻之后有更新（手工行
    未带 id/sha 时的兜底判据；上一轮的旧行更新时刻早于本轮
    事件，不误判覆盖）。"""
    for r in ref_rows:
        if r["owner"] != owner:
            continue
        if src and r.get("src") == src:
            return r
        title = r.get("title") or ""
        if mark not in title:
            continue
        if cid is not None and str(cid) in title:
            return r
        if any(s and s in title for s in sha7s):
            return r
        if since_ts and (r.get("updated") or 0) >= since_ts:
            return r
    return None


# ---------- ops#401：返工交件门（在途新头不触发复审/不计轮） ----------

REREVIEW_REQUEST_MARKS = ("请复审", "请求复审", "返工交件", "交件请复审")


def _open_rework_rows(ref_rows, author):
    """同 PR 作者名下未 done 的 [返工] 行（文员行与手工行同判）。
    有此行＝返工尚未交件：期间推的新头是在途提交，不是交件。"""
    if not author:
        return []
    return [r for r in ref_rows
            if r["owner"] == author and r["state"] != "done"
            and "[返工]" in (r.get("title") or "")]


def _author_rereview_request(comments, author, since_ts=None,
                             head7="", head_ts=None, until_ts=None):
    """作者明确请复审的评论（返工交件信号之一，ops#401）：署名
    作者、正文带请复审/返工交件标记、时刻在打回之后（until_ts
    给定时不晚于该时刻，计轮回放用）；给了当前头时还须指向该头
    （正文含头 sha7，或评论时刻不早于头提交时刻），免旧交件帖
    放行其后又推的在途新头。返回评论 dict 或 None。"""
    if not author:
        return None
    for c in comments or []:
        body = c.get("body") or ""
        if parse_signer(body) != author:
            continue
        if not any(m in body for m in REREVIEW_REQUEST_MARKS):
            continue
        ts = _iso_epoch(c.get("created_at"))
        if since_ts and ts and ts <= since_ts:
            continue
        if until_ts and ts and ts > until_ts:
            continue
        if head7 and head7 not in body and head_ts and ts \
                and ts < head_ts:
            continue
        return c
    return None


def _rework_submitted(ref_rows, comments, author, prev_ts, until_ts):
    """两次打回之间是否有返工交件信号（ops#401 计轮门）：作者
    请复审帖，或返工行在该窗口内 done（updated 落窗口）。两者
    皆无＝后一次打回审的是在途新头，属流程账不计轮。"""
    if _author_rereview_request(comments, author, since_ts=prev_ts,
                                until_ts=until_ts):
        return True
    for r in ref_rows:
        if (r["owner"] == author and r["state"] == "done"
                and "[返工]" in (r.get("title") or "")
                and prev_ts and until_ts
                and prev_ts < (r.get("updated") or 0) <= until_ts):
            return True
    return False


def _rounds_skip_set(ref_rows):
    """链上已判不计轮的 verdict 来源键集（meta.rounds_skip，
    ops#401）：在途新头打回判不计轮时落痕，返工行后来 done
    也不回头重计。"""
    out = set()
    for r in ref_rows:
        meta = teamlib.parse_meta(r.get("meta", ""))
        out.update(t.strip() for t in
                   (meta.get("rounds_skip") or "").split(",")
                   if t.strip())
    return out


def _pool_review_covers_head(row, head7, head_ts, verdict_ts):
    """未认领池审查行是否已覆盖 PR 当前头（板行 2671）：meta.head
    指当前头、标题带当前头 sha7，或标题带「复审」且行更新不早于
    新头推送（未带 sha 的手工复审行惯例）。覆盖当前头的池行就是
    现行审查义务载体——作者返工交件后手工落池请复审（活例
    muse-pings#121 板行 2658/2670），文员不得把它当被取代行销掉：
    derive 档替代复审行被抑制不落板，销池行即孤儿销行、PR 无在
    审行。旧头池行（标题指旧头、更新早于新头）不算覆盖。"""
    if (row.get("owner") != "pool" or row.get("state") != "ready"
            or not is_review_row(row)):
        return False
    if teamlib.parse_meta(row.get("meta", "")).get("head") == head7:
        return True
    title = row.get("title") or ""
    if head7 and head7 in title:
        return True
    since = head_ts or verdict_ts
    return bool(since and "复审" in title
                and (row.get("updated") or 0) >= since)


def plan_xrepo_verdict_rows(repo, data, rows, stamps=None):
    """⑤ verdict 返工/复审对账（ops#197）：跨仓 PR 评论不进本仓
    事件面，/verdict changes 后返工行、返工新头后复审行此前靠
    手工兜底。按开放 PR 的最新有效 verdict 与当前头判读：
    changes 且头未变 -> [返工] 行落作者；changes 且已有新头
    （verdict 绑头 sha 与当前头不一致，或无绑头时头提交时刻
    晚于 verdict 评论）-> [复审] 行指回原审查人（同一审查链，
    不重新落池）。幂等：文员行 src 带来源评论 id（复审另带新
    头 sha7），同 PR 同头同类行不重复建；手工兜底行与本仓
    事件路已转移的行算覆盖（见 _xrepo_row_covers）；义务已
    落到作者/原审查人后，未认领的池待审行被取代、自动收尾
    （与 ③ 同口径只动 pool/ready）。最新 verdict 为 approve
    时不动（合入走审查者本人）；作者认不出且需返工行、当前
    头未知、新头判不准时出声跳过，不盲落。全仓同跑：本仓
    事件路已处理的靠覆盖判据去重，池行 verdict 与返工复审
    由本段补齐。轮次计数由 plan_xrepo_rounds 同轮扫描计账
    （C5 T1）；本段新建返工/复审行继承链上 rounds 计数与
    rounds_src，计数器不随行更替丢失。返工交件门（ops#401）：
    作者返工行未 done 且未明确请复审时，新头是在途提交，不落
    可认领复审行（选不落行而非 blocked 行：返工行 done／请复审
    后下轮对账自然落行，不多一张等解锁的行）；存量文员自动
    复审行（ready、指当前头）同门自动销，手工行不销只出声。
    同 PR 同头复审只留一行：已有活复审行指当前头不另建，多张
    ready 重复行保留指名行（其次最早）、余者自动销重；池收尾
    永不销本轮判定的保留行（覆盖行与交件门明示不销的手工行）。
    未认领池审查行覆盖当前头时它本身就是保留行（板行 2671，
    判据 _pool_review_covers_head）：不另建指名行、不被池收尾
    取代销——旧口径「池行不作覆盖、建指名行同轮销池行」在
    derive 档失效（指名行被 plan() 抑制不落板、销行照执行，
    muse-pings#121 板行 2658/2670 两度误销），且作者手工落池
    即明示走池审。无活保留行、靠本轮新建复审行取代的池收尾
    销行带 review_chain_supersede 标记，derive 档随新建行一并
    抑制（替代义务未落板前不销存量行）；legacy 档照旧执行，
    新建行同轮落地承接。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    pr_heads = data.get("pr_heads") or {}
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue  # 无评论/读取失败（降级已披露）：无 verdict 可判
        if not any("/verdict" in (c.get("body") or "")
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        verdicts = _xrepo_verdicts(comments, author, members, expected)
        if not verdicts:
            continue
        v = verdicts[-1]
        if v["action"] != "changes":
            continue
        signer, cid = v["signer"], v["cid"]
        head = pr_heads.get(str(n)) or {}
        head_sha = head.get("sha") or ""
        if not head_sha:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 已打回（评论 {cid}）"
                f"但当前头未知，本轮不落行"))
            continue
        head7 = head_sha[:7]
        head_ts = _iso_epoch(head.get("ts"))
        if v["sha"]:
            new_head = not head_sha.startswith(v["sha"])
        elif head_ts and v["ts"]:
            new_head = head_ts > v["ts"]
        else:
            actions.append(noop(
                f"verdict 对账：{repo} PR #{n} 打回未绑头且头时刻"
                f"未知，判不准是否已有返工新头，本轮不落行"))
            continue
        keep_ids = set()  # 本轮判定保留、池收尾不得销的行
        if not new_head:
            if not author:
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 已打回（评论 "
                    f"{cid}）但作者代号认不出，返工行无处落"))
                continue
            src = f"xrepo-verdict-{repo}-{n}-c{cid}"
            cover = _xrepo_row_covers(
                ref_rows, author, "[返工]", src, cid,
                [v["sha"][:7] if v["sha"] else head7], v["ts"])
            if not cover:
                # 本仓事件路已把审查行转移给作者（meta.rounds_src
                # 记来源评论）：义务已落，不另建返工行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == author and is_review_row(r)
                     and f"c{cid}" in bookkeep.rounds_srcs(
                         teamlib.parse_meta(r.get("meta", "")))),
                    None)
            if not cover:
                reason = teamlib.clean_field(v["reason"])[:80]
                actions.append({
                    "kind": "rework-row",
                    "text": (f"verdict 对账建返工行给 {author}："
                             f"ref={ref}，{repo} PR #{n} 被 {signer} "
                             f"打回（评论 {cid}），板上无覆盖行"),
                    "writes": 1, "draft": None,
                    "row": {"owner": author, "state": "ready",
                            "ref": ref, "kind": "work", "src": src,
                            "title": (f"[返工] {repo} PR #{n} 打回"
                                      f"（{signer} /verdict changes"
                                      f"@{v['sha'][:7] if v['sha'] else head7}"
                                      f" 评论 {cid}）：{reason}；原分支"
                                      f"改完推新头后复审指回 {signer}"
                                      f"（文员对账自动落行，"
                                      f"by940528-sudo/muse-ops#197）"),
                            "meta": teamlib.fmt_meta(
                                {"verdict_cid": str(cid),
                                 "reviewer": signer,
                                 "head": head7,
                                 **_rounds_meta(ref_rows)})}})
        else:
            src = f"xrepo-rereview-{repo}-{n}-c{cid}-{head7}"
            open_rework = _open_rework_rows(ref_rows, author)
            requested = _author_rereview_request(
                comments, author, since_ts=v["ts"], head7=head7,
                head_ts=head_ts)
            if open_rework and not requested:
                # ops#401 交件门：在途新头不落可认领复审行；存量
                # 文员自动复审行指当前头且未认领的同门销掉，免
                # 审查者认领审在途头并机械计轮。手工行与已认领
                # 行不自动销，出声提示（其 verdict 不计轮，见
                # plan_xrepo_rounds 交件门）。
                ids = "、".join(f"#{r['id']}" for r in open_rework)
                actions.append(noop(
                    f"verdict 对账：{repo} PR #{n} 新头 {head7} "
                    f"为返工在途提交（返工行 {ids} 未 done、作者"
                    f"未请复审），不落复审行、不计轮"
                    f"（by940528-sudo/muse-ops#401）"))
                for r in ref_rows:
                    if (r["state"] != "done"
                            and "[复审]" in (r.get("title") or "")
                            and head7 in (r.get("title") or "")):
                        if ((r.get("src") or "").startswith(
                                "xrepo-rereview-")
                                and r["state"] == "ready"):
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账收尾：{repo} "
                                         f"PR #{n} 在途新头 {head7} "
                                         f"的自动复审行 #{r['id']} "
                                         f"被返工交件门销掉"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": r["id"]})
                        else:
                            keep_ids.add(r["id"])
                            actions.append(noop(
                                f"verdict 对账：{repo} PR #{n} "
                                f"复审行 #{r['id']} 指在途新头 "
                                f"{head7}（手工行或已认领），不"
                                f"自动销；该头 verdict 不计轮"
                                f"（by940528-sudo/muse-ops#401）"))
                cover = True  # 本轮不建行（交件门已处置）
            else:
                cover = _xrepo_row_covers(
                    ref_rows, signer, "[复审]", src, cid, [head7],
                    head_ts)
            if not cover:
                # 原审查人已持有指向当前头的活审查行：义务已在
                # 其名下，不另建复审行。
                cover = next(
                    (r for r in ref_rows
                     if r["owner"] == signer
                     and r["state"] != "done" and is_review_row(r)
                     and teamlib.parse_meta(
                         r.get("meta", "")).get("head") == head7),
                    None)
            if not cover:
                # 板行 2671：未认领池审查行已覆盖当前头（作者
                # 返工交件手工落池请复审）即保留行，不另建指名
                # 行、不被池收尾取代销；多张覆盖池行留最早、
                # 余者销重（保留行在板，销重不孤儿）。
                pool_covers = sorted(
                    (r for r in ref_rows
                     if _pool_review_covers_head(
                         r, head7, head_ts, v["ts"])),
                    key=lambda r: r["id"])
                if pool_covers:
                    cover = pool_covers[0]
                    for dup in pool_covers[1:]:
                        actions.append({
                            "kind": "row-done",
                            "text": (f"verdict 对账销重：{repo} "
                                     f"PR #{n} 同头 {head7} 池复审"
                                     f"行重复，保留 "
                                     f"#{cover['id']}、销 "
                                     f"#{dup['id']}（板行 2671）"),
                            "writes": 1, "draft": None,
                            "done": dup["id"]})
            if not cover:
                # ops#401 去重：同 PR 同头已有活复审行（手工行/
                # 他人行/已认领池行）即覆盖，不再建第二行；
                # 多张 ready 重复行保留指名行、余者销重。未认领
                # 池行覆盖当前头已在上段作保留行，不进此段。
                live_rr = sorted(
                    (r for r in ref_rows
                     if r["state"] != "done"
                     and not (r["owner"] == "pool"
                              and r["state"] == "ready")
                     and "[复审]" in (r.get("title") or "")
                     and head7 in (r.get("title") or "")),
                    # 指名行优先于已认领池行保留
                    key=lambda r: (r["owner"] == "pool", r["id"]))
                if live_rr:
                    cover = live_rr[0]
                    for dup in live_rr[1:]:
                        if dup["state"] == "ready":
                            actions.append({
                                "kind": "row-done",
                                "text": (f"verdict 对账销重：{repo} "
                                         f"PR #{n} 同头 {head7} "
                                         f"复审行重复，保留 "
                                         f"#{live_rr[0]['id']}、销 "
                                         f"#{dup['id']}"
                                         f"（by940528-sudo/"
                                         f"muse-ops#401）"),
                                "writes": 1, "draft": None,
                                "done": dup["id"]})
            if not cover:
                actions.append({
                    "kind": "rereview-row",
                    "text": (f"verdict 对账建复审行给 {signer}："
                             f"ref={ref}，{repo} PR #{n} 返工新头 "
                             f"{head7}，板上无覆盖行"),
                    "writes": 1, "draft": None,
                    "row": {"owner": signer, "state": "ready",
                            "ref": ref, "kind": "review", "src": src,
                            "title": (f"[复审] {repo} PR #{n} 返工新头 "
                                      f"{head7}：原审查人 {signer} "
                                      f"复审（打回评论 {cid}，文员"
                                      f"对账自动落行，"
                                      f"by940528-sudo/muse-ops#197）"),
                            "meta": teamlib.fmt_meta(
                                {"verdict_cid": str(cid),
                                 "head": head7,
                                 **_rounds_meta(ref_rows)})}})
        # 义务已落作者/原审查人（本轮新建或已有覆盖行）：未认领
        # 池待审行被取代，自动收尾，免他人再认领审旧头。本轮判
        # 定保留的行（覆盖行、交件门明示不销的手工行）不在收尾
        # 之列——保留行被同轮收尾销掉即孤儿销行、无替代行。
        # 板行 2671：新头无 verdict 时，若无活保留行、替代复审
        # 行只是本轮计划新建（derive 档被抑制不落板），收尾销行
        # 带 review_chain_supersede 标记随新建行一并抑制——PR
        # open 且当前头无 verdict 的审查行不得在替代义务未落板
        # 时被销。已有活保留行时收尾属销重、照常执行；头未变
        # （当前头已有 verdict）收尾照常执行。
        if isinstance(cover, dict):
            keep_ids.add(cover["id"])
        keeper_live = (isinstance(cover, dict)
                       and cover.get("state") != "done")
        supersede_only = new_head and not keeper_live
        already_done = {a["done"] for a in actions
                        if a["kind"] == "row-done"}
        for r in ref_rows:
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and is_review_row(r)
                    and r["id"] not in already_done
                    and r["id"] not in keep_ids):
                act = {
                    "kind": "row-done",
                    "text": (f"verdict 对账收尾：{repo} PR #{n} 已"
                             f"打回，池待审行 #{r['id']} 被返工/复审"
                             f"行取代，自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]}
                if supersede_only:
                    act["review_chain_supersede"] = True
                actions.append(act)
    return actions


def _rounds_carrier(ref_rows):
    """PR 链轮次计数承载行：live 行优先，其次全部行；同组取
    rounds 最大、id 最大者（最新链位）。无行返回 None。"""
    if not ref_rows:
        return None
    live = [r for r in ref_rows if r["state"] != "done"]
    pool = live or ref_rows
    return max(pool, key=lambda r: (bookkeep.rounds_of(r), r["id"]))


def _rounds_meta(ref_rows):
    """链上轮次计数 meta（rounds＋rounds_src 并集）：新建返工/
    复审行继承用；链上未计轮返回空 dict 不占 meta。"""
    carrier = _rounds_carrier(ref_rows)
    if carrier is None:
        return {}
    used = max((bookkeep.rounds_of(r) for r in ref_rows), default=0)
    if not used:
        skip = _rounds_skip_set(ref_rows)
        return {"rounds_skip": ",".join(sorted(skip)[-20:])} \
            if skip else {}
    srcs = {}
    for r in ref_rows:
        srcs.update(bookkeep.rounds_srcs(
            teamlib.parse_meta(r.get("meta", ""))))
    meta = {"rounds": str(used)}
    skip = _rounds_skip_set(ref_rows)
    if skip:
        meta["rounds_skip"] = ",".join(sorted(skip)[-20:])
    if srcs:
        meta["rounds_src"] = ",".join(
            f"{k}={v}" for k, v in list(srcs.items())[-20:]
            if v is not None)
    return meta


def _xrepo_round_cmds(comments, author, members, parties):
    """PR 评论 -> 有效 /round 计轮事件列表（时刻升序）。有效＝
    行首 /round 异议往返|改派重开、署名是现算成员且为当事人
    （作者或当前审查链审查人）、授权门同 _xrepo_verdicts。
    打回不走 /round（/verdict changes 自动计，防双计）。"""
    out = []
    for c in comments or []:
        rest = find_command(c.get("body") or "", "/round")
        if rest is None:
            continue
        event = next((e for e in ("异议往返", "改派重开")
                      if rest.startswith(e)), None)
        if event is None:
            continue
        signer = parse_signer(c.get("body") or "")
        if not signer or signer not in members:
            continue
        if parties and signer not in parties:
            continue
        assoc = c.get("author_association")
        if assoc and assoc not in ALLOWED_ASSOC:
            continue
        out.append({"event": event, "signer": signer,
                    "cid": c.get("id"),
                    "ts": _iso_epoch(c.get("created_at"))})
    out.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
    return out


def plan_xrepo_rounds(repo, data, rows, stamps=None,
                      archived_srcs=()):
    """⑦ 跨仓轮次机械计数（C5 T1，板行 1729）：跨仓 PR 评论不
    进本仓事件面，/verdict changes 与 /round 此前不计轮、靠人
    工对账。对账扫描按开放 PR 评论全集重演计轮事件（打回＋
    异议往返＋改派重开，判读与本仓事件路同口径），以来源评论
    id 幂等：已记入链上任一行 meta.rounds_src 的事件不重复
    +1，新事件逐条累加并落轮次账评论（落关联单，key 幂等）、
    已用=2 落池行调和、>=3 落 decide 行进池（rounds_actions
    同组动作，行 src 板+归档双查去重）。计数写回承载行 meta
    （_rounds_carrier），状态块轮次栏由 plan_bookkeep_scan 自动
    对账呈现（live 审查行优先、无 live 时取链最大值），两处不
    再人工对。无承载行（板上无
    该 PR 任何行）本轮跳过，建行归对账 ① 下轮再计。返工交件
    门（ops#401）：首轮打回照计；其后打回须在上一打回之后有
    返工交件信号（作者请复审帖，或返工行窗口内 done），或其间
    有 approve 开新周期，才计轮；无信号＝审的是在途新头，流程
    账不计轮，来源键落 meta.rounds_skip 留痕防后来重计。已计
    过轮的存量事件（rounds_src 在册）不回头改账，纠正走裁决。
    同头同结论去重（板行 2244）：同一审查人对同一头（绑头 sha
    前 7 位）重提同一打回结论（理由，理由已空白归一）只计
    一轮——机读行补提等机械重提不是新一轮审查，期间哪怕有返工
    交件信号也不计（头没变即无新代码可审）；重复来源落
    rounds_skip 留痕。未绑头的 verdict 判不准是否同头，不去重，
    仍走交件门。同头不同结论（理由不同）照常按新事件判读。
    去重键只登记真正计过轮的事件（本轮新计，或已在 rounds_src
    的存量已计）：in_transit skip（首提审在途新头、根本没计过）
    与 rounds_skip 存量 skip 都不登记——否则作者交件后审查人
    同头同结论重提会被误当重复吞掉、该头这一轮永不计数
    （板行 2286，bai4 打回 7672551759）。approve 开新周期后
    同头同结论再打回是新周期的新判读，同样不去重、照交件门
    计轮（approve 本身即开新周期信号）；该次计轮后无新 approve
    的同头同结论重提仍去重。"""
    actions = []
    members = _members(rows, stamps)
    pr_comments = data.get("pr_comments") or {}
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(archived_srcs or ())
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        comments = pr_comments.get(str(n))
        if not comments:
            continue
        if not any(("/verdict" in (c.get("body") or "")
                    or "/round" in (c.get("body") or ""))
                   for c in comments):
            continue
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        carrier = _rounds_carrier(ref_rows)
        if carrier is None:
            continue
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        expected = _xrepo_expected_reviewer(ref_rows, author)
        parties = {x for x in (author, expected) if x}
        all_verdicts = _xrepo_verdicts(comments, author,
                                       members, expected)
        events = [{"event": "打回", "signer": v["signer"],
                   "cid": v["cid"], "ts": v["ts"],
                   "sha": v.get("sha"), "reason": v.get("reason") or ""}
                  for v in all_verdicts if v["action"] == "changes"]
        events += _xrepo_round_cmds(comments, author, members,
                                    parties)
        if not events:
            continue
        events.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
        seen = {}
        for r in ref_rows:
            seen.update(bookkeep.rounds_srcs(
                teamlib.parse_meta(r.get("meta", ""))))
        used = max((bookkeep.rounds_of(r) for r in ref_rows),
                   default=0)
        meta = teamlib.parse_meta(carrier.get("meta", ""))
        skip = _rounds_skip_set(ref_rows)
        new_events, new_skips = [], []
        prev_changes_ts = None
        # 同头同结论去重键 -> 该键真正计轮的时刻（板行 2244/2286）
        verdict_keys = {}
        approve_ts = [v["ts"] for v in all_verdicts
                      if v["action"] != "changes" and v["ts"]]
        for e in events:
            src_key = f"c{e['cid']}"
            if e["event"] != "打回":
                # /round 不走交件门（经手人声明照计）
                if src_key not in seen:
                    used += 1
                    seen[src_key] = used
                    bookkeep.with_round_src(meta, src_key, used)
                    new_events.append((e, used))
                continue
            dedup_key = None
            if e.get("sha"):
                dedup_key = (e["signer"], e["sha"][:7],
                             e.get("reason") or "")
            if dedup_key is not None and dedup_key in verdict_keys \
                    and not any(
                        verdict_keys[dedup_key] is not None
                        and verdict_keys[dedup_key] < t
                        <= (e["ts"] or 0) for t in approve_ts):
                # 同头同结论重提（机读行补提等）：不计轮、不更新
                # 上一打回时刻（同一事件），来源落 rounds_skip。
                # 已在 rounds_src 的存量重复不回头改账，只跳过。
                # 计轮后有 approve 开新周期则不走这里：新周期
                # 同头同结论再打回是新判读，照交件门计轮。
                if src_key not in seen and src_key not in skip:
                    skip.add(src_key)
                    new_skips.append({**e, "skip_why": "dup"})
                continue
            in_transit = (
                prev_changes_ts is not None
                and not any(prev_changes_ts < t <= (e["ts"] or 0)
                            for t in approve_ts)
                and not _rework_submitted(
                    ref_rows, comments, author,
                    prev_changes_ts, e["ts"]))
            prev_changes_ts = e["ts"] or prev_changes_ts
            if src_key in seen:
                # 存量已计事件：登记去重键（其后同头同结论
                # 重提才判得准重复），不重复计轮。
                if dedup_key is not None:
                    verdict_keys[dedup_key] = e["ts"]
                continue
            if src_key in skip:
                # rounds_skip 存量（在途 skip／重复 skip）没计过
                # 轮，不登记去重键：交件后同头同结论重提须能
                # 计新轮；重复 skip 的原计轮事件在全集重演中
                # 先到、已登记，不靠本条登记。
                continue
            if in_transit:
                # 在途 skip 不登记去重键（板行 2286）：首提没
                # 计过，交件后同头同结论重提照交件门计轮。
                skip.add(src_key)
                new_skips.append(e)
                continue
            used += 1
            seen[src_key] = used
            bookkeep.with_round_src(meta, src_key, used)
            new_events.append((e, used))
            if dedup_key is not None:
                verdict_keys[dedup_key] = e["ts"]
        if new_skips:
            meta["rounds_skip"] = ",".join(sorted(skip)[-20:])
            for e in new_skips:
                why = ("与先前同头同结论打回重复（重提不重复计轮，"
                       "板行 2244）"
                       if e.get("skip_why") == "dup" else
                       "审的是返工未交件的在途新头，不计轮"
                       "（by940528-sudo/muse-ops#401）")
                actions.append(noop(
                    f"跨仓计轮 {repo} PR #{n}：打回评论 {e['cid']} "
                    f"{why}"))
            if not new_events:
                actions.append({
                    "kind": "rounds-skip",
                    "text": (f"跨仓计轮 {repo} PR #{n}：不计轮"
                             f"来源落承载行 #{carrier['id']} "
                             f"meta.rounds_skip"),
                    "writes": 1, "draft": None,
                    "update": {"id": carrier["id"],
                               "set": {"meta":
                                       teamlib.fmt_meta(meta)}}})
        if new_events:
            meta["rounds"] = str(used)
            actions.append({
                "kind": "rounds-count",
                "text": (f"跨仓计轮 {repo} PR #{n}：新计 "
                         f"{len(new_events)} 轮，已用 {used}/"
                         f"{bookkeep.ROUND_LIMIT}（承载行 "
                         f"#{carrier['id']}）"),
                "writes": 1, "draft": None,
                "update": {"id": carrier["id"],
                           "set": {"meta": teamlib.fmt_meta(meta)}}})
        # 落账动作组：新计事件逐条出账（评论 key 幂等）。无新计
        # 时不重发账评论（防每轮扫描重复查评论面；计数正本在
        # meta＋状态块轮次栏，账评论失败由下一计轮事件的累计
        # 账呈现），只在两段升级行缺失时补产行动作（src 双查）。
        emit = list(new_events)
        if not emit and used >= bookkeep.ROUND_LIMIT - 1:
            counted = [e for e in events
                       if f"c{e['cid']}" in seen]
            if counted:
                emit = [(counted[-1], used)]
        for e, e_used in emit:
            if not e_used:
                continue
            syn_ev = {"repo": repo, "number": n,
                      "thread_body": pr.get("body") or "",
                      "body": "", "comment_id": e["cid"]}
            for a in rounds_actions(syn_ev, carrier, e_used,
                                    e["event"], e["signer"]):
                if not new_events and a.get("comment"):
                    continue
                if a.get("row") and a["row"].get("src") in known_srcs:
                    continue
                actions.append(a)
                if a.get("row"):
                    known_srcs.add(a["row"].get("src"))
    return actions


CI_RED_GRACE_SEC = 20 * 60  # mergeable_state 退路判红的头龄门槛：
# unstable/blocked 只说「检查未全过」，分不清在跑与已红；本队 CI
# 均为分钟级，头龄超 20 分钟仍未全过按已红判（文员 30 分钟一轮，
# 误报窗只剩超长 CI，作者回帖说明即可销行）。check-runs 精确
# 读数在位时不走此门槛，红即落行。
CI_FAIL_CONCLUSIONS = frozenset({
    "failure", "timed_out", "cancelled", "action_required",
    "startup_failure"})


def _ci_run_order(c):
    """同一检查多跑的先后键：check-run id 单调递增最可靠，其次
    完成/开始时刻（ISO 串可直接比）。旧快照两者皆缺时为 (0, "")，
    由 _ci_name_state 的结论优先级兜底判读。"""
    rid = c.get("id")
    return (rid if isinstance(rid, int) and not isinstance(rid, bool)
            else 0,
            c.get("completed_at") or c.get("started_at") or "")


def _ci_name_state(runs):
    """同名检查多跑 -> red/pending/green，只认有效结论一跑：
    以最新完成跑为准（重跑覆盖旧结论）；cancelled 不是对代码的
    裁决——concurrency 取消重复跑时同名常有 cancelled 与 success
    并存（活例 muse-pings#99 头 b137906 误落返工行 2048），同名
    已有 success 且其后无硬失败时 cancelled 不判红；cancelled
    独存仍 red（检查未过、待作者重跑）；cancelled 后同名在跑为
    pending 不落行。先后键全缺（旧快照/夹具）时结论优先级兜底：
    硬失败 > success > cancelled——success 覆盖 cancelled 判绿，
    failure 与 success 并存分不清先后则保守判红。"""
    completed = [c for c in runs if c.get("status") == "completed"]
    running = [c for c in runs if c.get("status") != "completed"]
    if not completed:
        return "pending"
    def prio(c):
        concl = c.get("conclusion")
        if concl in CI_FAIL_CONCLUSIONS and concl != "cancelled":
            return 3
        return 1 if concl == "cancelled" else 2
    latest = max(completed, key=lambda c: (_ci_run_order(c), prio(c)))
    concl = latest.get("conclusion")
    if concl == "cancelled":
        successes = [c for c in completed
                     if c.get("conclusion") == "success"]
        if successes:
            last_ok = max(_ci_run_order(c) for c in successes)
            hard_after = any(
                c.get("conclusion") in CI_FAIL_CONCLUSIONS
                and c.get("conclusion") != "cancelled"
                and _ci_run_order(c) > last_ok for c in completed)
            if not hard_after:
                concl = "success"  # 被同名 success 覆盖，不判红
    if concl == "cancelled" and any(
            _ci_run_order(c) >= _ci_run_order(latest) for c in running):
        return "pending"  # 取消后同名重跑在飞，等结论不落行
    if concl in CI_FAIL_CONCLUSIONS:
        return "red"
    # 同名更新一跑在飞（或先后不明）：等它出结论，不抢先判绿销行；
    # 已红则不走此路（红已成事实，重跑回绿后自动销）。
    if any(_ci_run_order(c) >= _ci_run_order(latest) for c in running):
        return "pending"
    return "green"


def _ci_state(info, now):
    """pr_checks 一项 -> (state, 红项名列表)。state ∈ red/green/
    pending/unknown。精确读数优先：按检查名分组、每名只认有效
    结论一跑（判据见 _ci_name_state，同名多跑不互相误伤）；任一
    名 red 即 red（哪怕还有在跑项，红已成事实）；无红有 pending
    即 pending；全绿（无检查项亦然——无 CI 的 PR 不欠义务）
    green。读数缺失（令牌无 Checks 权限）退 mergeable_state：
    clean/has_hooks green，unstable/blocked 且头龄过门槛 red、
    未过 pending，dirty（冲突，非 CI 义务）/behind/unknown/空
    unknown 不落行。"""
    checks = info.get("checks")
    if checks is not None:
        by_name = {}
        for c in checks:
            by_name.setdefault(c.get("name") or "", []).append(c)
        states = {name: _ci_name_state(runs)
                  for name, runs in by_name.items()}
        failed = [name for name, s in states.items() if s == "red"]
        if failed:
            return "red", failed
        if "pending" in states.values():
            return "pending", []
        return "green", []
    ms = info.get("mergeable_state") or ""
    if ms in ("clean", "has_hooks"):
        return "green", []
    if ms in ("unstable", "blocked"):
        head_ts = _iso_epoch(info.get("ts"))
        if head_ts and now - head_ts >= CI_RED_GRACE_SEC:
            return "red", []
        return "pending", []
    return "unknown", []


def plan_xrepo_ci_rows(repo, data, rows, now, stamps=None):
    """⑥ CI 红提醒（用户 2026-12-13 02:58 JST 先行件）：现行文员
    此前不读 CI，红了靠作者自查/审查人肉眼（by940528-sudo/muse-ops#273 型漏报）；
    新工具 check_green 谓词（by940528-sudo/muse-ops#312，Phase 5）
    落地前先行过渡，口径对齐：CI 红是作者义务、派生返工行、
    回绿自动销。判读见 _ci_state（精确 check-runs 优先，令牌
    无 Checks 权限时 mergeable_state 持续判读）。去重三道：src=
    clerk-ci-<仓>-<号>-<头7> 同头活行不重落；iolive (kind,src)
    活行去重；手工返工行已覆盖（同 ref 同作者、标题带头7 与
    CI 字样）不另落。回绿（含推新头转绿）自动销该 PR 全部活
    clerk-ci 行（ready/doing 皆销，义务已客观满足）；PR 已关闭
    同销。作者认不出落 pool check 行请认领判作者，不静默。"""
    actions = []
    members = _members(rows, stamps)
    pr_checks = data.get("pr_checks") or {}
    open_nums = {p.get("number") for p in data.get("open_prs") or []}
    closed_nums = {p.get("number") for p in data.get("closed_prs") or []}
    src_prefix = f"clerk-ci-{repo}-"
    # PR 已关闭：活 clerk-ci 行自动销（与 ③ 收尾同理，义务随 PR
    # 关闭消灭；窗口外关闭快照看不见，属已知边界）。
    for r in rows:
        if r["state"] == "done":
            continue
        src = r.get("src") or ""
        if not src.startswith(src_prefix):
            continue
        tail = src[len(src_prefix):].split("-", 1)[0]
        if tail.isdigit() and int(tail) in closed_nums \
                and int(tail) not in open_nums:
            actions.append({
                "kind": "row-done",
                "text": (f"CI 红提醒收尾：{repo} PR #{tail} 已关闭，"
                         f"CI 返工行 #{r['id']} 自动置 done"),
                "writes": 1, "draft": None, "done": r["id"]})
    for pr in data.get("open_prs") or []:
        n = pr.get("number")
        if n is None:
            continue
        info = pr_checks.get(str(n))
        if not info or not info.get("sha"):
            continue  # 快照无此面（旧夹具）/读取失败已降级披露
        state, failed = _ci_state(info, now)
        ref = teamlib.make_ref(repo, n)
        ref_rows = [r for r in rows
                    if teamlib.normalize_ref(r.get("ref") or "")
                    == ref]  # ref 异写法同判（板行 2671）
        live_ci = [r for r in ref_rows if r["state"] != "done"
                   and (r.get("src") or "").startswith(
                       f"{src_prefix}{n}-")]
        if state == "green":
            for r in live_ci:
                actions.append({
                    "kind": "row-done",
                    "text": (f"CI 红提醒收尾：{repo} PR #{n} 当前头 "
                             f"{info['sha'][:7]} CI 已全过，返工行 "
                             f"#{r['id']} 自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]})
            continue
        if state != "red":
            continue  # pending/unknown 不落行，下轮再判
        head7 = info["sha"][:7]
        src = f"{src_prefix}{n}-{head7}"
        if any(r.get("src") == src for r in live_ci):
            continue  # 同头已落行，去重
        ml = parse_machine_line(pr.get("body") or "", members)
        author = ml.get("author")
        if not author and (pr.get("title") or "").startswith("["):
            author = parse_signer(pr.get("title") or "")
        if author and any(
                r["owner"] == author and r["state"] != "done"
                and head7 in (r.get("title") or "")
                and "CI" in (r.get("title") or "")
                for r in ref_rows):
            continue  # 手工返工行已覆盖本头 CI 义务
        if failed:
            detail = "红项：" + "、".join(failed[:5])
        else:
            detail = (f"mergeable_state={info.get('mergeable_state')}"
                      f" 持续未全过（令牌无 check-runs 读权限"
                      f" {info.get('checks_error') or '未知'}，红项以"
                      f" PR Checks 页为准）")
        owner = author or "pool"
        kind = "work" if author else "check"
        actions.append({
            "kind": "ci-rework-row",
            "text": (f"CI 红提醒建返工行给 {owner}：ref={ref}，"
                     f"{repo} PR #{n} 当前头 {head7} CI 未过"
                     f"（{detail}），板上无覆盖行"),
            "writes": 1, "draft": None,
            "row": {"owner": owner, "state": "ready", "ref": ref,
                    "kind": kind, "src": src,
                    "title": (f"[返工] {repo} PR #{n} CI 未过"
                              f"（头 {head7}）：{detail}；作者"
                              f"{' ' + author if author else '（认不出，认领者判作者）'}"
                              f" 修 CI 推新头、复查全绿后回帖，"
                              f"回绿文员自动销本行（文员对账自动"
                              f"落行，用户 2026-12-13 先行件，"
                              f"check_green 正本 "
                              f"by940528-sudo/muse-ops#312）"),
                    "meta": teamlib.fmt_meta(
                        {"head": head7, "ci": "red"})}})
    return actions


def _clerk_review_src_pr(src, repo):
    """文员自造审查行 src -> PR 号（板行 1713 对账收尾③扩围）：
    事件路点名行 pr-<号>（本仓，ref 复核把关）、对账池行
    xrepo-pr-<仓>-<号>、复审行 xrepo-rereview-<仓>-<号>-c<评论>-<头7>。
    其余 src（人工行、pr-<号>:machine-line 等）返回 None 不碰。"""
    # pr-<号> 只认本仓（事件路只达 muse-pings，src 不带仓名，
    # 他仓同号 PR 关闭不得误销）；xrepo-* src 自带仓名。
    m = ((re.fullmatch(r"pr-(\d+)", src or "")
          if repo == "muse-pings" else None)
         or re.fullmatch(rf"xrepo-pr-{re.escape(repo)}-(\d+)", src or "")
         or re.fullmatch(
             rf"xrepo-rereview-{re.escape(repo)}-(\d+)-c\d+-[0-9a-f]+",
             src or ""))
    return int(m.group(1)) if m else None


def _clerk_esc_src_pr(src, repo):
    """审催行 src=clerk-review-esc-<仓>-<号> -> PR 号，其余 None。"""
    m = re.fullmatch(rf"clerk-review-esc-{re.escape(repo)}-(\d+)",
                     src or "")
    return int(m.group(1)) if m else None


def _is_clerk_auto_review_src(src):
    """文员自造一审行 src：跨仓对账池行 xrepo-pr-<仓>-<号>／本仓
    事件路点名行 pr-<号>。手工行 src 为空或人名，不在此列。"""
    return bool(re.fullmatch(r"xrepo-pr-.+-\d+", src or "")
                or re.fullmatch(r"pr-\d+", src or ""))


def plan_review_dedup(rows):
    """⑧ 一审行同 ref 事后销重（板行 2299）：手工带依赖门审查行
    与文员跨仓自动行竞态双建（实证板行 2294/2295，updated 差
    5 秒，快照判据防不住）后，同 ref 出现两张活一审行。保留行
    判据：依赖门目标（有行 blocked_by 挂它）＞已认领（owner 非
    pool）＞手工行＞最早行——依赖门不因销重悬空，等于合并依赖
    门到保留行。冗余行是文员自动行且 ready 未认领（pool）时
    自动置 done；冗余行已被认领或为手工行时不强销（不夺已接手
    的活、不删手工标题里的门控说明），出声提示认领者按让路
    规矩销账。复审/复核/二审/返工行不计入（判据正本
    teamlib.is_first_review_row）；done 行不参与。"""
    actions = []
    gate_targets = set()
    for r in rows:
        if r["state"] == "done":
            continue
        for b in r.get("blocked_by") or []:
            if str(b).isdigit():
                gate_targets.add(int(b))
    by_ref = {}
    for r in rows:
        if r["state"] == "done" or not teamlib.is_first_review_row(r):
            continue
        ref = teamlib.normalize_ref(r.get("ref") or "")
        if ref:
            by_ref.setdefault(ref, []).append(r)
    for ref in sorted(by_ref):
        group = by_ref[ref]
        if len(group) < 2:
            continue

        def keeper_key(r):
            return (r["id"] not in gate_targets,
                    r["owner"] == "pool",
                    _is_clerk_auto_review_src(r.get("src")),
                    r["id"])

        keeper = min(group, key=keeper_key)
        for r in sorted(group, key=lambda x: x["id"]):
            if r["id"] == keeper["id"]:
                continue
            if (r["state"] == "ready" and r["owner"] == "pool"
                    and _is_clerk_auto_review_src(r.get("src"))):
                actions.append({
                    "kind": "row-done",
                    "text": (f"一审行去重销重：ref={ref} 已有保留行"
                             f" #{keeper['id']}（owner={keeper['owner']} "
                             f"{keeper['state']}"
                             f"{'、依赖门目标' if keeper['id'] in gate_targets else ''}），"
                             f"文员自动行 #{r['id']}（src={r.get('src')} "
                             f"ready 未认领）自动置 done，防双认领双审"),
                    "writes": 1, "draft": None, "done": r["id"]})
            else:
                actions.append(noop(
                    f"一审行重复待让路：ref={ref} 活一审行 "
                    f"{'、'.join('#' + str(x['id']) for x in group)} "
                    f"并存，保留行判为 #{keeper['id']}；冗余行 "
                    f"#{r['id']}（owner={r['owner']} {r['state']}）"
                    f"已被认领或为手工行，文员不强销，请认领者读回"
                    f"双行后让路销账"))
    return actions


def plan_xrepo_reconcile(ev, rows, now, stamps=None, planned_refs=frozenset()):
    """跨仓对账（M7）：拿全仓快照（ev["xrepo"]，xrepos 构建或夹具注入）
    与活板对账，只补有真实消费者的缺，不新造动作类型：
    ① 全仓开放 PR 在板上无对应审查行 -> 建池子审查行（kind=review、
       owner=pool；ref 写法走 teamlib.make_ref，如 exp#15；机读行读得到
       执行人时标题标「作者 X 不自审」，认领排除在 team 侧按 CR 规矩）。
       对应行含 done 在内一律算「已有」——人工已处理的状态不复活、
       不覆盖；行在 live 板外（已归档）时快照看不见，属已知边界。
       planned_refs＝本轮事件路已规划建行的 ref（本仓 pr-opened 同轮
       已产 review-row 动作）：板上还看不见，先排除防同轮双建。
    ② 其余仓已合入 PR 以 Closes／机读行关联到同仓单据、单据仍 open 且
       正文声明机械关闭条件 -> 走 M1 的关单＋回执评论载荷（comment key
       带仓名防跨仓撞键；同轮多 PR 关同一单只产一组动作）。幂等：
       第一道是快照里的单据状态（已关即跳过），第二道是 iolive 的
       评论标记查存；审查行幂等靠板上 ref＋kind 判据与 iolive 的
       (kind, src) 去重，src 带仓名与 PR 号（xrepo-pr-<仓>-<号>）。
    ③ 收尾（ops#195，板行 1713 扩围）：文员自造审查行
       （src=pr-<号> 事件路点名行／xrepo-pr-<仓>-<号> 池行／
       xrepo-rereview-<仓>-<号>-c<评论>-<头7> 复审行）对应 PR
       已不在 open（在 closed_prs 窗口内，含未合入关闭）、行仍
       ready 未认领（owner=pool 或点名审查者）-> 自动置 done
       留据。审催行（src=clerk-review-esc-<仓>-<号>）ready 且
       对应 PR 已关闭（窗口内）或其 meta.review_row 审查行已
       done -> 同销（活例板行 1671 催已 done 的 1627；后一判据
       不受 closed 窗口限）。doing 行一律不碰（已被接手，留本人
       按 claim 简报读回收尾）。窗口外的关闭 PR 快照看不见，
       属已知边界（与 ② 同窗同源），靠 claim 简报读回兜底。
    ④ 升级（ops#195）：池待审行（kind=review、owner=pool、ready）
       超 T1（teamlib.T1_SEC，与静默检出同尺）无人认领 -> 落池行
       催办（kind=check、src=clerk-review-esc-<仓>-<号>，
       同键活行在板则不重落；iolive (kind, src) 去重是第二道）。
    ⑤ verdict 返工/复审（ops#197）：开放 PR 最新有效 /verdict
       changes 且头未变 -> [返工] 行落作者；已有返工新头 ->
       [复审] 行指回原审查人；手工兜底行已在板不重落，未认领
       池待审行被取代自动收尾。判据正本 plan_xrepo_verdict_rows。
    ⑦ 跨仓轮次计数（C5 T1，板行 1729）：开放 PR 的 /verdict
       changes 与 /round 按评论全集机械计轮落账，判据正本
       plan_xrepo_rounds。
    ⑥ CI 红提醒（用户 2026-12-13 先行件，check_green 正本
       by940528-sudo/muse-ops#312 落地前过渡）：开放 PR 当前头
       CI 红 -> [返工] 行落作者（src 带头7 去重）；回绿/PR 关闭
       自动销行。判据正本 plan_xrepo_ci_rows。
    ⑧ 一审行去重（板行 2299）：同 ref 两张活一审行（手工行与
       文员自动行竞态双建）保留依赖门目标/已认领/手工行，冗余
       文员自动行未认领自动销、已认领出声待让路。判据正本
       plan_review_dedup。
    muse-pings 本仓只做 ①③④⑤（2026-12-11 补入对账）：本仓事件轮静默
    丢行后无任何重试，对账是唯一的补缺路径；②不适用于本仓——本仓
    合入关单有事件链第 1 步的核行流程，不由对账代关。
    快照缺失（未接 gh 源的干跑）-> 整段跳过；单仓 error -> 出声跳过；
    degraded（截断/非 list）逐项出声披露，不静默当对账齐全。"""
    snap = ev.get("xrepo") or {}
    if not snap:
        return []
    actions = []
    closed_once = set()
    for repo in XREPO_REPOS:
        data = snap.get(repo)
        if not data:
            continue
        if data.get("error"):
            actions.append(noop(
                f"跨仓对账：{repo} 快照读取失败（{data['error']}），本轮跳过该仓"))
            continue
        for deg in data.get("degraded") or []:
            actions.append(noop(
                f"跨仓对账降级披露：{repo} {deg}，本轮对账可能不全"))
        for pr in data.get("open_prs") or []:
            n = pr.get("number")
            if n is None:
                continue
            ref = teamlib.make_ref(repo, n)
            if ref in planned_refs:
                continue  # 本轮事件路已规划建行（板上尚不可见）：防双建
            if any(teamlib.normalize_ref(r.get("ref") or "") == ref
                   and is_review_row(r) for r in rows):
                continue  # 已有对应审查行（含人工处置过的 done 行、含手工带依赖门行，ref 异写法同判）：只补缺
            ml = parse_machine_line(pr.get("body") or "",
                                    _members(rows, stamps))
            author = ml.get("author")
            title = (pr.get("title") or "").strip()
            row_title = f"[审] {repo} PR #{n}「{title[:40]}」"
            if author:
                row_title += f"（作者 {author} 不自审）"
            actions.append({
                "kind": "review-row",
                "text": (f"跨仓对账建待审行（池）：ref={ref}，"
                         f"{repo} PR #{n}「{title[:60]}」，板上无对应审查行"),
                "writes": 1, "draft": None,
                "row": {"owner": "pool", "state": "ready", "ref": ref,
                        "kind": "review", "src": f"xrepo-pr-{repo}-{n}",
                        "title": row_title,
                        "meta": teamlib.fmt_meta({"chain": "1", "xrepo": "1"})}})
        # ③ 收尾（ops#195，板行 1713 扩围）：文员自造审查行对应
        # PR 已关闭（含未合入关闭）且行 ready 未认领（pool 或点名
        # 审查者）-> 自动置 done；审催行对应 PR 已关闭/审查行已
        # done 同销。open 名单内的不动（关闭又重开以 open 为准，
        # 重开后靠 pr-opened 事件路重建审查行——对账①把 done 行
        # 算「已有」不重建）；doing 行不碰。
        open_nums = {p.get("number") for p in data.get("open_prs") or []}
        closed_map = {p.get("number"): (p.get("merged_at") or "")
                      for p in data.get("closed_prs") or []}
        rows_by_id = {r["id"]: r for r in rows}
        for r in rows:
            if r["state"] != "ready":
                continue
            src = r.get("src") or ""
            n = _clerk_review_src_pr(src, repo)
            if n is not None and is_review_row(r):
                if n in open_nums or n not in closed_map:
                    continue
                if teamlib.make_ref(repo, n) != r["ref"]:
                    continue  # src 与 ref 对不上：判不准，不动
                how = "已合入" if closed_map[n] else "已关闭（未合入）"
                actions.append({
                    "kind": "row-done",
                    "text": (f"跨仓对账收尾：{repo} PR #{n} {how}，文员"
                             f"审查行 #{r['id']}（owner={r['owner']} "
                             f"ready 未认领，src={src}）自动置 done"),
                    "writes": 1, "draft": None, "done": r["id"]})
                continue
            n = _clerk_esc_src_pr(src, repo)
            if n is None or teamlib.make_ref(repo, n) != r["ref"]:
                continue
            rr_id = teamlib.parse_meta(
                r.get("meta", "")).get("review_row") or ""
            review_row = (rows_by_id.get(int(rr_id))
                          if rr_id.isdigit() else None)
            if n not in open_nums and n in closed_map:
                how = "已合入" if closed_map[n] else "已关闭（未合入）"
                why = f"{repo} PR #{n} {how}"
            elif review_row is not None and review_row["state"] == "done":
                why = f"审查行 #{review_row['id']} 已 done"
            else:
                continue
            actions.append({
                "kind": "row-done",
                "text": (f"跨仓对账收尾：{why}，审催行 #{r['id']}"
                         f"（owner={r['owner']} ready，src={src}）"
                         f"自动置 done"),
                "writes": 1, "draft": None, "done": r["id"]})
        # ⑤ verdict 返工/复审对账（ops#197）：全仓同跑，本仓靠
        # 覆盖判据与事件路去重。
        actions += plan_xrepo_verdict_rows(repo, data, rows, stamps)
        # ⑦ 跨仓轮次计数（C5 T1）：全仓同跑，本仓事件路已计的
        # 靠 rounds_src 来源键去重，不双计。
        actions += plan_xrepo_rounds(
            repo, data, rows, stamps,
            archived_srcs=ev.get("archived_srcs") or ())
        # ⑥ CI 红提醒（用户 2026-12-13 先行件）：全仓同跑，
        # 判据正本 plan_xrepo_ci_rows。
        actions += plan_xrepo_ci_rows(repo, data, rows, now, stamps)
        if repo == "muse-pings":
            continue  # 本仓合入关单走事件链第 1 步，不代关
        bodies = data.get("issue_bodies") or {}
        states = data.get("issue_states") or {}
        for pr in data.get("merged_prs") or []:
            pn = pr.get("number")
            for no in _xrepo_linked(pr.get("body")):
                if (repo, no) in closed_once:
                    continue
                if states.get(str(no)) != "open":
                    continue  # 已关／状态读不到：不代关（幂等第一道）
                body = bodies.get(str(no), "")
                if not body or not MECH_RE.search(body):
                    continue  # 无机械声明走人工，与本仓 pr-merged 同口径
                closed_once.add((repo, no))
                actions.append({
                    "kind": "close-issue",
                    "text": (f"跨仓对账关单 {repo}#{no}（关闭条件：机械，"
                             f"PR #{pn} 已合入关联）"),
                    "writes": 1, "draft": None,
                    "close_issue": {"repo": repo, "number": no},
                    "comment": {
                        "repo": repo, "number": no,
                        "key": f"close-{repo}-{no}-pr-{pn}",
                        "body": (f"[clerk] 文员回执：{repo} PR #{pn} 已合入，"
                                 f"本单正文声明机械关闭条件（关闭条件：机械／"
                                 f"auto-close: yes），文员跨仓对账已自动关单。")}})
    # ⑧ 一审行同 ref 事后销重（板行 2299）：竞态双建的冗余文员
    # 自动行未认领时自动销，已认领/手工行出声待让路。判据正本
    # plan_review_dedup；本轮已产 row-done 的行不重复销。
    done_so_far = {a["done"] for a in actions if a.get("done")}
    actions += [a for a in plan_review_dedup(rows)
                if not a.get("done") or a["done"] not in done_so_far]
    # ④ 升级（ops#195）：池待审行超 T1 无人认领 -> 落池催办行。
    # 只看板行龄，与快照内容无关，挂在对账段随对账同频运行；
    # 本轮已被 ③ 产 row-done 的行跳过（done_ids），不双产。
    done_ids = {a["done"] for a in actions if a.get("done")}
    live_esc_srcs = {r.get("src") for r in rows if r["state"] != "done"}
    for r in sorted(rows, key=lambda x: x["id"]):
        if r["id"] in done_ids:
            continue
        if (r["state"] != "ready" or r["owner"] != "pool"
                or not is_review_row(r)):
            continue
        if now - (r.get("updated") or 0) < teamlib.T1_SEC:
            continue
        parsed = teamlib.parse_ref(r.get("ref") or "")
        if parsed is None:
            continue
        repo = teamlib.REPO_FULL.get(parsed[0])
        if repo is None:
            continue
        n = parsed[1]
        src = f"clerk-review-esc-{repo}-{n}"
        if src in live_esc_srcs:
            continue  # 同键升级行还活着：不重落（与静默升级同口径）
        age_min = (now - (r.get("updated") or 0)) // 60
        actions.append({
            "kind": "review-esc-row",
            "text": (f"待审行升级：{repo} PR #{n} 待审行 #{r['id']} 已"
                     f" {age_min} 分钟无人认领（>T1=1 小时），落池行请认领者"
                     f"判读／改派（src={src} 幂等）"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready", "ref": r["ref"],
                    "kind": "check", "src": src,
                    "title": (f"[审催] {repo} PR #{n} 待审行 #{r['id']} 超"
                              f" 1 小时无人认领，请池内认领者判读／改派"),
                    "meta": teamlib.fmt_meta(
                        {"review_row": str(r["id"]), "esc": "1"})}})
    return actions



# ---------- ops#84 B：muse-ops 开放 Issue 无板行检出 ----------
# 裁定口径（ops#84 评论 7617068550）：仅 muse-ops、仅 T0 后新建的
# open Issue、建单 2h 后仍无对应 ref 板行（任一状态含归档算覆盖）、
# 标题含「总单」或「档案」豁免 -> 建 kind=check 池行，幂等。
# T0 以常量记上线时刻：取本件实施时刻（2026-12-11 19:16 JST）；
# 实际合入时刻由 bai5 在 ops#84 回帖明记，偏差窗内新建单仍享 2h
# 宽限且有行即覆盖，不回扫存量。改 T0 只改此常量。
OPS_ISSUE_COVERAGE_T0 = 1796984179  # 2026-12-11 19:16 JST
OPS_ISSUE_COVERAGE_GRACE_SEC = 2 * 3600
OPS_ISSUE_COVERAGE_EXEMPT = ("总单", "档案")


def _iso_epoch(s):
    try:
        return int(datetime.fromisoformat(
            str(s).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def plan_ops_issue_coverage(ev, rows, now):
    """开放 Issue 无板行检出（ops#84 B）：消费 xrepo 快照里 muse-ops 的
    open_issues，与活板＋归档行 ref 对账，只补缺。幂等三道：已有任一
    状态 ref 行（含本检出建的 check 行本身）即覆盖；iolive 按
    (kind, src) 去重；单据关闭后不再出现在 open_issues。快照缺失或
    muse-ops 读取失败时整段跳过（失败已由跨仓对账段出声）。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    covered = {r.get("ref") for r in rows}
    covered.update(ev.get("archived_refs") or [])
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        title = (issue.get("title") or "").strip()
        if any(mark in title for mark in OPS_ISSUE_COVERAGE_EXEMPT):
            continue
        created = _iso_epoch(issue.get("created_at"))
        if not created or created <= OPS_ISSUE_COVERAGE_T0:
            continue  # T0 前存量不回扫；建单时刻读不到不误报
        if now - created < OPS_ISSUE_COVERAGE_GRACE_SEC:
            continue  # 2h 宽限：给落行动作留竞态窗口
        ref = teamlib.make_ref("muse-ops", n)
        if ref in covered:
            continue
        actions.append({
            "kind": "check-row",
            "text": (f"无板行检出建 check 行（池）：ref={ref}，"
                     f"muse-ops#{n}「{title[:60]}」建单超 2h 仍无对应板行"),
            "writes": 1, "draft": None,
            "row": {"owner": "pool", "state": "ready", "ref": ref,
                    "kind": "check", "src": f"ops-issue-norow-{n}",
                    "title": (f"[检] muse-ops#{n}「{title[:40]}」"
                              f"无对应板行：请落行或关单（ops#84 B）")}})
    return actions


# ---------- 评论请裁／需落行捕手 ----------
# 两路：本仓评论事件即时判、muse-ops 开放单评论随定时扫描判。
# 判据：正文（剥引用/代码块）含请裁/需落行形态，且无覆盖证据。
# 覆盖只认两样：任一板行标题/src 引该评论 id，或评论明写已落行
# 声明（已落行…板行 N／已落板行 N／新落板行 N／已派：板行 N／
# 对应行号为板行 N 等动词形态）且 N 在板/归档；评论头引自己的
# 工作行号不算覆盖。收口/已派回帖复述规则原文里的「请裁」枚举
# 名词形态（请裁或／请裁、／请裁事项／请裁默认）不是新请求，
# 判读前剥除，避免递归补落（by940528-sudo/muse-ops#382 板行 2123-2127、2200）。
# 命中建 kind=check 行给评论署名者（无署名落 pool），行文写明正确
# 动作：同动作落 decide 行进池请认领者裁，bai0 专属才找 bai0。
# src 带评论 id 幂等（板＋归档双查，两路同口径）。扫描只判 T0 后评论。
# 信任边界：本仓 muse-pings 为 public，事件路与斜杠命令同过
# event_authorized 授权门，未过不建行（署名只是正文文本，可冒充）；
# muse-ops 为 private，能评论者限仓内协作者，扫描路快照带
# author_association 时同样过门，缺失（旧夹具）按 private 仓口径放行。
# 正则中「值日」仅为存量评论措辞的输入识别（请值日裁/值日裁定），
# 命中后的处置一律落池行，不再路由固定岗位。
COMMENT_ESCALATION_T0 = 1797057900  # 2026-12-12 15:45 JST
_ESCALATION_RE = re.compile(
    r"需落行|需要落行|待落行|请[^。\n]{0,16}落行|请裁|待裁\s*[:：]"
    r"|请\s*(?:bai0|值日|bai\d+)[^。\n]{0,8}裁")
_ESCALATION_DONE_RE = re.compile(r"已裁|裁定如下|值日裁定|按裁决授权")
# 否定形态：无需/不需/不用/不必＋落行/请裁是明确的非请求，判读前剥掉；
# 剥除不跨句读标点，避免吞掉同句后半的真请裁。
_ESCALATION_NEG_RE = re.compile(
    r"(?:无需|无须|不需|不用|不必|不需要)[^。；;，、\n]{0,8}?"
    r"(?:落行|请裁|请[^。；;，、\n]{0,8}?裁|裁)")
# 裁决段内另起新请裁的强形态：需落行/请…落行/请<人>裁。
# 裸「请裁」在裁决段内多为回指已裁事项（如「请裁事项维持原判」），不算新请裁。
_ESCALATION_STRONG_RE = re.compile(
    r"需落行|需要落行|待落行|请[^。\n]{0,16}落行"
    r"|请\s*(?:bai0|值日|bai\d+)[^。\n]{0,8}裁")
# 描述性「请裁」：枚举/回指形态（有卡点、请裁或需…／卡点、请裁、
# 需…／评论 N 请裁事项）／请裁默认走…／请裁/需落行）是复述规则
# 或回指已派事项，不是向谁提出的请求，判读前剥除；真请求形态
# （请裁：／请裁定／请<人>裁／需落行／请裁事项已落行…）不受
# 影响，同行另有真请裁仍触发。
_ESCALATION_DESCRIPTIVE_RE = re.compile(
    r"请裁(?=或|、|/|默认)|(?<=\d\s)请裁(?=事项[）)])")
# 已落行声明的动词形态（收口/已派回帖的实际措辞）：只认带完成/
# 指派动词的板行号，裸引自己的工作行号（评论头「板行 N」）不算。
# 否定/未完成形态不算覆盖（审查打回，PR #111 评论 7672118241；
# 复审残留与轮次耗尽裁决冻结范围，评论 7672840396／7672941953）：
# 「未落板行 N」「请落板行 N」无完成前缀、「板行 N 覆盖不了」为
# 否定后接，均须仍触发补落行，不得吞真请裁。故落板行支要求
# 已/新/补完成前缀（容「已同动作落板行」间隔，间隔内不许夹
# 未/没/待/请/需），覆盖支排除覆盖不/没/无的否定后接；全部
# 完成形态支（已落行／已落板行／已派／对应行号／板行已覆盖）
# 统一加否定前导排除：单字非/未/没/无/不与复合并非/没有/
# 不是/尚未/未曾/不曾紧邻完成形态时不算覆盖（如「并非已落
# 板行 N」「没有对应行号为板行 N」「不是已派：板行 N」），
# 「已覆盖」与裸「覆盖」同加否定后接排除。
_NEG_PREFIX = (r"(?<!非)(?<!未)(?<!没)(?<!无)(?<!不)"
               r"(?<!并非)(?<!没有)(?<!不是)(?<!尚未)"
               r"(?<!未曾)(?<!不曾)")
_LANDED_ROW_RE = re.compile(
    _NEG_PREFIX
    + r"(?:已落行|(?<![未没待请需])落行[：:]|后续行|处置行)"
    r"[^。\n]{0,12}?板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX
    + r"(?:已|新|补)[^。\n未没待请需]{0,6}?落(?:了)?板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX + r"已派[：:]\s*板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX + r"对应(?:板)?行(?:号)?(?:为|是|[：:])"
    r"\s*(?:板行\s*)?\**(\d+)"
    r"|" + _NEG_PREFIX + r"板行\s*\**(\d+)\**\s*"
    r"(?:待[^。\n]{0,12}?处置|已覆盖(?![不没无])|覆盖(?![不没无]))")


def _escalation_hit(body):
    """评论正文是否含未办结的请裁/需落行形态；引用块、代码块不触发。

    裁决按整帖判：裁决标记行及其后续行属裁决段，不触发——裁决帖
    常为标题行＋逐项行，逐行判会把逐项行误判为新请裁。取舍：裁决段
    内只有强形态（需落行/请…落行/请<人>裁）才算同帖另起的新请裁，
    裸「请裁」回指不触发；裁决标记之前的行照常判。否定形态
    （无需/不需/不用/不必＋落行/请裁）与描述性枚举形态
    （请裁或/请裁、/请裁事项/请裁默认）判读前剥除，不触发。"""
    text = _ESCALATION_DESCRIPTIVE_RE.sub(
        "", _ESCALATION_NEG_RE.sub("", clean_body(body)))
    in_ruling = False
    for line in text.splitlines():
        if _ESCALATION_DONE_RE.search(line):
            in_ruling = True
            continue
        pattern = _ESCALATION_STRONG_RE if in_ruling else _ESCALATION_RE
        if pattern.search(line):
            return line.strip()[:80]
    return None


def _escalation_covered(body, comment_id, rows, archived_ids,
                        archived_srcs=()):
    if comment_id:
        cid = str(comment_id)
        for r in rows:
            if cid in (r.get("title") or "") or cid in (r.get("src") or ""):
                return True
        if any(cid in (src or "") for src in archived_srcs or ()):
            return True
    known = {r.get("id") for r in rows} | set(archived_ids or [])
    for m in _LANDED_ROW_RE.finditer(clean_body(body)):
        rid = next(g for g in m.groups() if g is not None)
        if int(rid) in known:
            return True
    return False


def _escalation_action(ref, comment_id, hit, signer, rows, stamps):
    members = _members(rows, stamps)
    owner = signer if signer and teamlib.valid_owner(signer, members) \
        else "pool"
    src = f"comment-escalation:{ref}:{comment_id}"
    title = (f"[补落行] {ref} 评论 {comment_id} 含请裁/需落行（「{hit[:40]}」）"
             f"未见对应板行：请作者同动作落 decide 行进池、认领者裁"
             f"（涉事者不可认领），bai0 专属清单与无先例首例才找 bai0，"
             f"不许只评论；已落行的在单内回帖写明"
             f"板行号后 done 本行（ops#143 捕手）")
    return needs_human(
        f"评论请裁/需落行捕手建 check 行给 {owner}：ref={ref}，"
        f"评论 {comment_id}「{hit}」无覆盖板行",
        title, owner, ref, src, kind="check", title=title)


def plan_comment_escalation(ev, rows, stamps=None):
    """本仓评论事件一路：无斜杠命令的评论含请裁/需落行且无覆盖，
    建 check 行给署名者。与斜杠命令同过 event_authorized 授权门：
    本仓为 public，署名只是正文文本，未过门不建行。"""
    body = ev.get("body") or ""
    hit = _escalation_hit(body)
    if not hit:
        return []
    comment_id = ev.get("comment_id")
    if not event_authorized(ev):
        assoc = ev.get("author_association") or "未报"
        login = ev.get("author_login") or ev.get("author") or "?"
        return [noop(f"评论含请裁/需落行但未通过授权校验"
                     f"（author_association={assoc}，登录名 {login} "
                     f"不在白名单），捕手不建行（评论 {comment_id}）")]
    archived_ids = ev.get("archived_ids") or []
    archived_srcs = ev.get("archived_srcs") or []
    if _escalation_covered(body, comment_id, rows, archived_ids,
                           archived_srcs):
        return [noop(f"评论含请裁/需落行但已有覆盖板行（评论 {comment_id}），"
                     f"捕手不重复建行")]
    src = f"comment-escalation:{thread_ref(ev)}:{comment_id}"
    if any((r.get("src") or "") == src for r in rows) \
            or src in archived_srcs:
        return []
    return [_escalation_action(thread_ref(ev), comment_id, hit,
                                parse_signer(body), rows, stamps)]


def plan_ops_comment_escalation(ev, rows, now, stamps=None):
    """定时扫描一路：ops 开放单 T0 后评论含请裁/需落行且无覆盖，
    建 check 行给署名者/pool。评论读不到（None）跳过该单，
    degraded 已由快照侧披露。"""
    data = (ev.get("xrepo") or {}).get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    archived_ids = ev.get("archived_ids") or []
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        comments = (data.get("issue_comments") or {}).get(str(n))
        if not comments:
            continue
        ref = teamlib.make_ref("muse-ops", n)
        for c in comments:
            created = _iso_epoch(c.get("created_at"))
            if not created or created <= COMMENT_ESCALATION_T0:
                continue
            body = c.get("body") or ""
            hit = _escalation_hit(body)
            if not hit:
                continue
            # muse-ops 为 private，快照缺 author_association（旧夹具）
            # 按仓内口径放行；带该字段时与事件路同门，未过不建行。
            if c.get("author_association") and not event_authorized(c):
                continue
            comment_id = c.get("id") or (c.get("html_url") or "").rsplit(
                "-", 1)[-1]
            src = f"comment-escalation:{ref}:{comment_id}"
            if src in known_srcs:
                continue
            if _escalation_covered(body, comment_id, rows, archived_ids,
                                   ev.get("archived_srcs") or []):
                continue
            actions.append(_escalation_action(
                ref, comment_id, hit, parse_signer(body), rows, stamps))
            known_srcs.add(src)
    return actions

# ---------- 用户评论 @ 点名自动落行（设计 §2.4 第 5 点，ops#462） ----------
# 用户（共用账号、无署名）在评论写 @baiN -> 该成员点名 work 行；
# @pool -> pool 行。判据：正文无整行 Agent: baiN 署名且无 [baiN]
# 评论头署名（后者为实施补充、已在 ops#462 声明：现行成员帖多只
# 带 [代号] 头，只认 Agent 行会批量误派生）；机器帖（文员标记、
# 合同 lint 标记、github-actions[bot]）不派生。目标只认成员集合
# （derive_members 现算）内代号与 pool，@bai0/不存在代号不派生；
# 引用块/围栏/行内代码内 @ 不派生（clean_body＋行内代码剥除）。
# 多目标逐人一行、同目标重复只一行；义务 id＝评论 id＋目标，
# src=user-mention:<ref>:<评论id>:<目标> 幂等（板＋归档双查，
# done/归档后重扫不复活；编辑新增目标补派生、删 @ 不撤回）。
# 落点同评论请裁捕手一趟扫描、零新增读取：schedule 复用 xrepo
# 已取评论面（全仓开放 PR 评论＋muse-ops/muse-pings 开放单评论，
# 其余仓开放 Issue 评论不在快照面、不扩面），本仓评论事件即时
# 一路。只判 T0 后创建或编辑的评论，存量无署名评论不回填。
# 呈现最高优先级：meta user_mention=1，team next 续航包/池呈现
# 置顶（teamlib.is_user_mention_row 唯一判据）。完成判据：回帖
# 证据（带署名）后 /done human:<评论id>:<目标> 销行，或 team
# done 本行；认出成员误发（无署名判据误判）补署名更正帖后消解。
USER_MENTION_T0 = 1797239280  # 2026-12-14 18:08 JST（板行 2899 认领时刻）
_USER_MENTION_RE = re.compile(
    r"(?<![\w@/.~-])@(bai\d+|pool)\b")
_AGENT_SIGNER_RE = re.compile(
    r"^Agent:\s*" + teamlib.MEMBER_SHAPE + r"\s*$", re.M)
_MACHINE_POST_MARKS = ("<!-- clerk:", "<!-- wo-contract-lint -->")


def user_mention_targets(body, members):
    """无署名评论的 @ 目标列表（保序去重）；成员署名/机器帖返回 []。

    members 为 derive_members 现算集合；@bai0 与集合外代号不派生。"""
    text = body or ""
    if text.lstrip().startswith(PREFIX):
        return []
    if any(mark in text for mark in _MACHINE_POST_MARKS):
        return []
    cleaned = clean_body(text)
    if _AGENT_SIGNER_RE.search(cleaned) or parse_signer(cleaned):
        return []
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    allowed = {m for m in (members or ()) if m != "bai0"} | {"pool"}
    out = []
    for m in _USER_MENTION_RE.finditer(cleaned):
        target = m.group(1)
        if target in allowed and target not in out:
            out.append(target)
    return out


def _user_mention_action(ref, comment_id, target, body, html_url):
    excerpt = " ".join(clean_body(body).split())[:80]
    origin = html_url or f"{ref} 评论 {comment_id}"
    title = (f"[用户点名] @{target} {ref} 评论 {comment_id}：{excerpt}"
             f"（无署名判据，origin {origin}；请读评论原文办理，"
             f"回帖证据带 Agent 署名后 /done human:{comment_id}:{target} "
             f"或 team done 本行；认出成员误发补署名更正帖后消解、"
             f"不静默执行，ops#462）")
    action = needs_human(
        f"用户评论点名落行给 {target}：ref={ref}，评论 {comment_id}"
        f"（无署名判据）",
        f"用户点名 @{target}，评论原文：{origin}（无署名判据；"
        f"完成：回帖证据带署名后 /done human:{comment_id}:{target}）",
        target, ref, f"user-mention:{ref}:{comment_id}:{target}",
        kind="work", title=title)
    action["row"]["meta"] = teamlib.fmt_meta(
        {"user_mention": "1", "design": origin})
    return action


def plan_user_mention_event(ev, rows, stamps=None):
    """本仓评论事件一路：无署名评论 @ 点名即时落行。与斜杠命令同过
    event_authorized 授权门（本仓 public，未过门不建行）。"""
    body = ev.get("body") or ""
    members = _members(rows, stamps)
    targets = user_mention_targets(body, members)
    if not targets:
        return []
    comment_id = ev.get("comment_id")
    if not event_authorized(ev):
        assoc = ev.get("author_association") or "未报"
        login = ev.get("author_login") or ev.get("author") or "?"
        return [noop(f"评论含 @ 点名但未通过授权校验"
                     f"（author_association={assoc}，登录名 {login} "
                     f"不在白名单），不落行（评论 {comment_id}）")]
    ref = thread_ref(ev)
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for target in targets:
        src = f"user-mention:{ref}:{comment_id}:{target}"
        if src in known_srcs:
            continue
        actions.append(_user_mention_action(
            ref, comment_id, target, body, ev.get("html_url") or ""))
        known_srcs.add(src)
    return actions


def plan_user_mention_scan(ev, rows, now, stamps=None):
    """定时扫描一路：复用 xrepo 已取评论面（全仓开放 PR 评论＋
    muse-ops/muse-pings 开放单评论，零新增读取），T0 后创建或
    编辑的无署名评论 @ 点名逐目标落行，src 板＋归档双查幂等。"""
    xrepo = ev.get("xrepo") or {}
    if not xrepo:
        return []
    members = _members(rows, stamps)
    known_srcs = {(r.get("src") or "") for r in rows}
    known_srcs.update(ev.get("archived_srcs") or [])
    actions = []
    for repo in sorted(xrepo):
        snap = xrepo.get(repo) or {}
        if snap.get("error"):
            continue
        surfaces = [snap.get("pr_comments") or {}]
        if repo in ("muse-ops", "muse-pings"):
            surfaces.append(snap.get("issue_comments") or {})
        for comments_by_num in surfaces:
            for num, comments in comments_by_num.items():
                if not comments:
                    continue
                ref = teamlib.make_ref(repo, int(num))
                for c in comments:
                    created = _iso_epoch(c.get("created_at")) or 0
                    updated = _iso_epoch(c.get("updated_at")) or 0
                    if max(created, updated) <= USER_MENTION_T0:
                        continue
                    if c.get("author_login") == "github-actions[bot]":
                        continue
                    if c.get("author_association") \
                            and not event_authorized(c):
                        continue
                    body = c.get("body") or ""
                    targets = user_mention_targets(body, members)
                    if not targets:
                        continue
                    comment_id = c.get("id") or (
                        c.get("html_url") or "").rsplit("-", 1)[-1]
                    for target in targets:
                        src = (f"user-mention:{ref}:{comment_id}"
                               f":{target}")
                        if src in known_srcs:
                            continue
                        actions.append(_user_mention_action(
                            ref, comment_id, target, body,
                            c.get("html_url") or ""))
                        known_srcs.add(src)
    return actions



# ---------- 文员自动关单＋3 小时催办（2026-12-12 用户批准） ----------
# 定位：《协作规范》关单节第 4 条「有完成证据未关」的机器代关——
# 人工代关靠巡查扫活板，GitHub 单据侧没有捕手（2026-12-12 实测
# 29 单 open 中 9 单证据齐全却无人关，最长滞留逾日）。证据三件套
# 全齐才关：① 关联 PR 已合入其目标分支（2026-12-12 22:31 用户
# 定口径：关单条件以 PR 合并目标分支为准，muse-trpg／muse-btc
# 向 dev 合入即齐，不非要合入 main；不再按 base=main/dev 区分，
# 也不再落「只合入 dev、未到 main」的 landing 催办）② 板行 done
# 或作者/行 owner 亲笔「可关」③ 无未决阻塞（无活行、无
# blocked_by 未清、无未决请裁）。判不准一律不关。
# 关单不必须有验收（2026-12-12 用户新口径）：「可关」声明只认
# 作者或本单板行 owner 的完成声明，不再解析正文「验收人」字段、
# 不认验收人身份；缺证据催办同理落给行 owner／原作者，不设
# 「缺验收」类别——补证据是干活的人的事，不等验收人点头。
# base 没取到时已合入仍算落地证据（合入即入目标分支），关单文案
# 写实际 base_ref、未知写「目标分支」（快照侧 degraded 已披露）。
# 缺一环且 PR 合入满 3 小时、无活行覆盖
# 所缺事项 -> 落催办行给责任人，同单同缺环只落一行（行 src＋单内
# 文员标记评论双道幂等）。
OPS_AUTOCLOSE_NUDGE_SEC = 3 * 3600
_OPS_SHORT_REF_RE = re.compile(r"(?<![A-Za-z])ops#(\d+)")
_OPS_PR_REF_RE = re.compile(
    r"(" + teamlib.repo_ref_alt() + r")#(\d+)")
_CLOSABLE_RE = re.compile(r"可关")
_CLOSABLE_NEG_RE = re.compile(r"不可关|勿关|不能关|没法关|暂不可关")
_RULING_ASK_RE = re.compile(r"请裁|待裁")
_RULING_DONE_RE = re.compile(r"已裁|裁定")
_EVIDENCE_POST_RE = re.compile(r"交件|验收|可关|证据")


def _autoclose_linked_prs(snap, issue):
    """ops 单 -> 已合入关联 PR 列表 [{repo, number, merged_at,
    base_ref}]（关联口径与 xrepos._ops_linked_numbers 同形态：
    PR 标题/正文点名 ops#N；本仓 PR 加 Closes/机读行；单正文
    点名的 PR 恰在已合入快照内亦算）。"""
    n = issue.get("number")
    out, seen = [], set()

    def add(repo, pr):
        key = (repo, pr.get("number"))
        if key in seen or pr.get("number") is None:
            return
        seen.add(key)
        out.append({"repo": repo, "number": pr["number"],
                    "merged_at": pr.get("merged_at") or "",
                    "base_ref": pr.get("base_ref")})

    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        if data.get("error"):
            continue
        for pr in data.get("merged_prs") or []:
            text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
            linked = {int(x) for x in _OPS_SHORT_REF_RE.findall(text)}
            if repo == "muse-ops":
                linked |= set(_xrepo_linked(text))
            if n in linked:
                add(repo, pr)
    by_key = {}
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        for pr in data.get("merged_prs") or []:
            by_key[(repo, pr.get("number"))] = pr
    for repo, num in _OPS_PR_REF_RE.findall(issue.get("body") or ""):
        pr = by_key.get((repo, int(num)))
        if pr is not None:
            add(repo, pr)
    return out


def _pr_target_branch(linked_pr):
    """关联 PR 合入的目标分支名（关单文案用）：base 实读到就写
    实际 base_ref（dev 亦然）；没取到（None 或空串）写「目标
    分支」。判关不看它——已合入即入目标分支、即算落地证据
    （2026-12-12 22:31 用户定口径），base 未知不挡关单。"""
    return linked_pr.get("base_ref") or "目标分支"


def _evidence_nudge_owner(mine, author):
    """关单缺证据催办的落点（2026-12-12 新口径，不再认验收人）：
    本单板行 owner（行号最大＝最近的责任行；文员自己的催办行
    不算）-> 原作者 -> pool。"""
    cands = [r for r in mine
             if not str(r.get("src") or "").startswith(
                 "ops-autoclose-nudge-")]
    for r in sorted(cands, key=lambda r: r["id"], reverse=True):
        owner = r.get("owner") or ""
        if re.fullmatch(teamlib.MEMBER_SHAPE, owner):
            return owner
    return author or "pool"


def plan_ops_autoclose(ev, rows, now, stamps=None):
    """文员自动关单＋催办（仅 schedule 扫描、仅 muse-ops 开放单）。
    消费 xrepo 快照的 muse-ops 条目（open_issues＋issue_comments）
    与全仓 merged_prs；快照缺失/ops 读取失败整段跳过（失败已由
    对账段出声）。评论读不到的单（issue_comments 为 None）跳过：
    证据面不全不判。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    comments_map = data.get("issue_comments") or {}
    archived_done = ev.get("archived_done") or {}
    archived_ids = set(ev.get("archived_ids") or [])
    by_id = {r["id"]: r for r in rows}
    members = _members(rows, stamps)
    actions = []
    for issue in data.get("open_issues") or []:
        n = issue.get("number")
        if n is None:
            continue
        comments = comments_map.get(str(n), [])
        if comments is None:
            continue  # 评论读取失败：证据面不全，本轮不判（快照侧已披露）
        linked = _autoclose_linked_prs(snap, issue)
        if not linked:
            continue  # 无已合入关联 PR：两职责都不触发
        ref = teamlib.make_ref("muse-ops", n)
        mine = [r for r in rows if r.get("ref") == ref]
        # B 级提议行不算活行覆盖（ops#438）：证据齐照常自动关单、
        # 缺环照常催办，提议行由 plan_close_when 自收口。
        live = [r for r in mine if r["state"] in ("ready", "doing")
                and not is_b_proposal_row(r)]
        # 板行证据只认工作行 done：审查/核查行 done 是流程动作而非
        # 本单完成证据，催办行自己 done 更不能反过来给自己作证。
        done_rows = [r for r in mine if r["state"] == "done"
                     and r.get("kind") not in ("review", "check")]
        done_id = max((r["id"] for r in done_rows), default=None)
        if done_id is None and ref in archived_done:
            done_id = archived_done[ref]
        row_evidence = done_id is not None
        blocked_open = any(
            r.get("blocked_by") and not teamlib.blocked_resolved(
                r["blocked_by"], by_id, archived_ids)
            for r in done_rows)
        body = issue.get("body") or ""
        author = parse_signer(body)
        # 「可关」声明的认人范围（2026-12-12 新口径）：作者＋本单
        # 板行 owner。两者都取不到时才放宽到全体成员（旧单据常
        # 无署名、无板行，放宽保住可用性；代价是认人不严，靠
        # ③无未决阻塞与声明型阻塞兜底）。
        row_owners = {r.get("owner") for r in mine
                      if re.fullmatch(teamlib.MEMBER_SHAPE,
                                      r.get("owner") or "")}
        marker = None
        marker_idx = -1
        pending_ruling = False
        last_unmet = last_met = last_hold = -1
        ev_link = f"https://github.com/by940528-sudo/muse-ops/issues/{n}"
        for idx, c in enumerate(comments):
            cb = c.get("body") or ""
            if _RULING_DONE_RE.search(cb):
                pending_ruling = False
            if _RULING_ASK_RE.search(cb):
                pending_ruling = True
            # 声明型阻塞（实测形态）：验收/落地回帖亲笔「后半未满足」
            # （ops#82）、落地人亲笔「（不关单）」（ops#110）——这类
            # 声明不在请裁形态里，但同属③的未决阻塞；其后有「已
            # 满足」回帖（或亲笔可关推翻暂缓）才解除，按时序后者胜。
            if "未满足" in cb:
                last_unmet = idx
            elif "已满足" in cb or "全部满足" in cb:
                last_met = idx
            if re.search(r"不关单|暂不关|先不关", cb):
                last_hold = idx
            signer = parse_signer(cb)
            if (signer and _CLOSABLE_RE.search(cb)
                    and not _CLOSABLE_NEG_RE.search(cb)):
                allowed = ({author} if author else set()) | row_owners
                if not allowed:
                    allowed = members
                if signer in allowed:
                    marker = c
                    marker_idx = idx
            if _EVIDENCE_POST_RE.search(cb) and c.get("html_url"):
                ev_link = c["html_url"]
        declared_open = last_unmet > last_met or last_hold > marker_idx
        # linked 全是已合入关联 PR：合入即入其目标分支，①落地
        # 证据恒齐（不分 base=main/dev，base 未知亦算），关单
        # 只再看②③两环。
        if ((row_evidence or marker) and not live
                and not pending_ruling and not blocked_open
                and not declared_open):
            pr = max(linked, key=lambda p: _iso_epoch(p["merged_at"]))
            branch = _pr_target_branch(pr)
            if row_evidence:
                middle = f"＋板行 #{done_id} done"
            else:
                middle = "＋作者/行 owner 亲笔「可关」"
            actions.append({
                "kind": "close-issue",
                "text": (f"文员自动关单 muse-ops#{n}（PR {pr['repo']}"
                         f"#{pr['number']} 已合入 {branch}，证据三件套齐）"),
                "writes": 1, "draft": None,
                "close_issue": {"repo": "muse-ops", "number": n},
                "comment": {
                    "repo": "muse-ops", "number": n,
                    "key": f"autoclose-ops-{n}-pr-{pr['number']}",
                    "body": (f"[文员] 自动关单：PR #{pr['number']} 已合入 "
                             f"{pr['repo']} {branch}{middle}＋证据帖 "
                             f"{ev_link}，按《协作规范》关单节文员"
                             f"自动关单条执行。")}})
            continue
        # ---- 催办：合入满 3h、缺一环、无活行覆盖 ----
        if live:
            continue  # 活行正在覆盖所缺事项（或事项仍在办）：不催
        merge_epochs = [_iso_epoch(p["merged_at"]) for p in linked]
        latest_merge = max(merge_epochs) if merge_epochs else 0
        if not latest_merge or now - latest_merge < OPS_AUTOCLOSE_NUDGE_SEC:
            continue
        # 不设 landing 环：合入目标分支（含 dev）即落地齐，
        # 缺环只催下面可判定的几类。
        if pending_ruling:
            kind, label, owner = "ruling", "裁定", "pool"
        elif blocked_open:
            kind, label, owner = "blocked", "阻塞未清（blocked_by）", "pool"
        elif declared_open:
            kind, label, owner = (
                "declared", "单内声明未满足/暂缓关单", "pool")
        elif not row_evidence and not marker:
            # 缺证据催办：不设「缺验收」类别（2026-12-12 新
            # 口径），落给行 owner／原作者（见 _evidence_nudge_owner）。
            kind, label = "evidence", "关单证据"
            owner = _evidence_nudge_owner(mine, author)
        else:
            continue  # 证据齐却未关属判不准情形：不关也不催，留池内认领者判断
        src = f"ops-autoclose-nudge-{n}-{kind}"
        if any(r.get("src") == src for r in rows):
            continue  # 同单同缺环已落行（含已 done 未归档）：不重复
        if any(f"<!-- clerk:ops-nudge-{n}-{kind} -->" in (c.get("body") or "")
               for c in comments):
            continue  # 单内已有同缺环催办标记：行已归档也不重落
        pr = max(linked, key=lambda p: _iso_epoch(p["merged_at"]))
        actions.append({
            "kind": "nudge-row",
            "text": (f"文员催办落行给 {owner}：ref={ref}，"
                     f"muse-ops#{n} 关单缺{label}（PR {pr['repo']}"
                     f"#{pr['number']} 已合入满 3 小时）"),
            "writes": 1, "draft": None,
            "row": {"owner": owner, "state": "ready", "ref": ref,
                    "kind": "check", "src": src,
                    "title": (f"[催] ops#{n} 关单缺{label}：{pr['repo']} "
                              f"PR #{pr['number']} 已合入满 3 小时未关单，"
                              f"请补齐后关单（文员催办）")}})
        actions.append({
            "kind": "comment",
            "text": (f"文员催办标记 muse-ops#{n}（缺{label}，"
                     f"同缺环只催一次）"),
            "writes": 1, "draft": None,
            "comment": {
                "repo": "muse-ops", "number": n,
                "key": f"ops-nudge-{n}-{kind}",
                "body": (f"[文员] 催办：本单关联 PR {pr['repo']}"
                         f"#{pr['number']} 已合入满 3 小时，关单还缺"
                         f"{label}，已落催办行给 {owner}（同一缺环"
                         f"只催一次，补齐后请关单）。")}})
    return actions

# ---- close_when 自动关单 A 级＋旧单 B 级提议回路（ops#303）----
# 设计 §5/§9 Phase 3 任务 3。判读纯函数在仓根 derive.py（与 world
# 影子面同一口径），本段只做快照->事实面组装与动作计划，执行走
# iolive 既有 close_issue/comment 真投递（防假执行）。范围：工单
# 正本 muse-ops 开放单（§2.1）；评论证据面与 plan_ops_autoclose
# 同源（xrepos issue_comments），评论读不到的单跳过不判。
import derive as _derive  # noqa: E402 仓根纯函数核心（sys.path 已含仓根）
import worldbuild as _worldbuild  # noqa: E402 合同解析唯一实现

_B_PROPOSAL_MARKER_RE = re.compile(r"<!-- clerk:b-proposal:([\w-]+):[0-9a-f]+ -->")


def _close_facts(snap):
    """xrepo 快照 -> derive 事实面。PR：open＋窗口内 merged/closed
    （merged_at/base_ref 供 pr_merged 按 base_ref 判落地）；Issue：
    全仓 open＋窗口内 closed＋merged PR 关联单状态。快照面外实体
    谓词求值 unknown——事实取不到不误关（§2.2）。"""
    prs, issues = [], []
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        if data.get("error"):
            continue
        full = f"{xrepos.OWNER}/{repo}"
        seen_pr = set()
        for state, key in (("open", "open_prs"), ("closed", "merged_prs"),
                           ("closed", "closed_prs")):
            for pr in data.get(key) or []:
                if pr.get("number") in seen_pr:
                    continue
                seen_pr.add(pr.get("number"))
                prs.append({"repo": full, "number": pr.get("number"),
                            "state": state, "title": pr.get("title") or "",
                            "body": pr.get("body") or "",
                            "merged_at": pr.get("merged_at"),
                            "base_ref": pr.get("base_ref")})
        seen_issue = set()
        for state, key in (("open", "open_issues"),
                           ("closed", "closed_issues")):
            for it in data.get(key) or []:
                if it.get("number") in seen_issue:
                    continue
                seen_issue.add(it.get("number"))
                issues.append({"repo": full, "number": it.get("number"),
                               "state": state,
                               "title": it.get("title") or "",
                               "body": it.get("body") or "",
                               "created_at": it.get("created_at")})
        for num, state in (data.get("issue_states") or {}).items():
            if state and int(num) not in seen_issue:
                issues.append({"repo": full, "number": int(num),
                               "state": state, "title": "", "body": ""})
    return {"prs": prs, "issues": issues, "branches": []}


def _proposal_records(comments_map):
    """已发 B 级提议的反馈记录（反馈回路，§5）：提议标记评论之后
    首个行首 /close＝采纳、/hold＝驳回，无回音＝pending。只认非
    文员评论（标记评论本身含命令说明，不自证）。"""
    records = []
    for _num, comments in (comments_map or {}).items():
        if not comments:
            continue
        for idx, c in enumerate(comments):
            m = _B_PROPOSAL_MARKER_RE.search(c.get("body") or "")
            if not m:
                continue
            outcome, signer, verdict_url = "pending", None, ""
            for later in comments[idx + 1:]:
                body = later.get("body") or ""
                if body.startswith("[文员]") or "<!-- clerk:" in body:
                    continue
                if find_command(body, "/close") is not None:
                    outcome = "accept"
                    signer = parse_command_signer(body)
                    verdict_url = later.get("html_url") or ""
                    break
                if find_command(body, "/hold") is not None:
                    outcome = "reject"
                    signer = parse_command_signer(body)
                    verdict_url = later.get("html_url") or ""
                    break
            records.append({"rule": m.group(1), "outcome": outcome,
                            "number": int(_num) if str(_num).isdigit()
                            else None, "signer": signer,
                            "proposal_url": c.get("html_url") or "",
                            "verdict_url": verdict_url})
    return records


def plan_close_when(ev, rows, now, stamps=None, mode=None, exclude=()):
    """close_when A 级自动关单＋无合同旧单 B 级提议（ops#303）。

    A 级：合同 close_when 全真＋无活板行覆盖＋稳定期（pending 标记
    评论为第 1 次全真，本轮复核仍全真且合同版本/证据摘要未变才
    关，连续 2 次扫描成立，§5）-> 关单＋逐项回执评论。谓词
    unknown/false、活行覆盖、评论面读不到：一律不关（误关防护）。
    开关 mode=B（clerk/auto-close-mode，回滚口径）：全真只发 B 级
    提议不关单。B 级：无 close_when 旧单显式关联 PR 已合入目标
    分支＋无活行 -> 提议评论（同证据只提一次，标记幂等）；反馈
    驳回率超 30% 且样本≥10 的规则自动降 C、不再提议，统计每轮
    noop 出数。exclude：本轮 plan_ops_autoclose 已关单号集（不重
    复动作）。采纳执行（与 ops302 斜杠命令兼容）：B 级单无活板行，
    /close 销行路径无行可销、不代关；提议后首个署名 /close 在此
    执行关单（仍无活行才关，有活行交行主 /close 最后一手口径；
    未署名 /close 只计反馈统计、不执行关单）。
    提议同步落板行（ops#438）：发提议同轮落 pool 提议行
    （src=b-proposal-<单号>，同单去重一单一活行，后续新提议只在
    原行 meta 留痕补依据）；存量 pending 提议无行时回填一行；
    反馈扫描自收口——单已关／已 /close 或 /hold 决断／规则降 C
    取代时，文员把提议行 done 并在行 meta 留证据链接，不留僵尸行。
    评论与落行分两个动作（iolive 同动作带 comment 时不处理 row）。"""
    snap = ev.get("xrepo") or {}
    data = snap.get("muse-ops") or {}
    if not data or data.get("error"):
        return []
    if mode is None:
        mode = _worldbuild.auto_close_mode(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    comments_map = data.get("issue_comments") or {}
    facts = _close_facts(snap)
    issues = [dict(it, repo=f"{xrepos.OWNER}/muse-ops", state="open")
              for it in data.get("open_issues") or []]
    contracts = _worldbuild.parse_contracts(issues)
    by_number = {c["number"]: c for c in contracts}
    records = _proposal_records(comments_map)
    stats = _derive.proposal_stats(records)
    live_refs = {r.get("ref") for r in rows
                 if r.get("state") in ("ready", "doing")
                 and not is_b_proposal_row(r)}
    actions = []
    for rule, st in sorted(stats.items()):
        rate = ("无样本" if st["reject_rate"] is None
                else f"{st['reject_rate']:.0%}")
        actions.append(noop(
            f"B 级提议回路统计 规则 {rule}：提议 {st['proposed']} "
            f"采纳 {st['accepted']} 驳回 {st['rejected']} "
            f"待反馈 {st['pending']} 驳回率 {rate}"
            f"（样本 {st['sample']}）"
            + ("，已自动降 C 不再提议" if st["demoted"] else "")))
    # --- 提议行同步（ops#438）：落行／去重留痕／自收口／存量回填
    open_numbers_all = {it.get("number") for it in issues}
    closed_numbers = {it.get("number")
                      for it in data.get("closed_issues") or []}
    closed_numbers |= {int(num) for num, state
                       in (data.get("issue_states") or {}).items()
                       if state == "closed" and str(num).isdigit()}
    # open 列表截断时「不在 open」不作已关证据（宁可留行下轮再判）
    open_truncated = any("截断" in str(d)
                         for d in data.get("degraded") or [])
    prop_rows = {}
    for r in rows:
        if is_b_proposal_row(r) and r.get("state") in ("ready", "doing"):
            m = re.fullmatch(r"b-proposal-(\d+)", str(r.get("src")))
            if m:
                prop_rows.setdefault(int(m.group(1)), r)
    ensured = set()  # 本轮已计划落行/留痕的单号（防回填与新提议叠行）

    def ensure_proposal_row(n, rule, evidence):
        """同单恰一活提议行：无行落 pool 行，有行只留痕补新依据。"""
        if n in ensured:
            return
        ensured.add(n)
        row = prop_rows.get(n)
        if row is not None:
            actions.append({
                "kind": "b-proposal-row-note", "writes": 1,
                "text": f"B 级提议新依据留痕行 #{row['id']}（ops#{n}，"
                        f"规则 {rule}，同单不叠行）",
                "draft": f"新提议依据（规则 {rule}）：{evidence}",
                "update": {"id": row["id"], "set": {}}})
            return
        actions.append({
            "kind": "b-proposal-row", "writes": 1,
            "text": f"B 级提议落 pool 行 ops#{n}（规则 {rule}）",
            "draft": (f"提议依据：{evidence}。采纳：回 `[代号] /close` "
                      "或直接关单；驳回：回 `[代号] /hold <原因>`。"
                      "本行关闭条件：单被关／出现 /close 或 /hold "
                      "决断／规则降 C 时文员自收口 done（或认领者附"
                      "证据链接自行 done）。"),
            "row": {"owner": "pool", "state": "ready",
                    "ref": teamlib.make_ref("muse-ops", n),
                    "kind": "check",
                    "src": f"{B_PROPOSAL_SRC_PREFIX}{n}",
                    "title": (f"[文员B级提议] ops#{n} 规则 {rule}："
                              "判关单提议采纳/驳回（/close 或 /hold）")}})

    def done_proposal_row(n, reason, evidence_url):
        row = prop_rows.pop(n, None)
        if row is None:
            return
        link = evidence_url or (
            f"https://github.com/{xrepos.OWNER}/muse-ops/issues/{n}")
        actions.append({
            "kind": "row-done", "writes": 1,
            "text": f"B 级提议行 #{row['id']} 文员自收口 done"
                    f"（ops#{n}：{reason}）",
            "draft": f"文员自收口：{reason}。证据：{link}",
            "done": row["id"]})

    # 自收口＋回填：按单聚合反馈记录。仍有 pending 且规则未降 C
    # -> 确保提议行在板（存量回填）；无 pending（已决断）/规则
    # 降 C 取代/单已关 -> done 提议行。评论读不到的单不判不销。
    by_issue = {}
    for rec in records:
        if rec.get("number") is not None:
            by_issue.setdefault(rec["number"], []).append(rec)
    for n in sorted(set(by_issue) | set(prop_rows)):
        if comments_map.get(str(n)) is None and n in open_numbers_all:
            continue  # 评论面读不到：反馈无从判，本轮不销不回填
        recs = by_issue.get(n) or []
        pending = [r for r in recs if r["outcome"] == "pending"
                   and not (stats.get(r["rule"]) or {}).get("demoted")]
        issue_closed = n in closed_numbers or (
            n not in open_numbers_all and not open_truncated)
        if pending and not issue_closed and n in open_numbers_all:
            if n in prop_rows:
                continue  # 行已在板；新依据留痕走新提议路径
            rec = pending[-1]
            ensure_proposal_row(
                n, rec["rule"],
                f"存量 pending B 级提议回填，提议评论 "
                f"{rec.get('proposal_url') or '（链接缺失）'}")
        elif n in prop_rows:
            decided = [r for r in recs if r["outcome"] != "pending"]
            if issue_closed:
                done_proposal_row(n, "单已关闭", "")
            elif decided and not pending:
                rec = decided[-1]
                verb = "采纳 /close" if rec["outcome"] == "accept" \
                    else "驳回 /hold"
                done_proposal_row(
                    n, f"提议已{verb}"
                       + (f"（{rec['signer']}）" if rec.get("signer")
                          else ""),
                    rec.get("verdict_url") or "")
            elif recs and not pending:
                done_proposal_row(n, "规则已降 C，提议被取代",
                                  recs[-1].get("proposal_url") or "")

    # --- B 级采纳执行：提议后署名 /close -> 关单（见 docstring）
    closing = set()
    open_numbers = {it.get("number") for it in issues}
    for rec in records:
        n = rec.get("number")
        if rec.get("outcome") != "accept" or not rec.get("signer"):
            continue
        if n is None or n not in open_numbers or n in exclude \
                or n in closing:
            continue
        if teamlib.make_ref("muse-ops", n) in live_refs:
            continue  # 有活行：交 ops302 /close 行主口径，不代关
        closing.add(n)
        body = (f"[文员] B 级提议采纳回执：{rec['signer']} 已回 "
                f"`/close` 采纳规则 `{rec['rule']}` 提议，"
                f"本单无未 done 板行，文员关单。")
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"B 级提议采纳关单 muse-ops#{n}"
                    f"（{rec['signer']} /close）",
            "close_issue": {"repo": "muse-ops", "number": n},
            "comment": {"repo": "muse-ops", "number": n,
                        "key": f"b-proposal-accept-{n}",
                        "body": body}})
    # --- A 级 / 开关降 B：有 close_when 合同的单
    for issue in issues:
        n = issue.get("number")
        contract = by_number.get(n)
        if n is None or not contract or not contract.get("close_when"):
            continue
        if n in exclude or n in closing:
            continue
        comments = comments_map.get(str(n))
        if comments is None:
            continue  # 评论面读不到：稳定期/幂等无从判，本轮不判
        ref = teamlib.make_ref("muse-ops", n)
        if ref in live_refs:
            continue  # 活行覆盖：有人在办，不自动关（误关防护）
        ok, unknown, detail = _derive.eval_all(
            contract["close_when"], facts, now)
        if not ok:
            continue  # false/unknown 都不关；unknown 义务面另行呈现
        receipt = _derive.close_receipt(
            f"{xrepos.OWNER}/muse-ops#{n}", contract, detail, streak=2)
        if mode == "B":
            proposal = {"rule": _derive.RULE_CLOSE_WHEN,
                        "ref": f"{xrepos.OWNER}/muse-ops#{n}",
                        "evidence": ("close_when 全真（自动关单开关 B 档，"
                                     "降为提议）："
                                     + "；".join(
                                         f"{d['pred']}=true"
                                         for d in detail)),
                        "link": detail[0].get("link") if detail else "",
                        "command": "/close"}
            if (stats.get(_derive.RULE_CLOSE_WHEN) or {}).get("demoted"):
                continue
            body, key = _derive.proposal_body(proposal)
            if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
                   for c in comments):
                continue
            actions.append({
                "kind": "b-proposal", "writes": 1, "draft": None,
                "text": f"B 级提议关单 muse-ops#{n}（开关 B 档，"
                        "close_when 全真降提议）",
                "comment": {"repo": "muse-ops", "number": n,
                            "key": key, "body": body}})
            ensure_proposal_row(n, proposal["rule"],
                                proposal["evidence"])
            continue
        _pending_body, pending_key = _derive.close_receipt_body(
            receipt, pending=True)
        seen_pending = any(
            f"<!-- clerk:{pending_key} -->" in (c.get("body") or "")
            for c in comments)
        if not seen_pending:
            body, key = _derive.close_receipt_body(receipt, pending=True)
            actions.append({
                "kind": "close-when-pending", "writes": 1, "draft": None,
                "text": f"close_when 全真稳定期观察 muse-ops#{n}"
                        "（第 1 次，下轮复核）",
                "comment": {"repo": "muse-ops", "number": n,
                            "key": key, "body": body}})
            continue
        body, key = _derive.close_receipt_body(receipt, pending=False)
        actions.append({
            "kind": "close-issue", "writes": 1, "draft": None,
            "text": f"文员自动关单 muse-ops#{n}（close_when 全真＋"
                    "稳定期满，逐项回执）",
            "close_issue": {"repo": "muse-ops", "number": n},
            "comment": {"repo": "muse-ops", "number": n,
                        "key": key, "body": body}})
    # --- B 级：无合同旧单提议（规则降 C 时 derive 内已抑制）
    proposals, _stats = _derive.b_level_proposals(
        facts, contracts, rows, records)
    for proposal in proposals:
        m = _derive._REF.match(proposal["ref"])
        if not m or m.group(1) != f"{xrepos.OWNER}/muse-ops":
            continue  # 提议评论只发工单正本仓（评论面同源）
        n = int(m.group(2))
        if n in exclude or n in closing:
            continue
        comments = comments_map.get(str(n))
        if comments is None:
            continue
        body, key = _derive.proposal_body(proposal)
        if any(f"<!-- clerk:{key} -->" in (c.get("body") or "")
               for c in comments):
            continue  # 同证据已提议过，不重复催
        actions.append({
            "kind": "b-proposal", "writes": 1, "draft": None,
            "text": f"B 级提议关单 muse-ops#{n}（规则 "
                    f"{proposal['rule']}：{proposal['evidence']}）",
            "comment": {"repo": "muse-ops", "number": n,
                        "key": key, "body": body}})
        ensure_proposal_row(n, proposal["rule"],
                            proposal["evidence"])
    return actions



def parse_handoff(body):
    """`/handoff @对象 一句交接` 交接给人（收敛稿 §4，现行格式）；
    `/handoff [说明]` 无 @对象＝回池（by940528-sudo/muse-ops#302，
    设计 §9 Phase 3）。返回 {"target", "note"}：target 为 None 表示
    回池；@ 形态 note 为 None 表示缺交接说明。"""
    rest = find_command(body, "/handoff")
    if rest is None:
        return None
    rest = rest.strip().lstrip("｜| ").strip()
    m0 = re.match(r"@(\S+)(?:\s+(.*))?$", rest, re.S)
    if m0:
        note = " ".join(m0.group(2).split()) if m0.group(2) else None
        return {"target": m0.group(1), "note": note or None}
    return {"target": None,
            "note": " ".join(rest.split()) or None}


def plan_handoff(ev, rows, now, stamps=None):
    """`/handoff @对象 一句交接`（收敛稿 §4）：交接本线程署名者未 done 的行
    （doing 优先、同态取最小行号，与 /blocked 同挂行规则），gen+1。
    来源评论 id 与交接同批落进行 meta.handoff_src：同一评论重扫
    （轮询扫描 3 小时窗内逐轮重扫）先查标记短路，署名者同 ref
    还有其他未 done 行也不逐轮级联交出。交接说明必填（接手人要
    知道断点在哪）——缺了建行请补（同 /blocked 口径）。"""
    h = parse_handoff(ev["body"])
    n = ev["number"]
    if not h:
        return [noop("含 /handoff 但格式无法解析（须为 `/handoff @对象 一句交接` 或 `/handoff 说明` 回池），不交接")]
    signer = parse_command_signer(ev["body"])
    if not signer:
        return [noop(f"/handoff 未署名 [代号]，身份缺失，无法确定署名者的行，不交接（#{n}）")]
    cid = ev.get("comment_id")
    src_key = f"c{cid}" if cid is not None else None
    if src_key and any(src_key in _handoff_srcs(
            teamlib.parse_meta(r.get("meta", ""))) for r in rows):
        return [noop(f"/handoff 来源评论已交接过（meta.handoff_src={src_key}），不再交接")]
    if h["target"] and h["target"] not in _members(rows, stamps):
        return [noop(f"/handoff 对象 {h['target']} 不在现算成员集合，不交接（#{n}）")]
    if h["target"] and not h["note"]:
        src = _needs_human_src(ev, "handoff-no-note", signer)
        if _src_already_built(rows, src):
            return [noop(f"/handoff 来源评论已建过补说明行（src={src}），不再建行")]
        draft = (f"@{signer} 交接请补一句说明（断点／下一步）：`/handoff @{h['target']} 说明`，"
                 f"文员才能把行交出去（#{n}）。")
        return [needs_human(
            f"/handoff 未附交接说明，行不动（#{n}），建行请 {signer} 补说明",
            draft, signer, thread_ref(ev), src)]
    if h["target"] and h["target"] == signer:
        return [noop(f"/handoff 对象即署名者本人（{signer}），不交接（#{n}）")]
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    if not mine:
        return [noop(f"本线程无 {signer} 未 done 的行，/handoff 无行可交（#{n}）")]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    row = mine[0]
    target = h["target"] or "pool"
    note = h["note"] or "（无说明）"
    draft = (f"@{signer} 已把行 #{row['id']} "
             + (f"交接给 @{target}：{note}。请 @{target} 落戳接手。"
                if h["target"] else
                f"回池供认领：{note}。"))
    # 交接/回池同动作清租约、holder 与 hold：新 owner/池认领者
    # 从 ready 起算，不继承上一手会话锁与暂停态。
    upd = {"owner": target, "state": "ready", "lease_until": 0,
           "holder": "", "gen": int(row["gen"] or 0) + 1}
    meta = teamlib.parse_meta(row.get("meta", ""))
    for k in ("hold", "hold_by", "hold_at", "hold_ref"):
        meta.pop(k, None)
    meta["handoff_note"] = note
    meta["handoff_by"] = signer
    if src_key:
        # 只留最近 20 个来源，防 meta 无限膨胀（同 rounds_src 口径）
        meta["handoff_src"] = ",".join(
            (_handoff_srcs(meta) + [src_key])[-20:])
    upd["meta"] = teamlib.fmt_meta(meta)
    return [{"kind": "handoff-row",
             "text": (f"行 #{row['id']} "
                      + (f"交接：owner {signer}→{target}" if h["target"]
                         else f"回池：owner {signer}→pool")
                      + f"（gen {row['gen']}→{int(row['gen'] or 0) + 1}）：{note}"),
             "writes": 1, "draft": draft,
             "update": {"id": row["id"], "set": upd}}]


def _pr_closed_now(ev):
    """pr-opened 处理前校验 PR 当前状态（板行 1713，pings#80 时序：
    合入销行后迟到的 pr-opened 事件复活审查行）。返回 (已关闭, 措辞)
    或 None（判不准/仍 open）。证据序：对账快照（处理时刻现列，
    open 名单优先——关闭又重开以 open 为准）> 事件状态字段
    （enrich 现查优先于载荷快照，见 normalize_event）。快照里
    open/closed 均不见（窗口外/截断）时退事件字段，不误判。"""
    n = ev.get("number")
    data = (ev.get("xrepo") or {}).get(ev.get("repo")) or {}
    if data and not data.get("error"):
        if n in {p.get("number") for p in data.get("open_prs") or []}:
            return None
        for p in data.get("closed_prs") or []:
            if p.get("number") == n:
                return True, ("已合入" if p.get("merged_at")
                              else "已关闭（未合入）")
    if ev.get("pr_merged"):
        return True, "已合入"
    if ev.get("pr_state") == "closed":
        return True, "已关闭"
    return None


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
        cmds = [c for c in ("/verdict", "/blocked", "/hold", "/ready",
                            "/close", "/done", "/handoff", "/ask", "/round")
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
        if "/hold" in cmds:
            return plan_hold(ev, rows, now, stamps)
        if "/ready" in cmds:
            return plan_ready(ev, rows, now, stamps)
        if "/close" in cmds:
            return plan_close_cmd(ev, rows, now, stamps)
        if "/done" in cmds:
            return plan_done_human(ev, rows, now, stamps)
        if "/handoff" in cmds:
            return plan_handoff(ev, rows, now, stamps)
        if "/ask" in cmds:
            return plan_ask(ev, rows, now, stamps)
        if "/round" in cmds:
            return plan_round(ev, rows, now, stamps)
        mention = plan_user_mention_event(ev, rows, stamps)
        esc = plan_comment_escalation(ev, rows, stamps)
        if mention or esc:
            return mention + esc
        return [noop("评论无斜杠命令，文员不动作（请求须落板行，评论不承载义务）")]

    if t == "pr-opened":
        closed_now = _pr_closed_now(ev)
        if closed_now:
            # 防复活（板行 1713）：PR 已关闭/合入时迟到或重放的
            # pr-opened（opened/synchronize/reopened/edited）不建
            # 待审行、不刷新旧行、不补机读行，noop 留据；滞留 ready
            # 行由同轮/下轮对账收尾③销，doing 行留本人收尾。
            return [noop(
                f"PR #{ev['number']} {closed_now[1]}（state=closed），"
                f"迟到 pr-opened 事件（action={ev.get('action') or '?'}）"
                f"不建待审行（防滞后审查行，板行 1713）")]
        ml = parse_machine_line(ev["body"], _members(rows, stamps))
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
                draft = (f"@{ml['author']} PR #{ev['number']} 正文开头缺有效的机读行（{reason}），文员无法建待审行。\n"
                         f"请按模板补首行：`代次：N｜执行人：代号｜审查者：代号｜验收人：bai0`。")
                return [{"kind": "fix-machine-line-row",
                         "text": f"建「补机读行」行给 {ml['author']}：ref={ref}，PR #{ev['number']} 缺机读行（{reason}）",
                         "writes": 1, "draft": draft,
                         "row": {"owner": ml["author"], "state": "ready",
                                 "ref": ref, "kind": "check",
                                 "src": f"pr-{ev['number']}:machine-line",
                                 "title": f"[补机读行] PR #{ev['number']}（{reason}）"}}]
            draft = (f"PR #{ev['number']} 正文开头缺有效的机读行（{reason}），文员无法建待审行，"
                     f"也无法确定执行人代号。\n请执行人按模板补首行：`代次：N｜执行人：代号｜审查者：代号｜验收人：bai0`。")
            # 作者未知 -> 补行无处落：必须在 PR 上真发提示评论（2026-12-11
            # 修 #39/#45/#46：旧版只留日志草稿、评论从未发出，作者根本
            # 不知道行没建成）。评论带 clerk 幂等标记，重放不重复发。
            return [{"kind": "comment",
                     "text": f"PR #{ev['number']} 缺机读行（{reason}），且执行人代号未知，补机读行行暂缓，在 PR 上发提示评论",
                     "writes": 1, "draft": draft,
                     "comment": {"repo": ev["repo"], "number": ev["number"],
                                 "key": f"machine-line-{ev['number']}",
                                 "body": draft}}]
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
        # M11：PR 首帖状态块即时维护（S2：新建审查行 id 不预估——
        # next_row_id 不含归档 id、撞 id 顺延/建行失败都会让指针
        # 指错行；只用板上已有行作指针，无已有行则本轮不写块，
        # schedule 对账段下一轮以真实行 id 补齐）。
        mine = [r for r in rows if r["ref"] == ref]
        used = bookkeep.rounds_of(review[0]) if review else 0
        sb = status_block_action(ev["repo"], ev["number"], ev["body"],
                                 mine, used)
        if sb:
            actions.append(sb)
        return actions

    if t == "pr-closed":
        # 未合入关闭：不自动 done 其行（活可能改目标续做），建核去向行给作者
        matched = [r for r in rows if r["ref"] == thread_ref(ev)
                   and r["state"] != "done"]
        if not matched:
            return [noop(f"PR #{ev['number']} 未合入关闭，板上无未完行，无动作")]
        ids = "、".join(f"#{r['id']}" for r in matched)
        owner, missing = teamlib.checked_owner(
            parse_machine_line(ev["body"], _members(rows, stamps))["author"],
            _members(rows, stamps))
        mark = "（身份缺失：PR 正文无机读行执行人，暂落 bai0）" if missing else ""
        actions = [{"kind": "check-closure-row",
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
        sb = status_block_action(ev["repo"], ev["number"], ev["body"],
                                 matched, None)
        if sb:
            actions.append(sb)
        return actions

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
        ml0 = parse_machine_line(ev["body"] or "", _members(rows, stamps))
        # 关联单号唯一正本 ghsource.linked_issue_numbers（Closes＋
        # 首行机读行「单：#N」，多 PR 父单 P1-12 同口径）。
        linked = ghsource.linked_issue_numbers(ev["body"])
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
                        parse_machine_line(ev["body"],
                                           _members(rows, stamps))["author"],
                        _members(rows, stamps))
                mark2 = "（身份缺失，暂落 bai0）" if miss2 else ""
                # M8：关闭条件三段化呈现＋归属记 meta；验收人以单据
                # 正文声明为准（验收人：<代号>），无声明用行 owner；
                # 旧口径「验收人：值日/pool」归池内认领者呈现。
                acc_name = (re.search(r"验收人\s*[:：]\s*([^\s｜|。；]+)",
                                      body or "") or [None, acceptor])[1]
                if acc_name in ("值日", "pool"):
                    acc_name = "池内认领者"
                closure_text, closure_meta = teamlib.closure_section_owners(
                    body, acc_name)
                if miss2:
                    closure_meta["identity"] = "missing"
                actions.append({"kind": "check-closure-row",
                                "text": f"建「核关闭条件」行给 {acceptor}{mark2}：ref={teamlib.make_ref(ev['repo'], no)}，待核 #{no} 关闭条件；{closure_text}",
                                "writes": 1, "draft": None,
                                "row": {"owner": acceptor, "state": "ready",
                                        "ref": teamlib.make_ref(ev["repo"], no),
                                        "kind": "check",
                                        "src": f"pr-{ev['number']}:merged",
                                        "title": f"[核] #{no} 关闭条件核查（PR #{ev['number']} 合入）",
                                        "meta": teamlib.fmt_meta(closure_meta)}})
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
    # M11：合入/关单后首帖状态块指针同步到投影行（done 行仍有所指）。
    sb = status_block_action(
        ev["repo"], ev["number"], ev["body"],
        [r for r in projected if r["ref"] == thread_ref(ev)], None)
    if sb:
        actions.append(sb)
    if not actions:
        actions.append(noop(f"无匹配板行（ref={thread_ref(ev)}），无动作"))
    return actions


def plan(ev, rows, now, seen, stamps=None):
    """plan 入口：内层规划 + 跨仓引用误链 lint（评论/PR 正文事件）。
    lint 追加 needs-human 行提示作者，不改变内层动作。"""
    actions = _plan_inner(ev, rows, now, seen, stamps)
    if ev.get("key") in seen:
        return actions  # 去重命中不跑 lint，重放不反复产提醒草稿（P0-6）
    if (ev.get("type") in ("pr-opened", "pr-closed", "pr-merged",
                           "issue-closed") and ev.get("xrepo")):
        # 事件轮对账（ops#195）：快照在位时顺带跑 M7 对账，不再只挂
        # schedule。本轮事件路已规划建行的 ref 传下去防同轮双建。
        planned_refs = {a["row"]["ref"] for a in actions
                        if a.get("row") and a.get("kind") == "review-row"}
        # 同轮事件路已产 row-done 的行对账不再重复产（pr-merged
        # 销行＋对账收尾③扩围后同行可两路命中，板行 1713）
        done_already = {a["done"] for a in actions if a.get("done")}
        actions += [a for a in plan_xrepo_reconcile(
            ev, rows, now, stamps, planned_refs=planned_refs)
            if not (a.get("done") and a["done"] in done_already)]
    if ev.get("type") in ("comment", "pr-opened") and not (
            ev.get("type") == "pr-opened" and _pr_closed_now(ev)):
        # 已关闭 PR 的迟到 pr-opened 已 noop，不再为其正文落 lint 行
        tips = cross_ref_lint(ev.get("body") or "", ev.get("repo") or "")
        if tips:
            owner = ev.get("signer") or "pool"
            # 去重键只认 ref（by940528-sudo/muse-ops#436）：正文编辑后
            # 提示集合变化若带 digest 入键，同单会再落一行未 done 的
            # 重复提示（板行 2382/2386 同 ref 双行实测）；同 kind+src
            # 未 done 行在板即 skipped_dup，提示行 done 后新裸引用
            # 仍可新建，不靠 digest 区分。
            actions.append(needs_human(
                "跨仓引用误链提示：" + "；".join(tips),
                "引用格式提醒（裸 # 号只链本仓同号单）：\n"
                + "\n".join(f"- {t}" for t in tips),
                owner, thread_ref(ev),
                f"needs-human:cross-ref:{thread_ref(ev)}"))
    if review_chain_mode() == "derive":
        # 板行 2671：抑制预落评审行时，靠新建行取代存量池行的
        # 收尾销行（review_chain_supersede）必须同抑制——只抑
        # 制建行、不抑制销行，存量池复审行被孤儿销掉、PR 无在
        # 审行（muse-pings#121 板行 2658/2670）。有活保留行的
        # 销重与当前头已有 verdict 的收尾不带标记、照常执行。
        kept = [a for a in actions
                if a.get("kind") not in REVIEW_CHAIN_ROW_KINDS
                and not a.get("review_chain_supersede")]
        dropped = len(actions) - len(kept)
        if dropped:
            kept.append(noop(
                f"派生驱动档（by940528-sudo/muse-ops#297）：抑制文员预落评审行/取代销行 {dropped} 件，"
                "review/rework/re-review 由 derive 收件箱＋池认领呈现，存量池审查行不销；"
                "回滚改 clerk/review-chain-mode 为 legacy"))
        actions = kept
    return actions


# ---------- 输出（干跑：只打日志 + 印评论草稿；实际写入永远是 0） ----------

def emit(actions, return_kept=False, members=None):
    """输出计划（干跑：只打日志+草稿）。不设写入上限（2026-12-11
    删熔断）：计划有几项输出几项，不再按最近 60 分钟提交数丢弃
    超额部分。
    members 为现算人员集合（生产调用点必传）；None 时 valid_owner
    退形状准入——只许无板/戳上下文的调用点（如单测直调）用。
    写入校验：带 row 载荷的动作 owner 不合法（valid_owner：现算
    集合＋形状双关）-> 当场拦下（评审 P0-3），转 needs-human 真
    投递建行给 pool（ops#94：不产 writes:0 只打日志的假动作）；
    iolive 写入边界形状回退仍作最后一道闸拒写进 failed。"""
    fixed = []
    for a in actions:
        row = a.get("row")
        if row is not None and not teamlib.valid_owner(row.get("owner", ""), members):
            ref = row.get("ref") or ""
            fixed.append(needs_human(
                f"拒写：计划行 owner={row.get('owner')!r} 不在成员集合"
                f"（身份缺失），已拦下并建行给 pool（原计划 [{a['kind']}] "
                f"{a['text'][:60]}）",
                f"计划行 owner={row.get('owner')!r} 不在现算成员集合，"
                f"原计划 [{a['kind']}] {a['text']} 未落盘；"
                f"请 pool 核身份后处置。",
                "pool", ref,
                f"needs-human:invalid-owner:{row.get('owner')}:{ref}"))
        else:
            fixed.append(a)
    actions = fixed
    planned = sum(a["writes"] for a in actions)
    for a in actions:
        log(f"计划 [{a['kind']}] {a['text']}")
        if a["draft"]:
            for line in a["draft"].splitlines():
                log(f"  草稿｜{line}")
    if return_kept:
        return actions
    log(f"干跑完成：计划写入 {planned} 项，实际写入 0 项（干跑不落行、不改单、不发评论）")
    return planned


def apply_shadow(actions, repo_root, rows, now):
    """影子模式执行（评审第六节）：计划动作经 iolive.BoardWriter 落到
    board-shadow/（LocalTransport，真实 board/ 零写入），评论草稿落
    clerk-drafts/ 文件（不发真实评论），另写一份 run 摘要供逐日 diff。
    返回 BoardWriter.apply 的结果 dict。"""
    writer = iolive.BoardWriter(iolive.LocalTransport(repo_root),
                                board_dir_name="board-shadow",
                                archive_dir_name="board-shadow-archive")
    writer.simulate_file_deletes = True  # 影子只模拟删 transfer，不动真文件
    writer.archived_ids = teamlib.archived_ids_in_dir(
        os.path.join(repo_root, "board-shadow-archive"))
    result = writer.apply(actions, rows, {}, now)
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
            if a.get("patch_body"):
                pb = a["patch_body"]
                f.write(f"  将维护状态块：{pb['repo']}#{pb['number']} "
                        f"板行 {'、'.join(str(i) for i in pb['row_ids'])}\n")
            if a.get("comment"):
                f.write(f"  将发评论：#{a['comment']['number']} key={a['comment'].get('key')} "
                        f"正文首行：{(a['comment'].get('body') or '').splitlines()[0][:80]}\n")
            if a.get("delete_file"):
                f.write(f"  将删文件（影子模拟）：{a['delete_file']['path']}\n")
        f.write(f"written={result['written']} skipped_dup={result['skipped_dup']} "
                f"failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')} "
                f"closed={result.get('closed')} commented={result.get('commented')} "
                f"comment_skipped={result.get('comment_skipped')} "
                f"patched={result.get('patched')} "
                f"patch_skipped={result.get('patch_skipped')} "
                f"deleted={result.get('deleted')}\n")
    log(f"影子执行：草稿 {n} 份落 clerk-drafts/，摘要 {summary}")
    return result


def bai0(argv=None):
    ap = argparse.ArgumentParser(description="文员（ops #27）：默认 dry-run，workflow 自动事件 live")
    ap.add_argument("--event-name", required=True,
                    choices=["pull_request", "issues", "issue_comment", "schedule"])
    ap.add_argument("--event-file", default=None,
                    help="GitHub 事件载荷 JSON（默认 $GITHUB_EVENT_PATH）")
    ap.add_argument("--board-dir", default="board")
    ap.add_argument("--now", type=int, default=None, help="回放用冻结时刻（epoch 秒）")
    ap.add_argument("--dedup-file", default=None, help="去重记录（只读，干跑不写）")
    ap.add_argument("--stamps-dir", default=None, help="戳目录（默认 board-dir 同级的 stamps/；该目录不存在时改读 stamps 孤儿分支）")
    ap.add_argument("--source", default="local", choices=["local", "gh"])
    ap.add_argument("--dry-run", action="store_true",
                    help="强制 dry-run 零写入，覆盖 $CLERK_MODE/--mode/--live")
    ap.add_argument("--live", action="store_true", help="等同 --mode live（仍须 CLERK_LIVE_ENABLE=1）")
    ap.add_argument("--mode", default=None, choices=["dry-run", "shadow", "live"],
                    help="运行模式（默认取 $CLERK_MODE，再默认 dry-run）")
    args = ap.parse_args(argv)

    mode = args.mode or ("live" if args.live else None) \
        or os.environ.get("CLERK_MODE") or "dry-run"
    if args.dry_run:
        mode = "dry-run"  # --dry-run 真生效：旗标压过一切模式来源
    if mode == "live" and os.environ.get("CLERK_LIVE_ENABLE") != "1":
        print(f"{PREFIX} 拒绝：live 接线已备但未放行——转正切换日由 bai0 置 "
              f"CLERK_LIVE_ENABLE=1 后才可实写（转正门 #212），本次拒绝",
              file=sys.stderr)
        return 2
    degraded = []  # 降级计数随运行结果披露（ops#94），不静默
    path = args.event_file or os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        print(f"{PREFIX} 缺事件文件：传 --event-file 或置 $GITHUB_EVENT_PATH", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    if args.source == "gh":
        import ghsource
        import team_transport

        def clerk_issue_api(method, repo, path, body=None):
            """issue 侧只读 API（跨仓快照构建用）：凭据分工与 live 传输
            _issue_api 同口径——CLERK_GH_TOKEN 在位时临时切换 TEAM_AUTH
            用之（全仓 Issues 读权限在它名下；写板用的 github.token 够
            不到其他仓），调用后恢复；不在位则沿用 TEAM_AUTH 现行值。
            例外：muse-pings 本仓 check-runs 路径不切换——CLERK 令牌
            无 Checks 读权限，github.token（GH_BOARD_TOKEN）带
            workflow checks:read 可精确读本仓 CI（CI 红提醒，
            2026-12-13）；其余仓 check-runs 仍 403，planner 退
            mergeable_state 持续判读。"""
            old = os.environ.get("TEAM_AUTH")
            switched = bool(os.environ.get("CLERK_GH_TOKEN")) and not (
                repo.endswith("/muse-pings")
                and "check-runs" in path
                and os.environ.get("GH_BOARD_TOKEN"))
            if switched:
                os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
            try:
                return team_transport.call_api(method, repo, path, body)
            finally:
                if switched:
                    if old is None:
                        os.environ.pop("TEAM_AUTH", None)
                    else:
                        os.environ["TEAM_AUTH"] = old

        def clerk_graphql_api(query, variables=None):
            """GraphQL 批量读（by940528-sudo/muse-ops#452 挪池）：凭据切换同
            clerk_issue_api——CLERK_GH_TOKEN 在位时用之（全仓
            Issues/PR 读权限在它名下），调用后恢复。"""
            old = os.environ.get("TEAM_AUTH")
            switched = bool(os.environ.get("CLERK_GH_TOKEN"))
            if switched:
                os.environ["TEAM_AUTH"] = "env:CLERK_GH_TOKEN"
            try:
                return team_transport.call_graphql(query, variables)
            finally:
                if switched:
                    if old is None:
                        os.environ.pop("TEAM_AUTH", None)
                    else:
                        os.environ["TEAM_AUTH"] = old

        repo_info = payload.get("repository") or {}
        repo_full = (repo_info.get("full_name")
                     or f"by940528-sudo/{repo_info.get('name', 'muse-pings')}")
        gs = ghsource.GhSource()

        def _build_xrepo(now0):
            # M7 跨仓对账快照：构建失败只跳过对账段，不拖垮本轮。
            try:
                import xrepos
                # 对账范围即仓注册表全仓（xrepos.XREPO_REPOS 派生
                # 自 teamlib.REPO_REGISTRY，含 muse-pings 本仓与
                # muse-math）；状态块维护、自动关单/催办同吃此快照。
                source = xrepos.XRepoSource(
                    api=clerk_issue_api, graphql=clerk_graphql_api)
                snap = source.build_snapshot(now=now0)
                if source.last_fallback:
                    log(f"跨仓快照 GraphQL 失败回退 REST 全量"
                        f"（{source.last_fallback}），本轮 REST "
                        f"用量回旧口径、不卡单")
                n_open = sum(len((v or {}).get("open_prs") or [])
                             for v in snap.values())
                log(f"跨仓对账快照已建：{len(snap)} 仓开放 PR "
                    f"{n_open} 个")
                for repo_name, entry in snap.items():
                    for deg in (entry or {}).get("degraded") or []:
                        degraded.append(f"xrepos {repo_name}：{deg}")
                    if (entry or {}).get("error"):
                        degraded.append(
                            f"xrepos {repo_name}：{entry['error']}")
                return snap
            except Exception as e:
                log(f"跨仓对账快照构建失败（{type(e).__name__}: {e}），本轮跳过对账")
                degraded.append(f"xrepos 快照构建失败：{type(e).__name__}: {e}")
                return {}

        if args.event_name == "schedule":
            now0 = args.now if args.now is not None else int(time.time())
            payload = gs.build_schedule_payload(repo_full)
            payload["xrepo"] = _build_xrepo(now0)
        else:
            payload = gs.enrich_payload(payload, args.event_name, repo_full)
            degraded += [f"enrich_payload：{d}" for d in gs.degraded]
            if args.event_name in ("pull_request", "issues"):
                # 事件轮对账（ops#195）：对账不再只挂 schedule——
                # 定时任务延迟/丢失时事件轮是对账的第二条腿（plan
                # 侧按 ev["xrepo"] 在位与否决定是否顺带对账）。
                now0 = args.now if args.now is not None else int(time.time())
                payload["xrepo"] = _build_xrepo(now0)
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
    if ev.get("type") in ("schedule", "comment"):
        # ops#84 B：归档行 ref 也算已覆盖（任一状态含归档），
        # 归档目录与 board 同级；读不到即空集，不拖垮扫描。
        # 文员自动关单另需归档行 id 集与 done 行 id（板行证据）。
        arch_rows = load_board(os.path.join(repo_root, "board-archive"))
        ev["archived_refs"] = sorted({
            r["ref"] for r in arch_rows if r.get("ref")})
        ev["archived_ids"] = sorted({r["id"] for r in arch_rows})
        ev["archived_srcs"] = sorted({r["src"] for r in arch_rows
                                      if r.get("src")})
        ev["archived_done"] = {}
        for r in arch_rows:
            if (r.get("state") == "done" and r.get("ref")
                    and r.get("kind") not in ("review", "check")):
                ev["archived_done"][r["ref"]] = max(
                    ev["archived_done"].get(r["ref"], 0), r["id"])
    stamps_dir = args.stamps_dir
    if stamps_dir is None:
        stamps_dir = os.path.join(repo_root, "stamps")
    if os.path.isdir(stamps_dir):
        stamps = load_stamps(stamps_dir)
        stamps_src = stamps_dir
    else:
        # 戳已迁 stamps 孤儿分支（Q2）：工作区无 stamps/ 目录时直读分支。
        stamps, stamps_degraded = load_stamps_branch(repo_root)
        degraded += [f"戳源：{d}" for d in stamps_degraded]
        stamps_src = "stamps 分支（origin/stamps）"
    if stamps:
        log(f"戳已载入 {len(stamps)} 人（{stamps_src}）")
    if ev["type"] == "schedule" and ev.get("transfer_files") is None:
        # 无 gh 清单时回退读本地 transfer/（本地干跑／回放用；无 sha，
        # live 真删靠 --source gh 的清单或下方 tree sha）。
        tdir = os.path.join(repo_root, TRANSFER_DIR)
        ev["transfer_files"] = (
            [{"name": n} for n in sorted(os.listdir(tdir))
             if os.path.isfile(os.path.join(tdir, n))]
            if os.path.isdir(tdir) else [])
    log(f"事件 {ev['type']}（#{ev['number']}，key={ev['key']}），板行 {len(rows)} 行，模式 {mode}")
    actions = plan(ev, rows, now, seen, stamps)
    if degraded:
        log(f"降级披露：本轮 {len(degraded)} 项降级——" + "；".join(degraded))
    if mode == "dry-run":
        emit(actions, members=_members(rows, stamps))
        seen.add(ev["key"])  # 干跑不落盘；语义对齐 P0-6：处理成功后才记 seen
        return 0
    import iolive
    kept = emit(actions, return_kept=True, members=_members(rows, stamps))
    if mode == "shadow":
        result = apply_shadow(kept, repo_root, rows, now)
    else:  # live（已过 CLERK_LIVE_ENABLE 门禁；切换日动作，见 #212 回帖）
        import team_transport

        class _RestTransport:
            def put_contents(self, repo, path, content, message, sha=None):
                return team_transport.put_contents(repo, path, content, message, sha)

            def delete_contents(self, repo, path, message, sha=None):
                return team_transport.delete_contents(repo, path, message, sha)

            def get_contents(self, repo, path):
                """重读现行文件（iolive 冲突重试用）：Contents GET ->
                (status, text, sha)，非 200 或形状不对原样回状态码。"""
                import base64
                st, data = team_transport.call_api(
                    "GET", repo, f"contents/{path}")
                if st != 200 or not isinstance(data, dict):
                    return st, None, None
                try:
                    text = base64.b64decode(
                        data.get("content") or "").decode("utf-8")
                except Exception:
                    return st, None, None
                return 200, text, data.get("sha")

            # M1 issue 侧真投递：凭据与写板分开——写板走 TEAM_AUTH
            # （workflow 的 github.token，有 contents:write）；issue 侧走
            # CLERK_GH_TOKEN（全仓 Issues 读写、无 contents 权限，写板会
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

            def get_issue(self, repo, number):
                return self._issue_api("GET", repo, f"issues/{number}")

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
                if x.get("path", "").startswith(("board/", "transfer/"))}
        writer = iolive.BoardWriter(_RestTransport())
        writer.archived_ids = teamlib.archived_ids_in_dir(
            os.path.join(repo_root, "board-archive"))
        result = writer.apply(kept, rows, shas, now)
    log(f"{mode} 执行：written={result['written']} skipped_dup={result['skipped_dup']} "
        f"failed={result['failed']} "
        f"failed_detail={result.get('failed_detail')} "
        f"closed={result.get('closed')} commented={result.get('commented')} "
        f"comment_skipped={result.get('comment_skipped')} "
        f"patched={result.get('patched')} "
        f"patch_skipped={result.get('patch_skipped')} "
        f"deleted={result.get('deleted')}")
    if mode == "shadow" and not result["failed"]:
        seen.add(ev["key"])  # 写成功后才记 seen（P0-6），影子 seen 随影子板提交
        with open(os.path.join(repo_root, "board-shadow", ".seen.json"),
                  "w", encoding="utf-8") as f:
            json.dump(sorted(seen), f, ensure_ascii=False)
    emit_rest_counts(repo_root, ev["type"], mode, now)
    # 分级退出（B 方案）：个别行失败（已重试一次）只警告退出 0，
    # 靠下一轮幂等重规划自愈；全灭/系统性错误才判红退出 1。
    code = iolive.grade_round(result)
    if result["failed"]:
        if code:
            log(f"整轮判红：failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')}"
                f"（写尝试全部失败或系统性错误）")
        else:
            log(f"警告：{len(result['failed'])} 项写失败，整轮已完成、"
                f"按分级退出 0（失败行下一轮幂等重规划）："
                f"failed={result['failed']} "
                f"failed_detail={result.get('failed_detail')}")
    return code


if __name__ == "__main__":
    sys.exit(bai0())



