#!/usr/bin/env python3
"""facts — 事实层（ops#610 R2）：板面/world/GitHub 事实的唯一读法与形状。

分层（docs/工具重构-分层与判据单点清单.md）：传输(0) -> 事实(1) ->
判据(2) -> 呈现(3) -> 命令(4)，下层不依赖上层。本模块只装事实
解析与形状定义：板行/meta/戳/ref 解析与序列化、仓注册表、成员与
身份识别、首部声明解析、新鲜度三元组与快照标识形状、git fetch
显式 refspec、板面只读快照读法（read_board_state）。判据（义务/
租约/配额/评审适格等）在 teamlib/derive，呈现与判据共用本层形状，
不各写一份解析。事实层模块（worldio/ghread/boardsnap/boardhist/
clerk/ghsource/clerk/bookkeep/clerk/xrepos）只依赖本层与传输层，
不再上行 import teamlib。

板行列：id owner state blocked_by lease_until gen ref title updated
kind src due holder meta branch next wo（旧行缺列视为空）。
ref 统一为 <仓短名>#<号>，存量旧式读入时规范化。
"""
import calendar
import os
import re
import subprocess
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, unquote

JST = timezone(timedelta(hours=9))

# 静态名单只作 presence 展示基线，不作任何身份门或成员回退：
# 人员集合的正本是 derive_members 现算（戳持有者 ∪ 板行 owner），
# 代号合法性看 MEMBER_SHAPE 形状——新人形状合法即准入，不靠往本
# 名单里补名（2026-12-11 用户裁定改推导；ops#193 定形状准入）。
MEMBERS = ("bai0", "bai1", "bai2", "bai3", "bai4", "bai5", "bai6",
           "bai7", "bai8", "bai9")  # 基线停更不挡人：bai10 起靠戳现算入集

VALID_OWNERS = MEMBERS + ("pool",)

# 代号形状唯一口径：署名/成员识别一律「bai+数字」，不写死编号段，
# 新人自动可认（team CLI 署名识别、clerk 署名正则同此口径，引用本常量，
# 不许各处再写一份编号段）。
MEMBER_SHAPE = r"bai\d+"

ACCOUNT_LOGIN = "by940528-sudo"  # 全队共用的 GitHub 登录名（不是成员代号）

# 身份识别唯一正本（by940528-sudo/muse-ops#500 裁定四）：全队
# 共用 GitHub 账号，login 分不出成员，禁止回退 login 冒充身份。
# 识别顺序：首 [baiX] 署名 -> Agent: baiN 机读行 -> 明示板行号
# 反查板行 owner -> 未知（空值）。worldio/ghread/team 共用。
_AUTHOR_PREFIX_RE = re.compile(r"^\[\s*(" + MEMBER_SHAPE + r")\b")

_AGENT_LINE_RE = re.compile(
    r"^Agent:[ \t]*(" + MEMBER_SHAPE + r")[ \t]*$", re.M)

_BOARD_ROW_RE = re.compile(r"板行\s*#?(\d+)")

def author_prefix(text):
    """文本首 [baiX] 署名前缀 -> 代号；认不出 None。"""
    m = _AUTHOR_PREFIX_RE.match(text or "")
    return m.group(1) if m else None

def agent_line(text):
    """文本内 Agent: baiN 机读行 -> 代号；无 None。"""
    m = _AGENT_LINE_RE.search(text or "")
    return m.group(1) if m else None

def identity_clues(text):
    """署名线索 -> (by, board_row)：by 认首署名/Agent 行，
    board_row 为文本明示的第一个板行号（by 已认出时仍带回
    供核对，调用方按顺序取舍）。"""
    by = author_prefix(text) or agent_line(text) or ""
    m = _BOARD_ROW_RE.search(text or "")
    return by, (int(m.group(1)) if m else None)

def resolve_identity(text, board_rows=None):
    """按裁定顺序识别作者/审查者代号；认不出返回空（未知，
    不回退共享 login）。board_rows 为板行 dict 列表，板行号
    反查 owner 以活板为准（owner 非代号形状不认）。"""
    by, row_id = identity_clues(text)
    if by:
        return by
    if row_id is not None:
        for r in board_rows or []:
            if r.get("id") == row_id:
                owner = r.get("owner") or ""
                return owner if re.fullmatch(MEMBER_SHAPE, owner) else ""
    return ""

