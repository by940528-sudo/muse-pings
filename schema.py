#!/usr/bin/env python3
"""schema — 事实层唯一模块（工具重构二轮终稿第 7 条）。

行/meta/戳/ref/仓注册表/枚举的唯一解析与序列化，
查询只读快照进入路径（board_snapshot），板 git
历史只读层。旧模块同批删除、无兼容层。
分层：传输(0) -> 事实/schema(1) -> 判据/rules(2) -> 呈现/render(3)
-> 命令(4)，下层不依赖上层。本模块只装事实解析与形状定义，
判据在 teamlib/derive/rules，呈现与判据共用本层形状。

板行列：id owner state blocked_by lease_until gen ref title updated
kind src due holder meta branch next wo（旧行缺列视为空）。
ref 统一为 <仓短名>#<号>，存量旧式读入时规范化。
"""
import atexit
import select
import calendar
import os
import re
import subprocess
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, unquote
import flags # 开关统一登记入口

JST = timezone(timedelta(hours=9))

# 静态名单只作 presence 展示基线，不作任何身份门或成员回退：人员集合的正本是 derive_members 现算（戳持有者 ∪ 板行 owner），
# 代号合法性看 MEMBER_SHAPE 形状——新人形状合法即准入，不靠往本名单里补名（2026-12-11 用户裁定改推导、定形状准入）。
MEMBERS = ("bai0", "bai1", "bai2", "bai3", "bai4", "bai5", "bai6",
           "bai7", "bai8", "bai9")  # 基线停更不挡人：bai10 起靠戳现算入集

VALID_OWNERS = MEMBERS + ("pool",)

# 代号形状唯一口径：署名/成员识别一律「bai+数字」，不写死编号段，新人自动可认（team CLI 署名识别、clerk 署名正则同此口径，引用本常量， 不许各处再写一份编号段）。
MEMBER_SHAPE = r"bai\d+"

ACCOUNT_LOGIN = "by940528-sudo"  # 全队共用的 GitHub 登录名（不是成员代号）

# 身份识别唯一正本（裁定四）：全队共用 GitHub 账号，login 分不出成员，
# 禁止回退 login 冒充身份。顺序：首 [baiX] 署名 -> Agent: baiN 机读行 -> 板行号反查 owner ->
# 未知（空值）。worldio/gh.entity/team/clerk 共用；反查面恒为活板＋归档行并集（identity_rows，
# 审查行合入后归档是必然时序）。板行号反查只认两类提及（裁定与实施，实证 pings#209）：本 PR 审查行（kind=review 且 ref=本 PR），或署名语境板行
# （identity_candidates 的 signature 标记）；引用裁定/实施/他行（「按…板行 N 裁定」「见板行 N」）
# 不作身份线索——无署名 verdict 首引他人裁定行曾误认其 owner 为 approver，大件下更可能误凑第二审。判据只此一处，各调用面传 pr_ref 共用，不各写一份。
_AUTHOR_PREFIX_RE = re.compile(r"^\[\s*(" + MEMBER_SHAPE + r")\b")
_AGENT_LINE_RE = re.compile(r"^Agent:[ \t]*(" + MEMBER_SHAPE + r")[ \t]*$", re.M)
_BOARD_ROW_RE = re.compile(r"板行\s*[:：#]?\s*(\d+)")
# 引用语境否决：提及前是按/依/见/参照等引用词（可隔仓 ref），或提及后紧跟裁定/实施/要求等被引对象词——这类提及在说「别人的行」，不是署名。否决只杀署名判定，本 PR 审查行规则独立。
_CITE_BEFORE_RE = re.compile(
    r"(?:按|依|据|见|参照|参考|对照|承接|实证|出处|来源|引用|同|与|和|及|等|落|归|的|"
    r"owner\s*=?\s*(?:bai\d+)?)\s*(?:\S+#\d+\s*)?$")
_CITE_AFTER_RE = re.compile(
    r"\s*[，,、]?\s*(?:bai\d+\s*)?(?:裁定|决断|实施(?!者)|审查行|要求|口径|验收|证据|先例|"
    r"形态|同族|done\b|已|的|owner\b)")

def _signature_context(text, m):
    """板行提及是否署名语境：gen 尾缀、含代号/gen 的括注、行尾括注归属、/verdict 分隔后首字段、行首独立署名、代号配对、署名标签。认不出即引用（保守：身份未知可补署名，误认 approver 伤链完整
    性）。"""
    before, after = text[:m.start()], text[m.end():]
    line_before = before.rsplit("\n", 1)[-1]
    if _CITE_BEFORE_RE.search(line_before.rstrip()) or _CITE_AFTER_RE.match(after):
        return False
    if re.match(r"\s*[/，,、]?\s*gen\s*=", after):
        return True
    # 括注段：同行最近未闭合左括到右括，段内含代号或 gen= 且不含裁定/决断（「（bai6，审头…）」形态）；行尾括注归属「…」整行收尾。
    open_at = max(line_before.rfind("（"), line_before.rfind("("))
    if open_at >= 0 and "）" not in line_before[open_at:] and ")" not in line_before[open_at:]:
        close = re.search(r"[）)]", after.split("\n", 1)[0])
        if close:
            seg = line_before[open_at:] + m.group(0) + after[:close.start()]
            if "裁定" not in seg and "决断" not in seg and \
                    (re.search(MEMBER_SHAPE, seg) or "gen=" in seg):
                return True
            if not line_before[open_at + 1:].strip() and \
                    re.match(r"\s*[）)]\s*[。．.]?\s*(?:\n|$)", after):
                return True
    if re.search(r"/verdict\s+\S+(?:\s+head=\S+)?\s*[｜|]\s*$", line_before):
        return True
    if not line_before.strip() and re.match(r"\s*(?:[/，,、]|审查|署名|复审|评审|\n|$)", after):
        return True
    if re.search(r"(?:^|[（(｜|—–-])\s*" + MEMBER_SHAPE + r"\s*[，,、]\s*$", line_before):
        return True
    return bool(re.search(
        r"(?:审查者|复审者|评审者|作者|署名|接审|认领者)\s*[:：]?\s*(?:"
        + MEMBER_SHAPE + r"\s*[，,、]?\s*)?$", line_before))

def _identity_text(text):
    """身份线索只认正文：剥引用行/围栏代码块（clean_body）与行内代码段，转引他人署名板行/Agent 行不作线索（返工，与 rules/predicates parse_command_signer 同口径）。"""
    return _INLINE_CODE_RE.sub(" ", clean_body(text or ""))

def author_prefix(text):
    """文本首 [baiX] 署名前缀 -> 代号；认不出 None。"""
    m = _AUTHOR_PREFIX_RE.match(text or "")
    return m.group(1) if m else None

def agent_line(text):
    """正文内 Agent: baiN 机读行 -> 代号；引用/围栏/行内代码内不认；无 None。"""
    m = _AGENT_LINE_RE.search(_identity_text(text))
    return m.group(1) if m else None

def identity_candidates(text):
    """正文全部板行提及 -> [(row_id, signature)]（首现序、同行合并 signature 取或；引用行/围栏/行内代码转引不扫）。 signature=署名语境提及；非署名提及只在该行是本 PR审查行时才作身份线索
    （resolve_board_candidates 裁决）。"""
    text, out, seen = _identity_text(text), [], {}
    for m in _BOARD_ROW_RE.finditer(text):
        rid, sig = int(m.group(1)), _signature_context(text, m)
        if rid in seen:
            if sig:
                out[seen[rid]] = (rid, True)
        else:
            seen[rid] = len(out); out.append((rid, sig))
    return out

