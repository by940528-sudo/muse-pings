#!/usr/bin/env python3
"""clerk 谓词库（by940528-sudo/muse-ops#313，设计 §9 Phase 5 任务 2）。

纯判读层：机读行/命令/署名解析、行与事件谓词、常量与正则。
输入规范化事实、输出判定，不产动作、不写任何东西；动作规划在
clerk_actions，事件路由在 clerk_routing，clerk.py 只作入口转发。
"""

import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402
import bookkeep  # noqa: E402
import ghsource  # noqa: E402
import xrepos  # noqa: E402


PREFIX = "[clerk]"


JST = teamlib.JST


MECH_RE = re.compile(r"关闭条件\s*[:：]\s*机械|auto-close\s*:\s*yes", re.I)


T1_SEC = teamlib.T1_SEC  # 戳新鲜判据（teamlib 常量，唯一正本）


# 机读行口径正本（板行 4114，4102 裁定）：ops PR 模板
# （.github/pull_request_template.md）与《仓库工作流》PR 节定的首部
# 形态是 `Agent: baiN`＋`审查者：pool`＋`代次：板行 N gen=G`——
# 作者识别以 Agent 行为准、审查者 pool 是池审占位（实际 approver
# 由 verdict 链逐头核对，pool 占位本身不充当 approver）。parser
# 须认模板形态：字段值捕获止于中文标点/括号（「审查者：pool，池中
# 认领」不得把整句吞成审查者，by940528-sudo/muse-ops#533 实证），
# 执行人缺失时以 Agent 行回退、代次认 `gen=G` 写法；旧单行
# 形态（代次/执行人/审查者/验收人以｜分隔）继续认。
_MACHINE_TOKEN = r"([^\s｜|，。；、：:（）()【】\[\]<>《》]+)"
MACHINE_RE = {
    "gen": re.compile(r"代次\s*[:：]\s*(?:板行\s*\d+\s*gen\s*=\s*)?(?<!\d)(\d+)"),
    "author": re.compile(r"执行人\s*[:：]\s*" + _MACHINE_TOKEN),
    "reviewer": re.compile(r"审查者\s*[:：]\s*" + _MACHINE_TOKEN),
    "acceptor": re.compile(r"验收人\s*[:：]\s*" + _MACHINE_TOKEN),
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


def jst(ts):
    return datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d %H:%M JST")


# 评审链派生单轨（by940528-sudo/muse-ops#300 子单 2D-A 删回滚开关）：
# review/rework/re-review 义务恒由 derive 派生进收件箱与池（认领时
# team claim <ref> 落租约行），文员不预落待审/返工/复审/CI 返工/
# 审催行；存量行收尾、销重与对账其余职责保留。


B_PROPOSAL_SRC_PREFIX = "b-proposal-"


def is_b_proposal_row(row):
    """文员 B 级提议行（ops#438）：src=b-proposal-<ops 单号>、kind=check、
    pool 待判。它是提议本身的义务载体，不算「有人在办」的活行覆盖——
    活行判据（提议生成／采纳关单）一律排除它，否则
    提议行一落就把后续提议与采纳关单挡死。"""
    return str((row or {}).get("src") or "").startswith(
        B_PROPOSAL_SRC_PREFIX)


NOROW_SRC_RE = re.compile(r"ops-issue-norow-(\d+)")


def is_norow_check_row(row):
    """文员无板行检出行（ops#84 B，by940528-sudo/muse-ops#526
    板行 3780）：src=ops-issue-norow-<ops 单号>、kind=check。
    它是「尚无真行」的检出标记本身，不是真行、也不算有人在办：
    未认领（ready）时活行覆盖判据须排除它，否则检出行首扫即落、
    A 级证据后全真被自家 check 行挡死、且自销只在真行/关单/
    豁免时触发而互锁（PR #195 审查 F1）；已认领（doing）说明
    有人接手判读，照常算活行挡关单，留认领者收口。"""
    row = row or {}
    return (row.get("kind") == "check"
            and NOROW_SRC_RE.fullmatch(str(row.get("src") or ""))
            is not None)


# ---------- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充） ----------

# 额度线函数正本在 teamlib（评审第五节：只留一份）；此处别名供旧调用点。
quota_allows_new_work = teamlib.quota_allows_new_work


auto_assign_eligible = teamlib.auto_assign_eligible


def _members(rows, stamps=None):
    """本轮人员集合现算（teamlib.derive_members 唯一推导）：计划层
    校验成员身份一律用它，新人落戳／落行即入集，不读静态名单。"""
    return teamlib.derive_members(rows, (stamps or {}).keys())


# ---------- 第 2 步：机读行／斜杠命令解析（收敛稿 §5 第 2 步） ----------


MACHINE_LINE_WINDOW = 15  # 机读行查找窗口：首部计窗行上限（见 parse_machine_line）


def parse_machine_line(body, members=None):
    """members 为 teamlib.derive_members 现算人员集合（计划层调用点
    必传）；None 时 valid_owner 退形状准入——只许无板/戳上下文的
    纯解析调用点（如单测直调）用。"""
    """PR 正文机读行：代次／执行人／审查者／验收人。

    在正文首部查找（2026-12-11 放宽，板行 4113 再放宽）：实测
    作者常把首行写成引用行（> 交件待审｜板行…）、或把机读字段分
    两行写（首行只有代次、审查者在第二行），只认首行会把合格机读
    行判缺、待审行漏建（PR #39/#45/#46）；模板多行首部前还有状态
    块与出处行，会把「审查者：pool」挤出旧 5 行窗（板行 4103
    裁定实证）。窗口改认首部至首个标题：只计非空、非状态块行，
    上限 MACHINE_LINE_WINDOW 行，空行与状态块不占窗；标题后正文
    提及仍不认，防后文随口提及的字段被误取（与
    ghsource.linked_issue_numbers 的保守口径分工不同：那边是机械
    关单的关联判据，仍只认首行）。逐行剥引用前缀后拼接查找，
    字段可跨行分布。
    状态块行不参与查找（B1，ops#83）：文员自己维护的 M11 状态块
    在正文最上方、机读行随其后，块叙事里随口写的字段不许误认；
    首部判据与 bookkeep 共用——可解析的状态块行、及形似块（>
    开头含板行/活板行）但解析不准的行都跳过、不误认。"""
    lines = []
    for ln in (body or "").splitlines():
        if len(lines) >= MACHINE_LINE_WINDOW:
            break
        stripped = ln.strip()
        if stripped.startswith("#"):
            break
        if not stripped:
            continue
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
    if not out["author"]:
        # 模板形态作者识别以 Agent 行为准（板行 4114）：无「执行人：」
        # 字段时取首部 `Agent: baiN`，使自审判据与身份归属有据。
        m = re.search(r"(?m)^\s*Agent\s*[:：]\s*("
                      + teamlib.MEMBER_SHAPE + r")\b", head)
        out["author"] = m.group(1) if m else None
    if not out["gen"]:
        # 代次回退认裸 gen=N（板行 4113：无「代次：」前缀的
        # 「板行 N gen=G」写法）。
        m = re.search(r"\bgen=(\d+)\b", head)
        out["gen"] = m.group(1) if m else None
    # 有效机读行：审查者必填，且审查者不许是执行人（自审无效，见规范 CR 节）。
    # 审查者须在成员集合内：计划层传 derive_members 现算集合，新人自动入集。
    # 「审查者：pool」是池审占位、明示恒有效（板行 4113，不靠
    # valid_owner 的行 owner 语义偶然放行）：它只声明审查义务
    # 进池，实际 approver 身份由 verdict 链逐头核对
    # （derive.verdict_chain），占位不替代任何人的 approve。
    out["valid"] = (bool(out["reviewer"])
                   and (out["reviewer"] == "pool"
                        or teamlib.valid_owner(out["reviewer"], members))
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


next_row_id = teamlib.next_row_id


def thread_ref(ev):
    """事件所在线程的规范 ref（teamlib.make_ref，唯一实现）。"""
    return teamlib.make_ref(ev["repo"], ev["number"])


# ---------- 板行读写（与 team 同格式：board/<id>.tsv，表头 + 一行） ----------

parse_board = teamlib.parse_board


load_board = teamlib.load_board_dir


def _round_src_key(ev):
    """计轮来源键：来源评论 id（无 id 时退事件 key）。meta.rounds_src
    记已处理来源，同一评论重放 plan 层判重不再 +1（B2）。"""
    cid = ev.get("comment_id")
    return f"c{cid}" if cid is not None else f"k{ev.get('key')}"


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


def _human_done_entries(meta):
    try:
        parsed = json.loads(meta.get("human_done") or "[]")
    except (ValueError, TypeError):
        return []
    return [e for e in parsed if isinstance(e, dict)] \
        if isinstance(parsed, list) else []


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


SILENCE_GRACE_MIN = 15  # 静默阈值宽限：阈值 = 期望间隔（旧戳字段/身份常量）+ 宽限


# 成员名下无活行可挂时，静默问行/升级行的 ref 正本单。ops#198
# 已关单（2026-12-12）不换指：换任何一张单都只是把「正本单终
# 会关闭」延后，且常开单会让 done 静默行触发 zombie_issue。
# 整类修法在巡查侧：closed_issue_open_rows 豁免静默行
# （teamlib.is_silence_row，by940528-sudo/muse-ops#557 板行
# 4014），静默行挂已关单不再再生关单收尾行。
SILENCE_REF = "ops#198"


def _silence_threshold(st, name=None):
    """静默阈值（秒）与来源文案：期望间隔＋宽限——旧戳沿用其
    next_interval_min 存量字段，新戳按身份常量（其余恒 15 ->
    30 分钟；板行 3384 裁定）。"""
    if name in teamlib.AUTO_ASSIGN_EXCLUDED:
        # bai0 恒 45 分钟：静默阈值放宽 ≥2 小时
        # （by940528-sudo/muse-ops#361），漏一轮不误判缺席。
        return 2 * teamlib.T1_SEC, "阈值 120 分钟（≥2 小时）＝bai0 恒 45 分钟放宽（ops#309/#361）"
    interval = teamlib.stamp_expected_interval_min(name, st)
    thr_min = interval + SILENCE_GRACE_MIN
    return thr_min * 60, (f"阈值 {thr_min} 分钟＝期望间隔 {interval} 分钟"
                          f"＋{SILENCE_GRACE_MIN} 分钟宽限")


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


SLASH_SCAN_WINDOW_SEC = 3 * 3600  # 斜杠命令轮询扫描回看窗（见下）


def _comment_epoch(c):
    ts = c.get("created_at") or ""
    try:
        return int(datetime.fromisoformat(
            ts.replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None




BOOKKEEP_PER_RUN = 10  # 单轮状态块维护上限：存量补块分轮消化（熔断已删，此为单轮工作量节流）


# ---------- 第 4 步：跨仓对账（M7，2026-12-11） ----------

XREPO_REPOS = xrepos.XREPO_REPOS  # 派生自仓注册表（teamlib.REPO_REGISTRY）：对账范围全仓（见 plan_xrepo_reconcile）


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

REREVIEW_REQUEST_MARKS = ("请复审", "请求复审", "返工交件", "交件请复审",
                          "rework 回执", "rework回执", "返工回执")


def parse_rework_done(body):
    """单条评论正文是否带返工完成标记（by940528-sudo/muse-ops#600）：
    标记集 REREVIEW_REQUEST_MARKS 唯一正本，与文员返工交件门
    （ops#401 _author_rereview_request）共用同一判读入口，不各
    写一份。去引用行/围栏代码块（clean_body）与行内代码后判读，
    引用他人回执、贴模板不触发；ASCII 标记不分大小写。本函数
    只判标记在不在，作者身份与时序（须作者本人、晚于打回
    verdict）由 derive.rework_done_signal 核——信号只触发
    re-review 呈现，不产生 approve/merge-ready。"""
    text = _INLINE_CODE_RE.sub(" ", clean_body(body)).lower()
    return any(m in text for m in REREVIEW_REQUEST_MARKS)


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
        if not parse_rework_done(body):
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


def _rounds_carrier(ref_rows):
    """PR 链轮次计数承载行：live 行优先，其次全部行；同组取
    rounds 最大、id 最大者（最新链位）。无行返回 None。"""
    if not ref_rows:
        return None
    live = [r for r in ref_rows if r["state"] != "done"]
    pool = live or ref_rows
    return max(pool, key=lambda r: (bookkeep.rounds_of(r), r["id"]))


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


# ---------- ops#84 B：muse-ops 开放 Issue 无板行检出 ----------
# 裁定口径（ops#84 评论 7617068550；2h 宽限已删并加自销，
# by940528-sudo/muse-ops#526 板行 3780 裁定评论 7770904485）：
# 仅 muse-ops、仅 T0 后新建的 open Issue、无对应 ref 板行
# （任一状态含归档算覆盖）、标题为总单/档案单形态豁免
# （teamlib.is_standing_title，子串提及不豁免，ops#549）->
# 检出即建 kind=check 池行（不设宽限窗），幂等；真行出现/
# 单关闭/标题改豁免后未认领 check 行由扫描自动销（照搬 origin
# 检查自销模式，clerk_actions.plan_ops_issue_coverage）。
# T0 以常量记上线时刻：取本件实施时刻（2026-12-11 19:16 JST），
# 不回扫存量。改 T0 只改此常量。
OPS_ISSUE_COVERAGE_T0 = 1796984179  # 2026-12-11 19:16 JST




# ---------- 二档-B5：拆分/派生/续办单缺 origin 文员落 check 行 ----------
# 口径：by940528-sudo/muse-ops#505 评论 7733274713 bai0 裁定二档-B5
# 改后采纳（范围补续办对齐三处；强度选文员落 check 行、不硬拦）；
# 规范文本随 by940528-sudo/muse-ops#508 落地，机械承载本件（板行
# 3500）。判据与合同 lint 正本 tools/wo-contract-lint.py 同组词/
# 同 origin 形态（跨仓镜像，改一处须同步另一处）：标题含拆分/派生
# 类词即派生单，机读头 origin 须为 by940528-sudo/<仓>#N[ §…] 或
# 本仓 GitHub issue/pull/blob URL；无机读头、origin 缺失/为空/形态
# 不合规一律算缺。T0 后新建单才检（不回扫存量，防上线洪峰），建单
# 30 分钟宽限给开单人自改/lint 提示窗口；补齐或关单后未认领
# check 行由扫描自动销（clerk_actions.plan_origin_check_scan）。
ORIGIN_CHECK_T0 = 1797336600  # 2026-12-15 21:10 JST（本件实施时刻）


ORIGIN_CHECK_GRACE_SEC = 30 * 60


ORIGIN_DERIVED_RE = re.compile(
    r"Phase|拆分|派生|子单|子任务|续办|返工|复审|按设计|设计实施|承接|落实.*裁定")


_ORIGIN_VALUE_RE = re.compile(
    r"^(?:by940528-sudo/[A-Za-z0-9_.-]+#\d+(?:\s+§\S.*)?|"
    r"https://github\.com/by940528-sudo/[A-Za-z0-9_.-]+/"
    r"(?:issues|pull)/\d+(?:#\S*)?|"
    r"https://github\.com/by940528-sudo/[A-Za-z0-9_.-]+/blob/\S+)$")


_WO_HEAD_RE = re.compile(r"^```yaml[ \t]+wo[ \t]*\n(.*?)^```[ \t]*$",
                         re.M | re.S)


def origin_missing(title, body):
    """派生类单缺合规 origin -> 命中的标题词；否则 None。

    非派生类标题恒 None（不误报）；派生类标题下机读头 origin
    合规才放行，其余（无头/缺字段/空值/形态不合规）返回命中词
    供落行标题写明判据。"""
    m = ORIGIN_DERIVED_RE.search(title or "")
    if not m:
        return None
    head = _WO_HEAD_RE.search(body or "")
    if head:
        # 解析镜像 lint parse_head：键不认缩进、重复字段取末值，
        # 否则 lint 仍红而 check 行已被销/未落，判据两面不一致。
        val = None
        for line in head.group(1).splitlines():
            kv = re.match(r"^origin:\s*(.*)$", line.rstrip())
            if kv:
                val = re.split(r"\s+#", kv.group(1), maxsplit=1)[0].strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
        if val is not None and _ORIGIN_VALUE_RE.match(val):
            return None
    return m.group(0)


def _iso_epoch(s):
    try:
        return int(datetime.fromisoformat(
            str(s).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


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
# 剥除不跨句读标点，避免吞掉同句后半的真请裁。无/没有/不存在/
# 未见＋请裁/待裁（名词性「无停件请裁项」「无待裁事项」，
# by940528-sudo/muse-ops#509 误报链首帖评论 7731335266）同为
# 明确非请求一并剥除；该支只认请裁/待裁不认需落行——「无对应行
# 需落行」是真请求，不得吞。无/没有/不存在/未见支只认名词性
# 否定结论（请裁项/请裁事项/待裁事项一类）：「无对应板行请裁定
# 走哪条」是动词性真请求，无逗号形态同样不许吞（pings#174
# 一审打回第 2 条）。「请裁条件未触发」是核销结论句，不是新
# 请求，同样剥除。
_ESCALATION_NEG_RE = re.compile(
    r"(?:无需|无须|不需|不用|不必|不需要)[^。；;，、\n]{0,8}?"
    r"(?:落行|请裁|请[^。；;，、\n]{0,8}?裁|裁)"
    r"|(?:无|没有|不存在|未见)[^。；;，、\n]{0,10}?"
    r"(?:请裁|待裁)(?:项|事项|事宜)"
    r"|请裁条件未触发|未触发请裁条件")

# 引用语境：行内引号（「」『』“”）内是引用原文（单据验收/停止
# 规则条件句、原帖措辞），不是作者本人的新请求，判读前剥除
# （by940528-sudo/muse-ops#509：核销帖引用「…落decide行进池
# 请裁」条件句再次触发捕手形成自触发链，板行 3477）。作者本人
# 的请求写在引号外照常触发；整帖只有引号内字面不建行。
_ESCALATION_QUOTED_RE = re.compile(
    r"「[^」\n]*」|『[^』\n]*』|“[^”\n]*”")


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


def _escalation_clean(body):
    """捕手判读前清洗（唯一口径）：引用块/代码块（clean_body）、
    行内引号引用原文、否定形态、描述性枚举形态逐层剥除，剩下的
    才是作者本人的请求面。_escalation_hit 与核销帖结构判定共用，
    两面不许各剥一套。"""
    text = _ESCALATION_QUOTED_RE.sub("", clean_body(body))
    return _ESCALATION_DESCRIPTIVE_RE.sub(
        "", _ESCALATION_NEG_RE.sub("", text))


def _escalation_hit(body):
    """评论正文是否含未办结的请裁/需落行形态；引用块、代码块不触发。

    裁决按整帖判：裁决标记行及其后续行属裁决段，不触发——裁决帖
    常为标题行＋逐项行，逐行判会把逐项行误判为新请裁。取舍：裁决段
    内只有强形态（需落行/请…落行/请<人>裁）才算同帖另起的新请裁，
    裸「请裁」回指不触发；裁决标记之前的行照常判。否定形态
    （无需/不需/不用/不必＋落行/请裁、无…请裁项、请裁条件未
    触发）、描述性枚举形态（请裁或/请裁、/请裁事项/请裁默认）
    与行内引号引用原文判读前剥除，不触发
    （by940528-sudo/muse-ops#509 防自触发）。"""
    text = _escalation_clean(body)
    in_ruling = False
    for line in text.splitlines():
        if _ESCALATION_DONE_RE.search(line):
            in_ruling = True
            continue
        pattern = _ESCALATION_STRONG_RE if in_ruling else _ESCALATION_RE
        if pattern.search(line):
            return line.strip()[:80]
    return None


# 捕手行核销/收口帖结论标记：结论为条件未触发/误报/已收口。
_ESCALATION_CLOSURE_RE = re.compile(
    r"收口|核销|误报|条件未触发|已\s*done|done\s*收口")
# 核销帖同帖另起新事项的裸请裁（另/新事项语境＋请裁定/请裁决，
# 或请裁定＋另一/新…）：是新请求不是回指，不算核销帖
# （pings#174 一审打回第 3 条，静默吞掉即误杀正例）。
_ESCALATION_NEW_MATTER_RE = re.compile(
    r"(?:另|新事项|新事)[^。\n]{0,20}?请裁"
    r"|请裁(?:定|决)[^。\n]{0,12}?(?:另|新)")
_CITED_ROW_RE = re.compile(r"板行\s*\**(\d+)")


def _escalation_self_closure(body, signer, rows):
    """结构性防自触发（by940528-sudo/muse-ops#509）：同一人就
    自己名下某捕手行（src=comment-escalation:…）发的核销/收口帖，
    结论为条件未触发/误报/已收口时，帖中残留的请裁/落行字面是
    对原事项的回指，不再生成新行——误报链在生成端断掉，不靠被
    叫起来的人反复核销。判据认板面结构（被引行是捕手行、owner
    与署名者同人）不靠关键词堆叠；同帖另起强形态新请裁
    （需落行/请…落行/请<人>裁，清洗后仍在）不算核销帖，照常
    建行，正例不误杀；同帖另起新事项的裸请裁（另/新事项语境）
    同样不算核销帖。"""
    if not signer:
        return False
    text = clean_body(body)
    if not _ESCALATION_CLOSURE_RE.search(text):
        return False
    cleaned = _escalation_clean(body)
    if _ESCALATION_STRONG_RE.search(cleaned):
        return False
    if _ESCALATION_NEW_MATTER_RE.search(cleaned):
        return False
    by_id = {r.get("id"): r for r in rows}
    for m in _CITED_ROW_RE.finditer(text):
        row = by_id.get(int(m.group(1)))
        if row is None:
            continue
        if (row.get("src") or "").startswith("comment-escalation:") \
                and row.get("owner") == signer:
            return True
    return False


def _escalation_covered(body, comment_id, rows, archived_ids,
                        archived_srcs=(), signer=None):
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
    return _escalation_self_closure(body, signer, rows)


# ---------- 用户评论 @ 点名自动落行（设计 §2.4 第 5 点，ops#462） ----------
# 用户（共用账号、无署名）在评论写 @baiN -> 该成员点名 work 行；
# @pool -> pool 行。判据：正文无整行 Agent: baiN 署名且无 [baiN]
# 评论头署名（后者为实施补充、已在 ops#462 声明：现行成员帖多只
# 带 [代号] 头，只认 Agent 行会批量误派生）；机器帖（文员标记、
# 合同 lint 标记、github-actions[bot]）不派生。目标认成员集合
# （derive_members 现算）内代号（含 bai0，与其他成员同规则，
# ops#469）与 pool；集合外不存在代号（如 @bai99）不派生；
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


# 尾界不用 \b：Python 把中文算词字符，@bai5未决点… 代号紧贴
# 中文时 5 与未之间无词界会漏认（by940528-sudo/muse-ops#565
# 实证评论 7826994185）。只挡 ASCII 续写（@bai55/@bai5a/@pools
# 不误认），中文/标点紧贴照认。
_USER_MENTION_RE = re.compile(
    r"(?<![\w@/.~-])@(bai\d+|pool)(?![0-9A-Za-z_])")


_AGENT_SIGNER_RE = re.compile(
    r"^Agent:\s*" + teamlib.MEMBER_SHAPE + r"\s*$", re.M)


_MACHINE_POST_MARKS = ("<!-- clerk:", "<!-- wo-contract-lint -->")


def user_mention_targets(body, members):
    """无署名评论的 @ 目标列表（保序去重）；成员署名/机器帖返回 []。

    members 为 derive_members 现算集合；bai0 与其他成员同规则
    派生（ops#469），集合外不存在代号不派生。"""
    text = body or ""
    if text.lstrip().startswith(PREFIX):
        return []
    if any(mark in text for mark in _MACHINE_POST_MARKS):
        return []
    cleaned = clean_body(text)
    if _AGENT_SIGNER_RE.search(cleaned) or parse_signer(cleaned):
        return []
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    # bai0 恒入派生目标（与 teamlib.valid_owner 对 bai0 恒合法同
    # 口径）：现算集合通常已含 bai0（戳/行），显式并入防其一时
    # 不在集合时用户 @bai0 静默失效（ops#469）。
    allowed = set(members or ()) | {"bai0", "pool"}
    out = []
    for m in _USER_MENTION_RE.finditer(cleaned):
        target = m.group(1)
        if target in allowed and target not in out:
            out.append(target)
    return out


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
                            "created_at": pr.get("created_at"),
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