def author_identity(title, body=""):
    """PR/issue 作者代号：标题首署名 -> 正文 Agent 行 -> 未知
    空值（不回退 login，by940528-sudo/muse-ops#500 裁定四）。"""
    return author_prefix(title) or agent_line(body) or ""

def member_sort_key(name):
    """代号排序唯一口径：按编号数值排，不按字典序——bai10/bai11
    字典序会排到 bai2 前（2026-12-13 用户指出白十一隐患）。
    非代号（pool 等）排在代号之后、彼此按字典序。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    return (0, int(m.group(1)), "") if m else (1, 0, name or "")

_CN_DIGITS = "零一二三四五六七八九"

def _cn_number(n):
    """非负整数转中文数字：11->十一、20->二十、21->二十一、101->一百零一。
    只供代号中文名生成，不作解析口径。"""
    if n < 10:
        return _CN_DIGITS[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return ("" if tens == 1 else _CN_DIGITS[tens]) + "十" + \
            (_CN_DIGITS[ones] if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        head = _CN_DIGITS[hundreds] + "百"
        if rest == 0:
            return head
        if rest < 10:
            return head + "零" + _CN_DIGITS[rest]
        return head + _cn_number(rest)
    return str(n)  # 千以上不造中文名，调用方回退代号本身

def member_chinese_name(name):
    """baiN -> 白<中文数字>（bai8->白八、bai10->白十、bai11->白十一）。
    中文名不是单字：模板/IDENTITY name 不许按两字截断或单字替换。
    非代号原样返回。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    if not m or int(m.group(1)) >= 1000:
        return name
    return "白" + _cn_number(int(m.group(1)))

BOARD_HDR = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle"
             "\tupdated\tkind\tsrc\tdue\tholder\tmeta\tbranch\tnext\two")

ROW_KINDS = ("work", "review", "ask", "veto", "silence", "check", "decide")

def fetch_refspec(branch):
    """把远端分支拉到 refs/remotes/origin/<branch> 的显式 refspec。

    读 origin/<branch> 前的 fetch 必须带它，不许只写 `git fetch origin`
    或 `git fetch origin <branch>`：单分支克隆（--single-branch 或接入时
    手工窄克隆）的 remote.origin.fetch 只有 main 一条，裸 fetch 返回 0
    却不更新 origin/stamps 之类引用，本地视图冻结在克隆时刻且不报错
    ——2026-12-13 bai8 实测：origin/stamps 冻在接入首戳 18 小时，
    round_gap 每轮按冻结点累计、brief_ver 恒为旧版致 brief_gap: partial
    永不清除，全队戳龄判读同受影响。显式 refspec 与克隆配置无关，
    任何克隆形态都真更新。"""
    return f"+refs/heads/{branch}:refs/remotes/origin/{branch}"

def fetch_args(*branches):
    """git fetch 参数表：fetch -q origin <每分支显式 refspec>。"""
    return ["fetch", "-q", "origin"] + [fetch_refspec(b) for b in branches]

def refspec_covers(refspecs, branch):
    """remote.origin.fetch 配置是否覆盖 branch（doctor fetch 环判据）。

    显式 fetch_args 与克隆配置无关、恒真更新；但裸 `git fetch` 与
    人工核查走配置 refspec，单分支克隆只配 main 时 stamps 视图
    静默冻结（fetch_refspec 注释实证）。配置覆盖 stamps 才算装对：
    通配 refs/heads/* 或精确 refs/heads/<branch> 均可，前导 + 可有可无。
    """
    for spec in refspecs or ():
        src = str(spec).strip().lstrip("+").split(":", 1)[0]
        if src in ("refs/heads/*", f"refs/heads/{branch}"):
            return True
    return False

def clean_field(s):
    """写入边界清洗：列值不许含制表符与换行（会拆坏 TSV 列）。"""
    return re.sub(r"[\t\r\n]+", " ", str(s or "")).strip()