def identity_clues(text):
    """署名线索 -> (by, board_row)：by 认首署名/Agent 行，board_row 为第一个署名语境板行号（引用行不带回；全候选走 identity_candidates）。"""
    by = author_prefix(text) or agent_line(text) or ""
    return by, next((rid for rid, sig in identity_candidates(text) if sig), None)

def identity_rows(live_rows, archived_rows):
    """身份反查板行面单点：活板＋归档行并集，同 id 活板优先（归档迁移竞态/行复活时以活板 owner 为准）。一切 resolve_identity/identity_candidates 反查调用面统一传本并集
    ，不许只传活板。"""
    seen, out = set(), []
    for r in list(live_rows or ()) + list(archived_rows or ()):
        if r.get("id") not in seen:
            seen.add(r.get("id")); out.append(r)
    return out

def resolve_board_candidates(candidates, board_rows, pr_ref=None):
    """板行候选反查单点 -> (owner, pending)：署名语境候选优先于本 PR 审查行引用候选（签名者引他人审查行时不误认审查行 owner）；首个合格候选即定身份，查不到/owner非代号记
    pending 不 fall-through（防首选行未载入时误认次选行 owner），调用方degraded 明示身份未知、可下轮重试；引用裁定/实施/他 PR 行跳过。
    candidates 元素 (row_id, signature)；旧快照裸 row_id 视非署名，只认本 PR 审查行。"""
    rows = {r.get("id"): r for r in board_rows or []}
    want = normalize_ref(pr_ref) if pr_ref else ""
    norm = [(c[0], bool(c[1]) if len(c) > 1 else False)
            if isinstance(c, (list, tuple)) else (c, False) for c in candidates or []]
    for want_sig in (True, False):
        for rid, sig in norm:
            if sig != want_sig:
                continue
            row = rows.get(rid)
            if not sig and not (row and want and row.get("kind") == "review"
                                and normalize_ref(row.get("ref") or "") == want):
                continue
            owner = (row or {}).get("owner") or ""
            return (owner, []) if re.fullmatch(MEMBER_SHAPE, owner) else ("", [rid])
    return "", []

def resolve_identity(text, board_rows=None, pr_ref=None):
    """按裁定顺序识别作者/审查者代号；认不出返回空（未知，不回退共享 login）。 board_rows 须为 identity_rows(活板, 归档行) 并集；pr_ref 为本 PR ref，供本 PR审查行
    判定（缺省只认署名语境板行）。"""
    by = author_prefix(text) or agent_line(text) or ""
    if by:
        return by
    return resolve_board_candidates(identity_candidates(text), board_rows, pr_ref)[0]

def author_identity(title, body=""):
    """PR/issue 作者代号：标题首署名 -> 正文 Agent 行 -> 未知空值（不回退 login，裁定四）。"""
    return author_prefix(title) or agent_line(body) or ""

def member_sort_key(name):
    """代号排序唯一口径：按编号数值排，不按字典序——bai10/bai11字典序会排到 bai2 前（2026-12-13 用户指出白十一隐患）。非代号（pool 等）排在代号之后、彼此按字典序。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    return (0, int(m.group(1)), "") if m else (1, 0, name or "")

_CN_DIGITS = "零一二三四五六七八九"

def _cn_number(n):
    """非负整数转中文数字：11->十一、20->二十、21->二十一、101->一百零一。只供代号中文名生成，不作解析口径。"""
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
    """baiN -> 白<中文数字>（bai8->白八、bai10->白十、bai11->白十一）。中文名不是单字：模板/IDENTITY name 不许按两字截断或单字替换。非代号原样返回。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    if not m or int(m.group(1)) >= 1000:
        return name
    return "白" + _cn_number(int(m.group(1)))

BOARD_HDR = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle"
             "\tupdated\tkind\tsrc\tdue\tholder\tmeta\tbranch\tnext\two")

ROW_KINDS = ("work", "review", "ask", "veto", "silence", "check", "decide")

ARCHIVE_BRANCH = "archive" # 归档行所在孤儿分支
BOARD_BRANCH = "board"  # 活板孤儿分支（迁移第一步：读优先、main 兜底，写仍写 main；分支第二步才建）
ARCHIVE_DIR = "board-archive"  # 归档分支内路径前缀

def fetch_refspec(branch):
    """把远端分支拉到 refs/remotes/origin/<branch> 的显式 refspec。

    读 origin/<branch> 前的 fetch 必须带它，不许只写 `git fetch origin`或 `git fetch origin <branch>`：单分支克隆（--single-branc
    h 或接入时手工窄克隆）的 remote.origin.fetch 只有 main 一条，裸 fetch 返回 0却不更新 origin/stamps 之类引用，本地视图冻结在克隆时刻且不报错——2026-12
    -13 bai8 实测：origin/stamps 冻在接入首戳 18 小时， round_gap 每轮按冻结点累计、brief_ver 恒为旧版致 brief_gap: partial永不清除，全队戳龄判读同
    受影响。显式 refspec 与克隆配置无关，任何克隆形态都真更新。"""
    return f"+refs/heads/{branch}:refs/remotes/origin/{branch}"

def fetch_args(*branches):
    """git fetch 参数表：fetch -q origin <每分支显式 refspec>。"""
    return ["fetch", "-q", "origin"] + [fetch_refspec(b) for b in branches]

def refspec_covers(refspecs, branch):
    """remote.origin.fetch 配置是否覆盖 branch（doctor fetch 环判据）。

    显式 fetch_args 与克隆配置无关、恒真更新；但裸 `git fetch` 与人工核查走配置 refspec，单分支克隆只配 main 时 stamps 视图静默冻结（fetch_refspec 注释实
    证）。配置覆盖 stamps 才算装对：通配 refs/heads/* 或精确 refs/heads/<branch> 均可，前导 + 可有可无。"""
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
        # kind 非法值归一为空（施工前声明）：全板读路径不因一行坏 kind 让整行消失；状态机只认合法 kind，下次写入自愈。
        "kind": ext[0] if ext[0] in ROW_KINDS else "",
        "src": ext[1], "due": _int_or(ext[2]), "holder": ext[3],
        "meta": ext[4],
        # Phase 0 三列：旧行缺列视空（ext 补齐），新行写全
        "branch": ext[5], "next": ext[6], "wo": ext[7],
    }