def parse_meta(s):
    """meta 列 'k=v;k=v'（值百分号编码）-> dict。坏对跳过。"""
    out = {}
    for part in (s or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            out[k] = unquote(v.strip())
    return out

def fmt_meta(d):
    """dict -> meta 列文本（键字典序，确定性；空 dict -> 空串）。"""
    if not d:
        return ""
    return ";".join(f"{k}={quote(str(d[k]), safe='')}"
                    for k in sorted(d) if d[k] not in (None, ""))

def _int_or(s, default=0):
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return default

def _parse_row_parts(p):
    """一行 TSV 的字段列表 -> Row dict；字段数不对或 id 非法返回 None。"""
    if len(p) < 9:
        p = list(p) + [""] * (9 - len(p))
    rid = _int_or(p[0], None)
    if rid is None:
        return None
    blocked = []
    for tok in p[3].split(","):
        tok = tok.strip()
        if tok:
            blocked.append(int(tok) if tok.isdigit() else tok)
    ext = list(p[9:17]) + [""] * (17 - len(p))
    return {
        "id": rid, "owner": p[1], "state": p[2], "blocked_by": blocked,
        "lease_until": _int_or(p[4]), "gen": _int_or(p[5], 1),
        "ref": normalize_ref(p[6]), "title": p[7],
        "updated": _int_or(p[8]),
        # kind 非法值归一为空（ops#93 施工前声明）：全板读路径不因一行
        # 坏 kind 让整行消失；状态机只认合法 kind，下次写入自愈。
        "kind": ext[0] if ext[0] in ROW_KINDS else "",
        "src": ext[1], "due": _int_or(ext[2]), "holder": ext[3],
        "meta": ext[4],
        # ops#261 Phase 0 三列：旧行缺列视空（ext 补齐），新行写全
        "branch": ext[5], "next": ext[6], "wo": ext[7],
    }

def parse_board_checked(text):
    """板文件文本 -> (rows, bad_lines)。表头与空行跳过；解析不了的非空行
    进 bad_lines（调用方决定呈现方式），不许让一行坏数据炸掉全板。"""
    rows, bad = [], []
    for line in (text or "").splitlines():
        if not line.strip() or line.startswith("id\t") or line.startswith("#"):
            continue
        r = _parse_row_parts(line.split("\t"))
        if r is None:
            bad.append(line)
        else:
            rows.append(r)
    return rows, bad

def parse_board(text):
    return parse_board_checked(text)[0]

def load_board_dir(board_dir):
    """clerk 侧读板：目录内 *.tsv 全部解析，按 id 数值排序返回。"""
    import os
    rows = []
    if board_dir and os.path.isdir(board_dir):
        for name in sorted(os.listdir(board_dir)):
            if not name.endswith(".tsv"):
                continue
            with open(os.path.join(board_dir, name), encoding="utf-8") as f:
                rows.extend(parse_board(f.read()))
    rows.sort(key=lambda r: r["id"])
    return rows

def row_line(r):
    return "\t".join([
        str(r["id"]), r["owner"], r["state"],
        ",".join(str(x) for x in r["blocked_by"]),
        str(r["lease_until"]) if r["lease_until"] else "",
        str(r["gen"]), r["ref"], r["title"], str(r["updated"]),
        r.get("kind", ""), r.get("src", ""),
        str(r["due"]) if r.get("due") else "",
        r.get("holder", ""), r.get("meta", ""),
        # .get 兜底：clerk 等旧构造点没带三列键时视空，不炸写路
        r.get("branch", ""), r.get("next", ""), r.get("wo", ""),
    ])

def dump_row(r):
    return BOARD_HDR + "\n" + row_line(r) + "\n"

def next_row_id(rows, archived_ids=()):
    """新行 id：活板与归档取最大 +1，归档过的 id 永不复用。"""
    ids = [r["id"] for r in rows] + [int(x) for x in archived_ids or ()]
    return max(ids, default=0) + 1

def archived_ids_in_dir(archive_dir):
    """board-archive/ 目录内 <id>.tsv 文件名 -> id 集合（不读内容）。"""
    import os
    out = set()
    if archive_dir and os.path.isdir(archive_dir):
        for name in os.listdir(archive_dir):
            if name.endswith(".tsv") and name[:-4].isdigit():
                out.add(int(name[:-4]))
    return out

REPO_REGISTRY = (
    ("muse-ops", "ops", "main"),
    ("muse-trpg", "trpg", "dev"),
    ("muse-btc", "btc", "dev"),
    ("muse-exp", "exp", "main"),
    ("muse-math", "math", "main"),
    ("muse-pings", "pings", "main"),
)

REPO_NAMES = tuple(name for name, _short, _base in REPO_REGISTRY)

REPO_SHORT = {name: short for name, short, _base in REPO_REGISTRY}

REPO_FULL = {short: name for name, short, _base in REPO_REGISTRY}

REPO_BASE = {name: base for name, _short, base in REPO_REGISTRY}

def repo_token_map():
    """仓 token（全名/短名/旧别名，小写）-> 短名映射副本，
    供标题引用识别等判据拼正则（注册表派生，单点）。"""
    return dict(_REPO_TOKEN)


def repo_ref_alt():
    """仓全名正则交替串（长名优先），供引用识别正则拼装。"""
    return "|".join(re.escape(n) for n in
                    sorted(REPO_NAMES, key=len, reverse=True))

_LEGACY_PREFIX = {**{k.lower(): v for k, v in REPO_SHORT.items()},
                  **{short.lower(): short for short in REPO_FULL}}

# 旧仓名别名（板行 2671 同类）：游戏仓旧名 TRPG-muse 与注册表
# muse-trpg 同仓，板上存量行两种 ref 写法并存（trpg#N 与
# TRPG-muse#N）；不认别名时 make_ref/normalize_ref 异判，文员
# 对账认不出同 PR 覆盖行（重复建行/误判取代）。别名只进 ref
# 判读，不进注册表（对账范围仍以注册表为准）。
_REPO_ALIAS = {"trpg-muse": "trpg"}

_REPO_TOKEN = {**{name.lower(): short for name, short, _b in REPO_REGISTRY},
               **{short.lower(): short for _n, short, _b in REPO_REGISTRY},
               **_REPO_ALIAS}

_CANON_RE = re.compile(r"^(?:([^/\s]+)/)?([A-Za-z0-9_-]+)#(\d+)$")

_LEGACY_RE = re.compile(r"^(?:([A-Za-z0-9_-]+)-)?(pr|issue)-(\d+)$")

def make_ref(repo, number):
    """仓（全名或短名）+ 号 -> 规范 ref，如 make_ref('muse-ops', 27)='ops#27'。"""
    short = _REPO_TOKEN.get(str(repo).lower(), repo)
    return f"{short}#{int(number)}"

def parse_ref(ref):
    """ref -> (仓短名, 号)；认不出返回 None。短名（btc#2）、仓全名
    （muse-btc#2）与 owner/repo#N 全称（by940528-sudo/muse-btc#2）
    都认，统一规范化为短名（ops#286 板行 1807 裁定四）；注册表外
    仓名/owner 仍认不出（gh_unknown 如实披露，不猜）。旧式在读入时
    规范化：pr-N / issue-N（无前缀）按 trpg；<仓名>-pr-N 按该仓。"""
    s = (ref or "").strip()
    m = _CANON_RE.match(s)
    if m:
        owner, token, num = m.group(1), m.group(2), m.group(3)
        if owner and owner.lower() != ACCOUNT_LOGIN.lower():
            return None
        short = _REPO_TOKEN.get(token.lower())
        return (short, int(num)) if short else None
    m = _LEGACY_RE.match(s)
    if m:
        short = _LEGACY_PREFIX.get((m.group(1) or "").lower(), "trpg")
        return short, int(m.group(3))
    return None

def normalize_ref(ref):
    """规范化 ref；认不出的原样返回（匹配时按全等比对）。"""
    pr = parse_ref(ref)
    if pr is None:
        return ref or ""
    return f"{pr[0]}#{pr[1]}"

# ---------- 首部锚定「单：」声明（唯一实现，ops#574 板行 4175 裁定） ----------
# PR↔单显式关联的第二方言：正文前 4 行非空行内、行首或 ｜/| 字段
# 锚定的「单：」声明。derive.pr_linked_issues（待关/B 级提议）、
# clerk ghsource.linked_issue_numbers（机械关单同仓口径）、
# clerk_actions 轮次账落点、bookkeep 首部区判据共用本节，不许各写
# 一份正则分叉（EXP-0012 同一事实单点）。标题尾全称、正文深处提及、
# 「清单：」子串、状态块（> 行）内文字一律不认——文本关联已删
# （ops#305），扩认的只是锚定声明，不是顺带提及。
HEAD_DECL_LINES = 4  # 首部区：前 4 行非空行（机读行/状态块/声明所在）

_HEAD_SINGLE_RE = re.compile(
    r"(?:^|[｜|])\s*单\s*[:：]\s*"
    r"(?:(?P<repo>[\w.-]+(?:/[\w.-]+)?)#|#)?(?P<num>\d+)\b")

def repo_full_name(token):
    """仓全名/短名/旧别名 -> 仓全名（muse-ops）；注册表外返回 None。"""
    short = _REPO_TOKEN.get(str(token or "").lower())
    return REPO_FULL[short] if short else None

def head_decl_lines(body, limit=HEAD_DECL_LINES):
    """正文首部区非空行 -> [(原行号, 行文本)]，至多 limit 行。"""
    out = []
    for i, line in enumerate((body or "").splitlines()):
        if line.strip():
            out.append((i, line.strip()))
            if len(out) >= limit:
                break
    return out

def parse_head_single_declaration(body):
    """首部锚定「单：」声明 -> (repo_full_or_None, 号) 或 None。

    形态：单：owner/repo#N（owner 大小写不敏感等于 ACCOUNT_LOGIN
    且 repo 全名/短名/旧别名命中注册表才认，归一为规范
    ACCOUNT_LOGIN/仓全名；owner 不符或仓未注册不认）／
    单：<仓全名或短名>#N（同注册表归一，注册表外仓名不认、
    继续找下一行）／单：#N／单：N（repo=None，同仓写法由
    调用方按 PR 所在仓补）。
    尾随括注（如「（板行 4144，…）」）不影响认读；只取首个声明；
    状态块行（> 开头）整行跳过。"""
    for _i, line in head_decl_lines(body):
        if line.startswith(">"):
            continue
        m = _HEAD_SINGLE_RE.search(line)
        if not m:
            continue
        repo, num = m.group("repo"), int(m.group("num"))
        if not repo:
            return None, num
        if "/" in repo:
            owner, _, token = repo.partition("/")
            if owner.lower() != ACCOUNT_LOGIN.lower():
                continue  # owner 不符：不认，防账/关联被劫持到外仓
            full = repo_full_name(token)
            if full:
                return f"{ACCOUNT_LOGIN}/{full}", num
            continue  # 仓未注册：与裸 token 注册表外同口径不认
        full = repo_full_name(repo)
        if full:
            return f"{ACCOUNT_LOGIN}/{full}", num
        # 注册表外仓名：不是可认声明，继续扫首部其余行
    return None

_STAMP_KEYS = ("used_pct", "quota_rem", "reset_at",
               "team_ver", "brief_ver", "brief_gap", "round_gap",
               "next_interval_min",
               # 门铃心跳能力位（设计 §4.1，by940528-sudo/muse-ops#307）：
               # board_read full|text-only、shell ok|blocked、
               # brief_ver_verified 版号或 none、quota ok|unknown。
               "board_read", "shell", "brief_ver_verified", "quota",
               "doorbell_ver",
               # REST 打点增量（by940528-sudo/muse-ops#437 行 A）：
               # rest_delta 自上次落戳各分桶增量、rest_used/rest_rem
               # 最近响应头 x-ratelimit-used/remaining。旧戳无此三行
               # ＝未报（读侧 None/{}），与新戳零增量 none 区分。
               "rest_delta", "rest_used", "rest_rem")

def _stamp_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None

def parse_stamp(text):
    """stamps/<代号>.txt -> dict 或 None（首行 epoch 非法即 None）。

    返回 {epoch, used_pct, quota_rem, reset_at, team_ver, brief_ver,
    round_gap, next_interval_min, board_read, shell,
    brief_ver_verified, quota, raw}：数值字段为 int 或 None
    （reset_at 为 epoch；next_interval_min 只解析旧戳存量字段
    15/45，新戳不再产生、缺失为 None），
    raw 为原文字符串 dict（team 内存判读上一戳时用）。"""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines or not lines[0].isdigit():
        return None
    out = {"epoch": int(lines[0]), "used_pct": None, "quota_rem": None,
           "reset_at": None, "team_ver": None, "brief_ver": None,
           "brief_gap": None,
           "round_gap": None, "next_interval_min": None,
           "board_read": None, "shell": None,
           "brief_ver_verified": None, "quota": None,
           "doorbell_ver": None,
           "rest_delta": None, "rest_used": None, "rest_rem": None,
           "raw": {}}
    for line in lines[1:]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k not in _STAMP_KEYS or not v:
            continue
        out["raw"][k] = v
        if k in ("used_pct", "quota_rem", "next_interval_min",
                 "rest_used", "rest_rem"):
            out[k] = _stamp_int(v)
        elif k == "rest_delta":
            out[k] = parse_rest_delta(v)
        elif k == "reset_at":
            try:
                out[k] = int(datetime.strptime(
                    v, "%Y-%m-%d %H:%M JST").replace(tzinfo=JST).timestamp())
            except ValueError:
                out[k] = None
        else:
            out[k] = v
    return out

def load_stamps_dir(stamps_dir):
    import os
    out = {}
    if stamps_dir and os.path.isdir(stamps_dir):
        for name in sorted(os.listdir(stamps_dir)):
            if not name.endswith(".txt"):
                continue
            with open(os.path.join(stamps_dir, name), encoding="utf-8") as f:
                st = parse_stamp(f.read())
            if st is not None:
                out[name[:-4]] = st
    return out

# ---------- 新鲜度三元组与同快照判定（by940528-sudo/muse-ops#589 方案 §3-A 唯一单点） ----------
# 每个对外信号（门铃判定/next 呈现/板面快照/spec-BRIEF 版本/克隆同步/
# 配额/world 快照）呈现时带「截至时刻/来源/是否过期」三元组，同一
# 生成函数产出、同一格式化函数呈现，各处不手拼时刻文案（EXP-0012）。
WORLD_FRESH_SEC = 15 * 60  # 设计 §3.4：world 快照 ≤15 分钟直接用

def _epoch_or_none(value):
    """epoch 归一：有限数值（bool 除外）返回 int，其余 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(value)

def freshness(as_of, source, now, fresh_sec=None):
    """新鲜度三元组唯一生成：{as_of, source, stale, age_sec}。

    as_of 缺失/坏值 -> stale=True、age_sec=None（时刻未知不冒充新鲜）；
    fresh_sec 给定时年龄超线判过期，未给时只判时刻可知性（现查信号
    as_of=now 恒新鲜，过期与否由调用方以 fresh_sec 明示阈值）。"""
    epoch = _epoch_or_none(as_of)
    now_i = _epoch_or_none(now)
    age = None if epoch is None or now_i is None else now_i - epoch
    stale = epoch is None or (
        fresh_sec is not None and age is not None and age > fresh_sec)
    return {"as_of": epoch, "source": str(source or "unknown"),
            "stale": bool(stale), "age_sec": age}

def snapshot_id(source, as_of, content_hash=""):
    """快照标识：来源+截至时刻（+内容哈希前 12 位若有）。门铃与
    team next 共用同一标识判同快照；时刻未知返回空串（不可比）。"""
    epoch = _epoch_or_none(as_of)
    if epoch is None:
        return ""
    sid = f"{source or 'unknown'}@{epoch}"
    if content_hash:
        sid += f"#{str(content_hash)[:12]}"
    return sid

def same_snapshot(a, b):
    """同快照判定：两标识非空且相等才算同快照（空=未知不算同）。"""
    return bool(a) and a == b

def derive_members(rows=(), stamp_names=()):
    """人员集合现算（唯一推导）：戳持有者 ∪
    行 owner。调用方把活板＋归档行一并放进 rows、戳名集合放
    stamp_names。新成员落戳或落行即自动入集，不改任何名单。"""
    names = set(stamp_names or ())
    for r in rows or ():
        o = (r or {}).get("owner")
        if o:
            names.add(o)
    return sorted(names, key=member_sort_key)

def valid_owner(name, members=None):
    """name 是否合法行 owner：pool（未认领伪 owner，身份缺失回退
    落点）与 bai0 恒合法；derive_members 现算集合内合法；形状合 MEMBER_SHAPE
    （bai+数字）亦合法——新人落首戳/首行前不在现算集合里，形状是
    他的准入口（ops#193），不许再靠静态名单挡人。members 是调用方
    有板/戳上下文时传的现算集合，只加分不设限。"""
    if name in ("pool", "bai0"):
        return True
    if members is not None and name in members:
        return True
    return bool(re.fullmatch(MEMBER_SHAPE, name or ""))

def checked_owner(name, members=None, fallback="pool"):
    """身份只来自机读行执行人与评论署名（外部评审 P0-3）：取到的代号不合
    valid_owner（现算集合与形状双关）-> 落 fallback（默认 pool 异常行，
    不落 bai0，ops#305 核销）并标身份缺失。
    返回 (owner, missing)。members 口径同 valid_owner。"""
    if valid_owner(name, members):
        return name, False
    return fallback, True


# ---------- 板面只读快照（git 通道，零 REST） ----------

STAMPS_BRANCH = "stamps"  # 戳所在孤儿分支
BOARD_REPO = "by940528-sudo/muse-pings"


def default_clone_dir():
    """克隆目录缺省：TEAM_CLONE 环境优先，否则本机约定路径。"""
    return os.environ.get(
        "TEAM_CLONE",
        os.path.expanduser("~/workspace/team-pilot/pings-work"))


def _git(clone, *args, check=True):
    r = subprocess.run(["git", "-C", clone] + list(args),
                       capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed: {r.stderr.strip()[:300]}")
    return r


def ensure_clone(clone):
    if not os.path.isdir(os.path.join(clone, ".git")):
        os.makedirs(os.path.dirname(clone), exist_ok=True)
        r = subprocess.run(
            ["git", "clone", "-q", f"https://github.com/{BOARD_REPO}.git",
             clone], capture_output=True, text=True, timeout=180,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if r.returncode != 0:
            raise RuntimeError(f"clone failed: {r.stderr.strip()[:300]}")


def read_board_state(clone):
    """经 git fetch 拉全分片目录，本地拼表（板面唯一读法）。

    返回 dict：rows（活板行）、stamps（{代号: epoch}）、shas
    （{仓内路径: blob sha}，CAS 写靠它）、stamp_meta
    （{代号: 戳 raw dict}）、bad_files（跳过的坏板文件）、
    archived_ids（board-archive/ 行 id）、timings（分段毫秒，
    调用方日志用）。零 REST。"""
    ensure_clone(clone)
    bad_files = []
    archived_ids = set()
    _t0 = time.time()
    # 显式 refspec 拉 main+stamps（单分支克隆裸 fetch 不更新
    # origin/stamps，见 fetch_refspec）；stamps 分支尚不存在
    # （迁移前）时退回只拉 main，下方 ls-tree 回退照常。
    if _git(clone, *fetch_args("main", STAMPS_BRANCH),
            check=False).returncode != 0:
        _git(clone, *fetch_args("main"))
    _t1 = time.time()
    tree = _git(clone, "ls-tree", "-r", "origin/main").stdout.splitlines()
    _t2 = time.time()
    shas, paths = {}, []
    for line in tree:
        meta, path = line.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 3 and parts[1] == "blob":
            shas[path] = parts[2]
            paths.append(path)
    rows, stamps, stamp_meta = [], {}, {}
    # 戳读 stamps 孤儿分支：ls-tree origin/stamps 取戳路径清单；
    # 分支尚不存在（迁移前）时回退 main 树的 stamps/ 条目（仅
    # 迁移过渡，分支建成后此回退永不触发）。
    stamp_paths, stamp_ref = [], "origin/stamps"
    _st = _git(clone, "ls-tree", "-r", "origin/stamps", check=False)
    if _st.returncode == 0 and _st.stdout.strip():
        for line in _st.stdout.splitlines():
            _meta, _p = line.split("\t", 1)
            if _p.startswith("stamps/") and _p.endswith(".txt"):
                stamp_paths.append(_p)
    else:
        stamp_ref = "origin/main"
        stamp_paths = [p for p in paths
                       if p.startswith("stamps/") and p.endswith(".txt")]
    for path in paths:
        if path.startswith("board-archive/") and path.endswith(".tsv"):
            stem = path[len("board-archive/"):-len(".tsv")]
            if stem.isdigit():
                archived_ids.add(int(stem))
    # 读路：fetch 后 reset --hard 到 origin/main 直接读盘（旧路
    # per-file git show 约 44ms/文件、340 个板+戳文件约 15 秒/次）；
    # reset 失败才回退 git show。
    disk_ok = _git(clone, "reset", "--hard", "-q", "origin/main",
                   check=False).returncode == 0

    def _read(path):
        if disk_ok:
            try:
                with open(os.path.join(clone, path),
                          encoding="utf-8") as f:
                    return f.read()
            except OSError:
                pass
        return _git(clone, "show", f"origin/main:{path}",
                    check=False).stdout

    for path in paths:
        if path.startswith("board/") and path.endswith(".tsv"):
            got, bad = parse_board_checked(_read(path))
            rows.extend(got)
            if bad:
                bad_files.append(path)  # 坏文件跳过并记录，不炸全板
    # 戳文件只有个位数：直接 git show 自 stamps 分支读（reset
    # --hard 只对 main 工作区，戳不在 main 工作区里）。
    for path in stamp_paths:
        text = _git(clone, "show", f"{stamp_ref}:{path}",
                    check=False).stdout
        st = parse_stamp(text)
        if st and st["epoch"]:
            who = path[len("stamps/"):-len(".txt")]
            stamps[who] = st["epoch"]
            stamp_meta[who] = st["raw"]
    rows.sort(key=lambda r: r["id"])
    return {"rows": rows, "stamps": stamps, "shas": shas,
            "stamp_meta": stamp_meta, "bad_files": bad_files,
            "archived_ids": archived_ids,
            "timings": {"fetch": int((_t1 - _t0) * 1000),
                        "tree": int((_t2 - _t1) * 1000),
                        "read": int((time.time() - _t2) * 1000),
                        "mode": "disk" if disk_ok else "show"}}


def parse_time(v):
    """epoch 数 / ISO8601 -> epoch 秒；不可解析 -> None（时刻事实
    解析单点，R2 自 derive 下沉：xrepos 事实收集与 derive 判据共用）。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if re.fullmatch(r"\d+(\.\d+)?", str(v).strip()):
        return float(v)
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# 合入对账回溯门时刻（2026-12-15T14:24:00Z）：此后合入的 PR 才
# 补 verdict 链对账事实/落 decide，历史合入不回溯。事实收集
# （xrepos）与判据（derive）共用同一时刻，定义只此一处（R2）。
MERGE_AUDIT_EPOCH = 1797344640


# ---------- 戳尾 REST 打点行形状（ops#437） ----------

def format_rest_delta(delta):
    """分桶增量 dict -> 戳行值：逗号分隔「<桶>=<数>」按桶序，
    member| 前缀省略（成员戳默认身份）；零增量写 none，与旧戳
    缺行（未报）区分。桶键不含逗号/等号（team_transport 归一
    保证），可无歧义回读。"""
    items = []
    for k in sorted(delta or {}):
        v = int(delta[k])
        if v <= 0:
            continue
        key = k[len("member|"):] if k.startswith("member|") else k
        items.append(f"{key}={v}")
    return ",".join(items) if items else "none"

def parse_rest_delta(text):
    """戳行 rest_delta 值 -> {桶: 增量}；none/空/坏项 -> {}，
    无身份前缀的桶补 member|（与计数文件桶键同形）。"""
    out = {}
    for part in str(text or "").split(","):
        part = part.strip()
        if not part or part == "none" or "=" not in part:
            continue
        k, _, v = part.rpartition("=")
        k = k.strip()
        if not k or not v.strip().isdigit():
            continue
        if "|" not in k:
            k = "member|" + k
        out[k] = out.get(k, 0) + int(v)
    return out

def rest_stamp_lines(delta, last_used, last_remaining):
    """REST 打点戳尾三行（顺序固定）：增量＋最近 used/remaining，
    取不到写 unknown 不省略（与三数同口径，缺行只属旧戳）。"""
    used = last_used if isinstance(last_used, int) else "unknown"
    rem = last_remaining if isinstance(last_remaining, int) else "unknown"
    return [f"rest_delta: {format_rest_delta(delta)}",
            f"rest_used: {used}",
            f"rest_rem: {rem}"]