def parse_board_checked(text):
    """板文件文本 -> (rows, bad_lines)。表头与空行跳过；解析不了的非空行进 bad_lines（调用方决定呈现方式），不许让一行坏数据炸掉全板。"""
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
    return "\t".join([ str(r["id"]), r["owner"], r["state"],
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

REPO_REGISTRY = ( ("muse-ops", "ops", "main"),
    ("muse-trpg", "trpg", "dev"),
    ("muse-btc", "btc", "dev"),
    ("muse-exp", "exp", "main"),
    ("muse-math", "math", "main"),
    ("muse-pings", "pings", "main"),
    ("sw-2.5.1", "sw", "main"),
)

REPO_NAMES = tuple(name for name, _short, _base in REPO_REGISTRY)

REPO_SHORT = {name: short for name, short, _base in REPO_REGISTRY}

REPO_FULL = {short: name for name, short, _base in REPO_REGISTRY}

REPO_BASE = {name: base for name, _short, base in REPO_REGISTRY}

# 仓内产出语言规矩（ops#719 列表化）：条目列表，语言挂在条目上；
# 条目按项目圈选（kind=project，repos 为项目成员仓登记，整项目
# 一律生效）或按单个仓圈选（kind=repo，repo 为单仓登记）。成员仓
# 登记以 GitHub 仓库 ID 为主键（id 不随改名/转移变化），full_name/
# name/owner_aliases 只作显示与回退匹配（owner_aliases 含组织改名
# 前后的已知 owner，如 TSSL-ISI -> TSSR-ISI）。不在列表内＝不设
# 语言规矩。读取走 repo_lang 单点，不直查本列表分叉。
# 组织仓不进 REPO_REGISTRY：注册表三元组与派生面（repo_fulls/
# ref 解析/对账）全仓假定 owner=ACCOUNT_LOGIN，硬塞外组织仓会把
# 全名拼错并污染对账面；语言条目独立登记，组织仓暂不进 world
# 快照/巡查面（团队令牌读不到组织仓，属已知缺口，见 ops#719
# 交件评论）。快照构建遇不可读仓走 gh.sync 既有单仓降级：
# degraded 留痕＋unknown_repos，不拖垮全量。
REPO_LANG = (
    {"kind": "project", "project": "SW2.5", "lang": "ja",
     "repos": (
         {"id": 1504564110,
          "full_name": "TSSL-ISI/sword-world-2-5-1",
          "name": "sword-world-2-5-1",
          "owner_aliases": ("TSSL-ISI", "TSSR-ISI")},
     )},
)

def _lang_entry_repos(entry):
    """语言条目 -> 成员仓登记元组（项目条目 repos / 单仓条目 repo）。"""
    if entry.get("kind") == "project":
        return tuple(entry.get("repos") or ())
    repo = entry.get("repo")
    return (repo,) if repo else ()

def repo_lang(repo):
    """仓 -> 语言规矩代码或 None；REPO_LANG 唯一读取点。

    入参形态：仓库 ID（int 或纯数字串，主键，改名/转移不变）、
    owner/仓名全名、仓名（短名）；或带 id/full_name/name 键的
    mapping（GitHub 仓对象形态）。匹配 ID 优先：带 ID 时只认 ID
    （ID 未登记即 None，不回退名字，防同名异仓误认）；无 ID 时
    全名须 owner 命中登记 owner_aliases（改名兼容），裸仓名按
    登记 name 回退。"""
    repo_id, full_name, name = None, "", ""
    if isinstance(repo, bool):
        return None
    if isinstance(repo, int):
        repo_id = repo
    elif isinstance(repo, dict):
        raw_id = repo.get("id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool):
            repo_id = raw_id
        elif str(raw_id or "").strip().isdigit():
            repo_id = int(str(raw_id).strip())
        full_name = str(repo.get("full_name") or "").strip().lower()
        name = str(repo.get("name") or "").strip().lower()
    else:
        token = str(repo or "").strip().lower()
        if token.isdigit():
            repo_id = int(token)
        elif "/" in token:
            full_name = token
        else:
            name = token
    if repo_id is not None:
        for entry in REPO_LANG:
            for rec in _lang_entry_repos(entry):
                if rec.get("id") == repo_id:
                    return entry.get("lang")
        return None
    if full_name:
        owner, _, bare = full_name.rpartition("/")
        for entry in REPO_LANG:
            for rec in _lang_entry_repos(entry):
                owners = {str(o).lower()
                          for o in rec.get("owner_aliases") or ()}
                if not owners and "/" in str(rec.get("full_name") or ""):
                    owners = {str(rec["full_name"]).split("/", 1)[0].lower()}
                if (bare == str(rec.get("name") or "").lower()
                        and owner in owners):
                    return entry.get("lang")
        return None
    if name:
        for entry in REPO_LANG:
            for rec in _lang_entry_repos(entry):
                if name == str(rec.get("name") or "").lower():
                    return entry.get("lang")
    return None

def merge_commit_text(repo, norm, base_ref, me, exempt=False):
    """team merge 合并提交 (标题, 注记) 模板单点：ja 仓日语，
    其余仓既有英文标题与中文注记逐字不变。"""
    base = base_ref or "main"
    if repo_lang(repo) == "ja":
        return (f"{norm} を {base} にマージ",
                f"[{me}] team merge による正規マージ" + (
                    "（ユーザー直接指定による免除、板行 3673）" if exempt
                    else "（verdict チェーン機械確認済み、板行 3555）"))
    return (f"Merge {norm} into {base}",
            f"[{me}] team merge 正门合入" + (
                "（用户直达豁免，板行 3673）" if exempt
                else "（verdict 链机械核通过，板行 3555）"))

def repo_token_map():
    """仓 token（全名/短名/旧别名，小写）-> 短名映射副本，供标题引用识别等判据拼正则（注册表派生，单点）。"""
    return dict(_REPO_TOKEN)

def repo_ref_alt():
    """仓全名正则交替串（长名优先），供引用识别正则拼装。"""
    return "|".join(re.escape(n) for n in
                    sorted(REPO_NAMES, key=len, reverse=True))

_LEGACY_PREFIX = {**{k.lower(): v for k, v in REPO_SHORT.items()},
                  **{short.lower(): short for short in REPO_FULL}}

# 旧仓名别名（同类）：游戏仓旧名 TRPG-muse 与注册表muse-trpg 同仓，板上存量行两种 ref 写法并存（trpg#N 与
# TRPG-muse#N）；不认别名时 make_ref/normalize_ref 异判，文员对账认不出同 PR 覆盖行（重复建行/误判取代）。别名只进 ref 判读，不进注册表（对账范围仍以注册表为准）。
_REPO_ALIAS = {"trpg-muse": "trpg"}

_REPO_TOKEN = {**{name.lower(): short for name, short, _b in REPO_REGISTRY},
               **{short.lower(): short for _n, short, _b in REPO_REGISTRY},
               **_REPO_ALIAS}

_CANON_RE = re.compile(r"^(?:([^/\s]+)/)?([A-Za-z0-9_-]+)#(\d+)$")
_LEGACY_RE = re.compile(r"^(?:([A-Za-z0-9_-]+)-)?(pr|issue)-(\d+)$")
# 完整 URL 形态（裁定）：整串链接贴进 --ref 曾静默进板（存量 4883/4889）且判读面全认不出；读侧增认归一、写侧 cmd_add 硬拒认不出者，双边覆盖整类。
_URL_RE = re.compile(r"^https://github\.com/([^/\s]+)/([^/\s]+)/(?:issues|pull)/(\d+)/?$", re.IGNORECASE)

def make_ref(repo, number):
    """仓（全名或短名）+ 号 -> 规范 ref，如 make_ref('muse-ops', 27)='ops#27'。"""
    return f"{_REPO_TOKEN.get(str(repo).lower(), repo)}#{int(number)}"

def parse_ref(ref):
    """ref -> (仓短名, 号)；认不出返回 None。短名（btc#2）、仓全名（muse-btc#2）、owner/repo#N 全称（by940528-sudo/muse-btc#2）与完整 URL（https://github.com/<owner>/<repo>/(issues|pull)/<号>， 裁定）都认，统一规范化为短
    名（裁定四）；注册表外仓名/owner 仍认不出（gh_unknown 如实披露，不猜）。旧式在读入时规范化：pr-N / issue-N（无前缀）按 trpg；<仓名>-pr-
    N 按该仓。"""
    s = (ref or "").strip()
    m = _URL_RE.match(s)
    if m:  # URL 仓段是仓全名：只认注册表内全名（大小写不敏感），注册表外/短名不猜
        short = {n.lower(): sh for n, sh, _b in REPO_REGISTRY}.get(m.group(2).lower())
        return (short, int(m.group(3))) if short and m.group(1).lower() == ACCOUNT_LOGIN.lower() else None
    m = _CANON_RE.match(s)
    if m:
        short = _REPO_TOKEN.get(m.group(2).lower()) if not m.group(1) or m.group(1).lower() == ACCOUNT_LOGIN.lower() else None
        return (short, int(m.group(3))) if short else None
    m = _LEGACY_RE.match(s)
    return (_LEGACY_PREFIX.get((m.group(1) or "").lower(), "trpg"), int(m.group(3))) if m else None

def normalize_ref(ref):
    """规范化 ref；认不出的原样返回（匹配时按全等比对）。"""
    pr = parse_ref(ref)
    return f"{pr[0]}#{pr[1]}" if pr else (ref or "")

# ---------- 首部锚定「单：」声明（唯一实现， 裁定） ----------
# PR↔单显式关联的第二方言：正文前 4 行非空行内、行首或 ｜/| 字段锚定的「单：」声明。rules.close 关单判读（待关/B 级提议）、
# clerk gh.source.linked_issue_numbers（机械关单同仓口径）、reconciler 轮次账落点、bookkeep 首部区判据共用本节，不许各写
# 一份正则分叉（EXP-0012 同一事实单点）。标题尾全称、正文深处提及、「清单：」子串、状态块（> 行）内文字一律不认——文本关联已删，扩认的只是锚定声明，不是顺带提及。
HEAD_DECL_LINES = 4  # 首部区：前 4 行非空行（机读行/状态块/声明所在）

_HEAD_SINGLE_RE = re.compile( r"(?:^|[｜|])\s*单\s*[:：]\s*"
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

    形态：单：owner/repo#N（owner 大小写不敏感等于 ACCOUNT_LOGIN且 repo 全名/短名/旧别名命中注册表才认，归一为规范ACCOUNT_LOGIN/仓全名；owner 不符或仓未注
    册不认）／单：<仓全名或短名>#N（同注册表归一，注册表外仓名不认、继续找下一行）／单：#N／单：N（repo=None，同仓写法由调用方按 PR 所在仓补）。尾随括注（如「（…）」）不影响认读
    ；只取首个声明；状态块行（> 开头）整行跳过。"""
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

# schema_ver 新戳恒带、缺位/坏值＝0；兼容逼删见 flags
_STAMP_KEYS = ("schema_ver", "used_pct", "quota_rem", "reset_at",
               "team_ver", "brief_ver", "brief_gap", "round_gap",
               # 能力位与 REST 打点（旧戳缺位＝未报）
               "board_read", "shell", "brief_ver_verified", "quota",
               "doorbell_ver", "template_ver", "template_src",
               "rest_delta", "rest_used", "rest_rem")

def _stamp_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None

def parse_stamp(text):
    """stamps/<代号>.txt -> dict 或 None（首行 epoch 非法即 None）。

    返回 {epoch, schema_ver, used_pct, quota_rem, reset_at, team_ver, brief_ver, round_gap, board_read,
    shell, brief_ver_verified, quota, raw}：数值字段为 int 或 None（reset_at 为 epoch），
    raw 为原文字符串 dict（team 内存判读上一戳时用）。"""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines or not lines[0].isdigit():
        return None
    out = {"epoch": int(lines[0]), "schema_ver": 0, "used_pct": None,
           "reset_at": None, "team_ver": None, "brief_ver": None,
           "brief_gap": None, "round_gap": None,
           "board_read": None, "shell": None,
           "brief_ver_verified": None, "quota": None,
           "doorbell_ver": None, "template_ver": None, "template_src": None,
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
        if k == "schema_ver":
            out[k] = max(0, _stamp_int(v) or 0)
        elif k in ("used_pct", "quota_rem",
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

# ---------- 新鲜度三元组与同快照判定（方案 §3-A 唯一单点） ----------
# 每个对外信号（门铃判定/next 呈现/板面快照/spec-BRIEF 版本/克隆同步/配额/world 快照）呈现时带「截至时刻/来源/是否过期」三元组，同一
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

    as_of 缺失/坏值 -> stale=True、age_sec=None（时刻未知不冒充新鲜）； fresh_sec 给定时年龄超线判过期，未给时只判时刻可知性（现查信号as_of=now 恒新鲜，过期与否
    由调用方以 fresh_sec 明示阈值）。"""
    epoch = _epoch_or_none(as_of)
    now_i = _epoch_or_none(now)
    age = None if epoch is None or now_i is None else now_i - epoch
    stale = epoch is None or (
        fresh_sec is not None and age is not None and age > fresh_sec)
    return {"as_of": epoch, "source": str(source or "unknown"),
            "stale": bool(stale), "age_sec": age}

def snapshot_id(source, as_of, content_hash=""):
    """快照标识：来源+截至时刻（+内容哈希前 12 位若有）。门铃与team next 共用同一标识判同快照；时刻未知返回空串（不可比）。"""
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
    """人员集合现算（唯一推导）：戳持有者 ∪行 owner。调用方把活板＋归档行一并放进 rows、戳名集合放stamp_names。新成员落戳或落行即自动入集，不改任何名单。"""
    names = set(stamp_names or ())
    for r in rows or ():
        o = (r or {}).get("owner")
        if o:
            names.add(o)
    return sorted(names, key=member_sort_key)

def valid_owner(name, members=None):
    """name 是否合法行 owner：pool（未认领伪 owner，身份缺失回退落点）与 bai0 恒合法；derive_members 现算集合内合法；形状合 MEMBER_SHAPE（bai+数字）亦合法——
    新人落首戳/首行前不在现算集合里，形状是他的准入口，不许再靠静态名单挡人。members 是调用方有板/戳上下文时传的现算集合，只加分不设限。"""
    if name in ("pool", "bai0"):
        return True
    if members is not None and name in members:
        return True
    return bool(re.fullmatch(MEMBER_SHAPE, name or ""))

def checked_owner(name, members=None, fallback="pool"):
    """身份只来自机读行执行人与评论署名（外部评审 P0-3）：取到的代号不合valid_owner（现算集合与形状双关）-> 落 fallback（默认 pool 异常行，不落 bai0， 核销）并标身
    份缺失。返回 (owner, missing)。members 口径同 valid_owner。"""
    if valid_owner(name, members):
        return name, False
    return fallback, True

# ---------- 板面只读快照（git 通道，零 REST） ----------

STAMPS_BRANCH = "stamps"  # 戳所在孤儿分支
BOARD_REPO = "by940528-sudo/muse-pings"

def default_clone_dir():
    """克隆目录缺省：TEAM_CLONE 环境优先，否则本机约定路径。"""
    return flags.get("TEAM_CLONE") or os.path.expanduser(
        "~/workspace/team-pilot/pings-work")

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
    archived_ids（archive 分支归档行 id）、timings（分段毫秒，
    调用方日志用）。零 REST。"""
    ensure_clone(clone)
    bad_files = []
    archived_ids = set()
    _t0 = time.time()
    # 显式 refspec 拉 main+archive，拉不到抛错 fail-closed。
    _f = _git(clone, *fetch_args("main", ARCHIVE_BRANCH),
              check=False)
    if _f.returncode != 0:
        raise RuntimeError(
            f"fetch main/archive 失败：{_f.stderr.strip()[:200]}")
    _git(clone, *fetch_args(STAMPS_BRANCH), check=False)
    # 活板孤儿分支单独 fetch：未建时失败不连累其余 fetch，
    # 远端明确无此 ref 判缺席（不读本地残留旧引用）；其余
    # 失败（离线等）仍读本地 origin/board，与 stamps 同口径。
    _bf = _git(clone, *fetch_args(BOARD_BRANCH), check=False)
    board_branch_absent = (_bf.returncode != 0
                           and "couldn't find remote ref"
                           in (_bf.stderr or ""))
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
    # 戳读 stamps 孤儿分支：ls-tree origin/stamps 取戳路径清单；分支尚不存在（迁移前）时回退 main 树的 stamps/ 条目（仅 迁移过渡，分支建成后此回退永不触发）。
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
    import archiveio
    archived_ids = archiveio.archived_ids_branch(clone)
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
    # 双读合并：孤儿优先、main 兜底、新者为准；shas 只给
    # main 树（写仍写 main，CAS 配 main blob sha）。
    board_src = "main"
    if not board_branch_absent:
        import boardio
        orphan_rows = boardio.orphan_board_rows(clone, bad_files)
        if orphan_rows:
            rows = boardio.merge_board_rows(rows, orphan_rows)
            board_src = "board+main"
    # 戳文件只有个位数：直接 git show 自 stamps 分支读（reset--hard 只对 main 工作区，戳不在 main 工作区里）。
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
            "board_src": board_src,
            "stamp_meta": stamp_meta, "bad_files": bad_files,
            "archived_ids": archived_ids,
            "timings": {"fetch": int((_t1 - _t0) * 1000),
                        "tree": int((_t2 - _t1) * 1000),
                        "read": int((time.time() - _t2) * 1000),
                        "mode": "disk" if disk_ok else "show"}}

def parse_time(v):
    """epoch 数 / ISO8601 -> epoch 秒；不可解析 -> None（时刻事实解析单点，R2 自 derive 下沉：gh.xrepo 事实收集与 derive 判据共用）。"""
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

# 合入对账回溯门时刻（2026-12-15T14:24:00Z）：此后合入的 PR 才补 verdict 链对账事实/落 decide，历史合入不回溯。事实收集
# （gh.xrepo）与判据（derive）共用同一时刻，定义只此一处（R2）。
MERGE_AUDIT_EPOCH = 1797344640

# ---------- 戳尾 REST 打点行形状 ----------

def format_rest_delta(delta):
    """分桶增量 dict -> 戳行值：逗号分隔「<桶>=<数>」按桶序， member| 前缀省略（成员戳默认身份）；零增量写 none，与旧戳缺行（未报）区分。桶键不含逗号/等号（gh.transport 归
    一保证），可无歧义回读。"""
    items = []
    for k in sorted(delta or {}):
        v = int(delta[k])
        if v <= 0:
            continue
        key = k[len("member|"):] if k.startswith("member|") else k
        items.append(f"{key}={v}")
    return ",".join(items) if items else "none"

def parse_rest_delta(text):
    """戳行 rest_delta 值 -> {桶: 增量}；none/空/坏项 -> {}，无身份前缀的桶补 member|（与计数文件桶键同形）。"""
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
    """REST 打点戳尾三行（顺序固定）：增量＋最近 used/remaining，取不到写 unknown 不省略（与三数同口径，缺行只属旧戳）。"""
    used = last_used if isinstance(last_used, int) else "unknown"
    rem = last_remaining if isinstance(last_remaining, int) else "unknown"
    return [f"rest_delta: {format_rest_delta(delta)}",
            f"rest_used: {used}",
            f"rest_rem: {rem}"]

# ---------- 文本事实解析（R4 下沉） ---------- 评论/正文的机读形态解析是事实层读法：文员判据（rules.predicates）、
# 查询面（gh.entity）与 world 增量共用同一实现，不再经 reconciler 入口上行加载。判据（是否据此落行/关单）仍在判据层。

# 机读行口径正本（4102 裁定）：ops PR 模板（.github/pull_request_template.md）与《仓库工作流》PR 节定的首部
# 形态是 `Agent: baiN`＋`审查者：pool`＋`代次：板行 N gen=G`——作者识别以 Agent 行为准、审查者 pool 是池审占位（实际 approver
# 由 verdict 链逐头核对，pool 占位本身不充当 approver）。parser须认模板形态：字段值捕获止于中文标点/括号（「审查者：pool，池中
# 认领」不得把整句吞成审查者，实证），执行人缺失时以 Agent 行回退、代次认 `gen=G` 写法；旧单行 形态（代次/执行人/审查者/验收人以｜分隔）继续认。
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

SIGNER_RE = re.compile(r"^\[\s*(" + MEMBER_SHAPE + r")\b")

_SIGNER_PREFIX_RE = re.compile(
    r"^\[\s*(?:" + MEMBER_SHAPE + r")[^\]]*\]\s*")

VERDICT_REST_RE = re.compile(
    r"^(approve-final|approve|changes)(?:@([0-9a-f]{7,40}))?\s*(?:[｜|]\s*)?(.*)$")

def clean_body(body):
    """剥掉围栏代码块与 > 引用行（评审 P1-9）：命令与请求词只在正文里认，引用别人的模板、贴代码不触发。返回清理后的正文。"""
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
    """在清理后的正文里找行首命令（行首可带 [代号] 署名前缀）：返回命令之后的同行文本；无此命令返回 None。docs/ask 之类路径、句中提及、引用块里的命令一律不认。"""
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
# GitHub 裸 #N 只链本仓同号单：「muse-pings PR 」写在 ops 单里会链到ops 的 21 号；活板行不是 GitHub 单，「行 」同样误链。口径（BRIEF
# 静态要点 8）：跨仓写 by940528-sudo/<仓>#N 或全 URL，板行写「板行 N」不带 #，同仓才裸 #N。本 lint 产 needs-human 行提示作者，不拦不改原文。

# 别名表由仓注册表派生（REPO_REGISTRY 单一正本）：全名与ref 短名各一份，muse-trpg 另有大写短名 TRPG（正则不分大小写， 短名 trpg 已覆盖）。
REPO_ALIASES = {}
for _name, _short, _base in REPO_REGISTRY:
    REPO_ALIASES[_name.lower()] = _name
    REPO_ALIASES[_short] = _name

_CROSS_REF_RE = re.compile( r"(?<![\w/-])("
    + "|".join(re.escape(a) for a in
               sorted(REPO_ALIASES, key=len, reverse=True))
    + r")\b[^\n#]{0,12}?#(\d+)", re.I)

_CROSS_BOARD_ROW_RE = re.compile(r"(?:活板行|板行|行)\s*#(\d+)")

_INLINE_CODE_RE = re.compile(r"(`+)[^`]*?\1")

def cross_ref_lint(body, current_repo):
    """扫描正文里的误链引用，返回提示字符串列表（去重、保序）。

    仓名＋裸 #N 且目标仓不是本仓 -> 提示改 owner/repo#N；「行 #N」-> 提示改「板行 N」。代码块/引用行不扫（clean_body），行内代码段也不扫（作者引反例不误报，草稿引文进反引号防
    自触发）；已写owner/repo#N 或 URL 的不命中（仓名前有 / 或 - 的被负向断言排除）。"""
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
    for m in _CROSS_BOARD_ROW_RE.finditer(text):
        tip = (f"「`{m.group(0)}`」活板行不是 GitHub 单，裸 # 号会误链，"
               f"请改「板行 {m.group(1)}」不带 #")
        if tip not in out:
            out.append(tip)
    return out

def parse_verdict(body):
    """`/verdict approve[@头sha7] ｜ 理由`（评审 P1-8：verdict 绑头）。返回 {"action", "sha", "reason"}；格式不对返回 None。"""
    rest = find_command(body, "/verdict")
    if rest is None:
        return None
    m = VERDICT_REST_RE.match(rest)
    if not m:
        return None
    return {"action": m.group(1), "sha": m.group(2),
            "reason": " ".join(m.group(3).split())}

# ---------- 第 2 步：机读行／斜杠命令解析（收敛稿 §5 第 2 步） ----------

MACHINE_LINE_WINDOW = 15  # 机读行查找窗口：首部计窗行上限（见 parse_machine_line）

def parse_machine_line(body, members=None):
    """members 为 derive_members 现算人员集合（计划层调用点必传）；None 时 valid_owner 退形状准入——只许无板/戳上下文的纯解析调用点（如单测直调）用。"""
    """PR 正文机读行：代次／执行人／审查者／验收人。

    在正文首部查找（2026-12-11 放宽，板行 4113 再放宽）：实测
    作者常把首行写成引用行（> 交件待审｜板行…）、或把机读字段分
    两行写（首行只有代次、审查者在第二行），只认首行会把合格机读
    行判缺、待审行漏建（PR #39/#45/#46）；模板多行首部前还有状态
    块与出处行，会把「审查者：pool」挤出旧 5 行窗（板行 4103
    裁定实证）。窗口改认首部至首个标题：只计非空、非状态块行，
    上限 MACHINE_LINE_WINDOW 行，空行与状态块不占窗；标题后正文
    提及仍不认，防后文随口提及的字段被误取（与
    gh.source.linked_issue_numbers 的保守口径分工不同：那边是机械
    关单的关联判据，仍只认首行）。逐行剥引用前缀后拼接查找，
    字段可跨行分布。
    状态块行不参与查找（B1，ops#83）：文员自己维护的 M11 状态块
    在正文最上方、机读行随其后，块叙事里随口写的字段不许误认；
    首部判据与 bookkeep 共用（状态块解析 parse_block_line 同在本节）——可解析的状态块行、及形似块（>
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
        if parse_block_line(stripped) is not None:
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
        # 模板形态作者识别以 Agent 行为准：无「执行人：」字段时取首部 `Agent: baiN`，使自审判据与身份归属有据。
        m = re.search(r"(?m)^\s*Agent\s*[:：]\s*("
                      + MEMBER_SHAPE + r")\b", head)
        out["author"] = m.group(1) if m else None
    if not out["gen"]:
        # 代次回退认裸 gen=N（无「代次：」前缀的「板行 N gen=G」写法）。
        m = re.search(r"\bgen=(\d+)\b", head)
        out["gen"] = m.group(1) if m else None
    # 有效机读行：审查者必填，且审查者不许是执行人（自审无效，见规范 CR 节）。审查者须在成员集合内：计划层传 derive_members 现算集合，新人自动入集。
    # 「审查者：pool」是池审占位、明示恒有效（不靠valid_owner 的行 owner 语义偶然放行）：它只声明审查义务进池，实际 approver 身份由 verdict 链逐头核对
    # （derive.verdict_chain），占位不替代任何人的 approve。
    out["valid"] = (bool(out["reviewer"])
                   and (out["reviewer"] == "pool"
                        or valid_owner(out["reviewer"], members))
                   and out["reviewer"] != out["author"])
    return out

def parse_signer(body):
    """评论署名：团队惯例以 [代号] 开头（如 [bai2 一审·打回]）。登录名全队同一账号，不可用。"""
    m = SIGNER_RE.search(body or "")
    return m.group(1) if m else None

# ----------：返工交件门（在途新头不触发复审/不计轮） ----------

REREVIEW_REQUEST_MARKS = ("请复审", "请求复审", "返工交件", "交件请复审",
                          "rework 回执", "rework回执", "返工回执")

def parse_rework_done(body):
    """单条评论正文是否带返工完成标记：标记集 REREVIEW_REQUEST_MARKS 唯一正本，与文员返工交件门
    （_author_rereview_request）共用同一判读入口，不各写一份。去引用行/围栏代码块（clean_body）与行内代码后判读，引用他人回执、贴模板不触发；ASCII 标记不分大
    小写。本函数只判标记在不在，作者身份与时序（须作者本人、晚于打回verdict）由 derive.rework_done_signal 核——信号只触发re-review 呈现，不产生
    approve/merge-ready。"""
    text = _INLINE_CODE_RE.sub(" ", clean_body(body)).lower()
    return any(m in text for m in REREVIEW_REQUEST_MARKS)

_SUSPENDED_REVIEW_TITLE_RE = re.compile(
    r"^\[\s*(" + MEMBER_SHAPE + r")[^\]]*\]\s*"
    r"挂起续审（非\s*verdict）")
_SUSPENDED_REVIEW_HEAD_RE = re.compile(
    r"所审头\s*[:：]\s*([0-9a-f]{7,40})\b")

def parse_suspended_review(body):
    """单条评论是否为挂起续审帖：审查者审毕当前头
    但因冲突等原因挂起、等作者推新头续审，非 verdict。形态
    严格锚定实证帖式（九帖）：
    首个非空行须为「[baiN] 挂起续审（非 verdict）…」且首部
    五个非空行内带「所审头：<sha>」。引用行/围栏代码块先经
    clean_body 剥除，引用他人挂起帖、句中提及、贴模板不触发；
    无绑头不认（判不准不抑制派生）。返回 {"head_sha": ...}
    或 None；署名身份由调用方同 verdict 口径解析
    （resolve_identity/identity_clues），作者/推头者自挂与
    时序核在 derive.suspended_review_signal。"""
    lines = [ln.strip() for ln in clean_body(body).splitlines()
             if ln.strip()]
    if not lines or not _SUSPENDED_REVIEW_TITLE_RE.match(lines[0]):
        return None
    for ln in lines[:5]:
        m = _SUSPENDED_REVIEW_HEAD_RE.search(ln)
        if m:
            return {"head_sha": m.group(1)}
    return None

# 状态块行：> 叙事 ｜ （多行以、/空格分隔）[｜ 轮次：1/3][｜ 额外字段…]
# 兼容旧式「活板行：」「板行 」、半角竖线、「板行 无」（render
# 自产形态须能认回）、尾随额外字段（保留原样不吞）；维护时统一成新式。
_BLOCK_RE = re.compile(
    r"^>\s*(?P<narrative>.+?)\s*[｜|]\s*(?:活板行|板行)\s*[:：]?\s*"
    r"(?P<ids>无|#?\d+(?:[\s、,，]+#?\d+)*)"
    r"(?:\s*[｜|]\s*轮次\s*[:：]\s*(?P<used>\d+)\s*/\s*(?P<limit>\d+))?"
    r"(?:\s*[｜|]\s*(?P<extra>.+?))?\s*$")

def parse_block_line(line):
    """单行若为状态块 -> {narrative, ids, used, extra}，否则 None。"""
    m = _BLOCK_RE.match((line or "").strip())
    if not m:
        return None
    ids = [] if m.group("ids") == "无" else \
        [int(x) for x in re.findall(r"\d+", m.group("ids"))]
    used = int(m.group("used")) if m.group("used") else None
    extra = (m.group("extra") or "").strip()
    if used is None and extra:
        # 轮次栏写在尾随字段之后时提取出来，避免维护后出现双轮次栏
        m2 = re.search(r"(?:^|[｜|])\s*轮次\s*[:：]\s*(\d+)\s*/\s*\d+\s*",
                       extra)
        if m2:
            used = int(m2.group(1))
            extra = (extra[:m2.start()] + extra[m2.end():]).strip(" ｜|")
    return {"narrative": m.group("narrative").strip(), "ids": ids,
            "used": used, "extra": extra}

# ---- 只读快照----

def snapshot_clone_dir():
    return default_clone_dir()

def _stamp_from_raw(epoch, raw):
    """read_board_state 的 (epoch, raw 字符串 dict) -> parse_stamp
    同形状 dict（eligible/quota_numbers 的输入口径）。"""
    def _int(v):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return None

    reset_at = None
    rv = (raw or {}).get("reset_at")
    if rv and rv != "unknown":
        try:
            reset_at = int(datetime.strptime(
                rv, "%Y-%m-%d %H:%M JST").replace(
                    tzinfo=JST).timestamp())
        except ValueError:
            reset_at = None
    return {"epoch": epoch, "used_pct": _int((raw or {}).get("used_pct")),
            "quota_rem": _int((raw or {}).get("quota_rem")),
            "reset_at": reset_at,
            "team_ver": (raw or {}).get("team_ver"),
            "brief_ver": (raw or {}).get("brief_ver"),
            "round_gap": (raw or {}).get("round_gap"),
            "raw": raw or {}}

def board_snapshot():
    """当前板只读快照 dict：
    rows（活板行）、archived_rows（归档行，带 archived=True）、
    all_rows、stamps（schema 形状 {代号: parsed}）、stamp_epochs、
    stamp_meta、archived_ids、bad_files、members（现算人员集合）。"""
    clone = snapshot_clone_dir()
    state = read_board_state(clone)
    rows = state["rows"]
    stamp_epochs = state["stamps"]
    stamp_meta = state["stamp_meta"]
    import archiveio
    arch = archiveio.load_archive_rows(clone)
    for r in arch:
        r["archived"] = True
    archived_ids = set(state["archived_ids"]) | {r["id"] for r in arch}
    stamps = {who: _stamp_from_raw(ep, stamp_meta.get(who, {}))
              for who, ep in stamp_epochs.items()}
    all_rows = list(rows) + arch
    return {
        "rows": rows,
        "archived_rows": arch,
        "all_rows": all_rows,
        "stamps": stamps,
        "stamp_epochs": stamp_epochs,
        "stamp_meta": stamp_meta,
        "archived_ids": archived_ids,
        "bad_files": list(state["bad_files"]),
        "members": derive_members(all_rows, stamps.keys()),
    }

# ---- 板 git 历史----

def _hist_git(clone, *args, timeout=120):
    try:
        r = subprocess.run(["git", "-C", clone] + list(args),
                           capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TimeoutError("schema git 超时（预算耗尽）")
    if r.returncode != 0:
        return ""
    return r.stdout

class _Batch:
    """常驻 git cat-file --batch 读 blob：一进程问答，免去逐次
    git show 的固定调用税（全量提取 85 秒里 96% 耗在那上面）。
    失败语义与 _git 一致：读不到返回 ""；进程异常退出则重开
    重试一次，再失败返回 ""。"""

    def __init__(self, clone):
        self.clone = clone
        self.proc = None
        self.buf = b""

    def _open(self):
        self._shut()
        self.proc = subprocess.Popen(
            ["git", "-C", self.clone, "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.buf = b""

    def _shut(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    def _fill(self, deadline):
        """select 等 cat-file 输出（deadline 强制， 返工）：
        到期抛 TimeoutError 不无限阻塞；EOF 抛 OSError。"""
        if deadline is not None:
            rem = deadline - time.monotonic()
            if rem <= 0 or not select.select(
                    [self.proc.stdout], [], [], rem)[0]:
                raise TimeoutError("schema 预算耗尽")
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        if not chunk:
            raise OSError("cat-file 输出截断")
        self.buf += chunk

    def _readline(self, deadline):
        while b"\n" not in self.buf:
            self._fill(deadline)
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def _read_exact(self, size, deadline):
        while len(self.buf) < size:
            self._fill(deadline)
        data, self.buf = self.buf[:size], self.buf[size:]
        return data

    def read(self, spec, deadline=None):
        """spec＝'<sha>:<path>'；不存在/失败返回 ""。deadline 到期
        抛 TimeoutError 并关进程防半截问答串话（不重试冒充）。"""
        for _try in range(2):
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self._open()
                self.proc.stdin.write((spec + "\n").encode("utf-8"))
                self.proc.stdin.flush()
                header = self._readline(deadline)
                if not header or header.endswith(" missing"):
                    return ""
                size = int(header.split(" ")[2])
                data = self._read_exact(size, deadline)
                self._read_exact(1, deadline)  # 内容尾部的 LF
                return data.decode("utf-8", "surrogateescape")
            except TimeoutError:
                self._shut()
                raise
            except (OSError, ValueError, IndexError):
                self._shut()
        return ""

_batches = {}

def _read_blob(clone, spec, deadline=None):
    batch = _batches.get(clone)
    if batch is None:
        batch = _batches[clone] = _Batch(clone)
    return batch.read(spec, deadline=deadline)

@atexit.register
def _shut_batches():
    for batch in _batches.values():
        batch._shut()

def _row_at(clone, sha, rid, deadline=None):
    """某提交时该行的内容（先活板路径后归档路径）；不存在返回 None。"""
    for path in (f"board/{rid}.tsv", f"board-archive/{rid}.tsv"):
        text = _read_blob(clone, f"{sha}:{path}", deadline=deadline)
        if text:
            rows = parse_board(text)
            if rows:
                return rows[0]
    return None

def row_versions(clone, rid, deadline=None):
    """该行全部版本 [(epoch, row|None)]，时刻升序。None＝该提交后
    文件不存在（删除点；归档是移动，删除点后通常紧跟归档版本）。
    deadline 为 time.monotonic 时刻（本地段预算）：
    git log 超时按剩余预算截断，逐版本读 blob 前核到期，
    到期抛 TimeoutError 不返回半截版本序列冒充完整。"""
    timeout = 120
    if deadline is not None:
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError("schema 预算耗尽")
        timeout = min(120, rem)
    # 版本源两路：main 历史（活板期＋迁移前归档期路径）与
    # archive 孤儿分支历史（迁移后归档期）。两路按
    # 时刻合并；迁移首版与迁移前末版内容相同，去连续重复版，
    # show/chain 呈现与迁移前逐例一致。
    seen_sha = set()
    entries = []
    for ref in ("HEAD", "origin/main",
                f"origin/{ARCHIVE_BRANCH}"):
        out = _hist_git(clone, "log", "--reverse",
                   "--format=%H %ct", ref, "--",
                   f"board/{rid}.tsv",
                   f"board-archive/{rid}.tsv", timeout=timeout)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) != 2 or parts[0] in seen_sha:
                continue
            seen_sha.add(parts[0])
            entries.append((int(parts[1]), parts[0]))
    entries.sort()
    versions = []
    for epoch, sha in entries:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("schema 预算耗尽")
        row = _row_at(clone, sha, rid)
        if versions and row is not None \
                and versions[-1][1] == row:
            continue
        versions.append((epoch, row))
    return versions

def transitions(versions):
    """版本序列 -> 转移序列：每项 {epoch, gen, state, owner,
    lease_until, dispatched（set/cleared/None）, changed（变化字段名）,
    present}。首个版本 changed 记为 ["created"]（或归档首现）。"""
    out = []
    prev = None
    for epoch, row in versions:
        if row is None:
            if prev is not None:
                out.append({"epoch": epoch, "gen": prev.get("gen"),
                            "state": prev.get("state"),
                            "owner": prev.get("owner"),
                            "lease_until": prev.get("lease_until"),
                            "dispatched": None, "changed": ["deleted"],
                            "present": False})
            prev = None
            continue
        meta = parse_meta(row.get("meta") or "")
        disp = "set" if meta.get("dispatched") else None
        if prev is None:
            changed = ["created"]
        else:
            changed = [k for k in ("state", "owner", "gen", "lease_until",
                                   "blocked_by", "kind", "ref", "title")
                       if row.get(k) != prev.get(k)]
            pmeta = parse_meta(prev.get("meta") or "")
            if bool(pmeta.get("dispatched")) != bool(meta.get("dispatched")):
                disp = "set" if meta.get("dispatched") else "cleared"
                changed.append("dispatched")
            elif meta.get("dispatched") and \
                    meta.get("dispatched") != pmeta.get("dispatched"):
                disp = "set"
                changed.append("dispatched")
        out.append({"epoch": epoch, "gen": row.get("gen"),
                    "state": row.get("state"), "owner": row.get("owner"),
                    "lease_until": row.get("lease_until"),
                    "dispatched": disp, "changed": changed,
                    "present": True})
        prev = row
    return out

def entered_at(versions):
    """当前 (state, owner) 组合的进入时刻（版本时间）：从最新版本
    往回走，组合不变则继续，变了即停，取该段最早版本的时刻。
    无版本或最新版本不存在（行已删）返回 None。"""
    if not versions:
        return None
    latest = versions[-1][1]
    if latest is None:
        return None
    combo = (latest.get("state"), latest.get("owner"))
    since = versions[-1][0]
    for epoch, row in reversed(versions[:-1]):
        if row is None or (row.get("state"), row.get("owner")) != combo:
            break
        since = epoch
    return since

FAST_TIMEOUT_SEC = 120  # 无 deadline 时单行上限（旧路 _git 120s 同口径）

def _log_lines(proc, deadline):
    """git log stdout 逐行（select 强制 deadline， 返工）：
    git 阻塞无输出时到期抛 TimeoutError，不靠逐行核时。"""
    buf = b""
    while True:
        if b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", "replace")
            continue
        rem = deadline - time.monotonic()
        if rem <= 0 or not select.select(
                [proc.stdout], [], [], rem)[0]:
            raise TimeoutError("schema 预算耗尽")
        chunk = os.read(proc.stdout.fileno(), 65536)
        if not chunk:
            if buf:
                yield buf.decode("utf-8", "replace")
            return
        buf += chunk

def entered_at_fast(clone, rid, deadline=None):
    """entered_at 等价快路：git log 最新往回流式走，
    (state, owner) 组合变化/删除点即停并终止 git，不再逐行
    --reverse 全史扫描＋逐版本读 blob（实测全史路每行约
    2.5s 与版本数无关，12 行即耗尽 ages 预算；快路只扫到
    组合段边界，近期行近乎零成本）。结果与
    entered_at(row_versions(...)) 逐行一致：最新版本不存在
    （删除点）或无版本返回 None。deadline 强制：git log 与
    cat-file 两处阻塞读均 select 等待、到期抛 TimeoutError
    不返回半截；无 deadline 时以 FAST_TIMEOUT_SEC 为上限，
    ages_for 不失去旧路 120s 封顶。"""
    if deadline is None:
        deadline = time.monotonic() + FAST_TIMEOUT_SEC
    if time.monotonic() >= deadline:
        raise TimeoutError("schema 预算耗尽")
    proc = subprocess.Popen(
        ["git", "-C", clone, "log", "--format=%H %ct", "--",
         f"board/{rid}.tsv", f"board-archive/{rid}.tsv"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    try:
        combo = since = None
        for line in _log_lines(proc, deadline):
            parts = line.split()
            if len(parts) != 2:
                continue
            sha, epoch = parts[0], int(parts[1])
            row = _row_at(clone, sha, rid, deadline=deadline)
            if combo is None:
                if row is None:
                    return None
                combo = (row.get("state"), row.get("owner"))
                since = epoch
                continue
            if row is None or \
                    (row.get("state"), row.get("owner")) != combo:
                break
            since = epoch
        return since
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()

def ages_for(clone, rids):
    """批量取版本进入时刻 {rid: epoch|None}（load/stuck 的年龄源）。
    只对需要年龄的行调用（在办/池 ready），不全板走。逐行
    entered_at_fast 最新往回流式走（实测 12 行
    全史路约 38s、快路约 5.5s；单次批量 git log --name-only
    反更慢约 11.6s、并行撞共享 cat-file 与 CPU，均不用），
    与全史路结果一致。"""
    return {rid: entered_at_fast(clone, rid) for rid in rids}

def ages_for_budget(clone, rids, deadline):
    """带预算的 ages_for（首审必改 2）：deadline 为
    time.monotonic() 时刻。返回 (ages, unfinished)：预算内算完
    的行 ages 为进入时刻（无版本 None），未算完的行 ages 为
    None 且列入 unfinished，调用方标 unknown 不当干净。"""
    ages, unfinished = {}, []
    for rid in rids:
        if unfinished or time.monotonic() >= deadline:
            ages[rid] = None
            unfinished.append(rid)
            continue
        try:
            ages[rid] = entered_at_fast(clone, rid,
                                        deadline=deadline)
        except TimeoutError:
            ages[rid] = None
            unfinished.append(rid)
    return ages, unfinished

def board_commits(clone):
    """全量走一遍板历史：生成 (epoch, sha, [(status, path), ...])，
    时刻升序。status 为 git name-status 的首字母（A/M/D/R/C）。
    stats_extract 的唯一历史入口（设计稿第 5 步）。"""
    # main 历史＋archive 分支历史合并：归档事件迁移
    # 后落在 archive 分支，统计口径不变。按时刻排序输出。
    commits = []
    seen_sha = set()
    for ref in ("HEAD", "origin/main",
                f"origin/{ARCHIVE_BRANCH}"):
        out = _hist_git(clone, "log", "--reverse",
                   "--format=COMMIT %H %ct", "--name-status",
                   ref, "--", "board", "board-archive")
        cur = None
        for line in out.splitlines():
            if line.startswith("COMMIT "):
                if cur is not None:
                    commits.append(cur)
                _c, sha, epoch = line.split()
                cur = (int(epoch), sha, [])
            elif line.strip() and cur is not None:
                parts = line.split("\t")
                status = parts[0][:1]
                path = parts[-1]
                if (path.startswith("board/") or
                        path.startswith("board-archive/")) \
                        and path.endswith(".tsv"):
                    cur[2].append((status, path))
        if cur is not None:
            commits.append(cur)
    commits.sort(key=lambda c: c[0])
    for epoch, sha, changes in commits:
        if sha in seen_sha:
            continue
        seen_sha.add(sha)
        yield epoch, sha, changes

def file_row_at(clone, sha, path):
    """某提交时某路径的行内容；不存在/解析不出返回 None。"""
    text = _read_blob(clone, f"{sha}:{path}")
    if not text:
        return None
    rows = parse_board(text)
    return rows[0] if rows else None
