#!/usr/bin/env python3
"""rules.mergeboard — 板行/登记面派生的合入正门判据单点。

纯判读层：输入 PR 事实、活板行、登记面解析结果与 verdict
链 approver，输出拦截缺环；team merge 正门共用。独立小
模块承接判据，derive/team 灰名单体量只许缩。
"""
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import teamlib  # noqa: E402 行形态/ref 判据单点


def _member_sort_key(name):
    m = re.fullmatch(r"bai(\d+)", name or "")
    return (0, int(m.group(1)), "") if m else (1, 0, name or "")

# 板行/登记面派生的合入正门：verdict_chain 的 big 只看改动面与
# PR 自声明，首审条件通过后另落的复核行、foundation 维护人
# 登记都不在链内，合入者以一般件（big=no）即可绕过未终局
# 复核与非维护人合入。本节判据只认板行与登记面事实，不认
# 合入者自报：同 PR 有未终局第二审/复核行即拦；改动面触
# foundation/（维护人提案路径）或同 PR 有首标记维护人行
# （标题首标记核心词属维护人行类，裁定
# 收窄：标题正文提及他行「维护人合入/维护人型」字样只是
# 提及、不派生分类）即维护人型，合入者须为登记维护人、
# 且维护人本人当前头
# approve 在链、且另有一名非合入者 approver（提案审查不
# 被维护人自审替代）。登记面文本由调用方现读
# <foundation>/README.md 首部「维护人：baiN」登记行喂入
# （maintainer_from_registration 解析，模板段的旧代号不认）；
# 登记取不到且板行亦无维护人行 owner 时判不准、fail-closed。
# 与维护人同步通道分工：该通道给维护人型合入附带 --sync-file 同步
# 通道，本节只拦「谁能合、何时能合」，不改同步通道。

_MAINTAINER_DECL_RE = re.compile(
    r"^\s*[-*]?\s*维护人\s*[:：]\s*(bai\d+)\b", re.M)
_MAINTAINER_ROW_CORES = frozenset(
    {"维护人合入", "维护人登记同步", "维护人登记", "维护人"})


def maintainer_from_registration(text):
    """登记面文本 -> 登记维护人代号或 None。只认行首
    「维护人：baiN」登记行（首个命中），正文模板里
    「审查者：baiN（维护人）」等旧模板字样不认——登记
    移交后模板未更新正是 登记移交实证的误认源。"""
    m = _MAINTAINER_DECL_RE.search(text or "")
    return m.group(1) if m else None


def foundation_dirs(changed_files):
    """改动文件 -> 触及的 foundation 目录集合（排序列表）。
    任一路径段为 foundation 即维护人提案面（含 schemas/
    等子目录）；清单取不到（None）返回 None 表示判不准，
    调用方不得当作未触。"""
    if changed_files is None:
        return None
    out = set()
    for f in changed_files or []:
        segs = str(f).split("/")
        if "foundation" in segs[:-1]:
            out.add("/".join(segs[:segs.index("foundation") + 1]))
    return sorted(out)


def pr_board_rows(pr, board):
    """同 PR 板行：ref 归一相等，或标题首个仓引用即该 PR
    （短名/全名/别名，注册表派生）。复核/维护人行
    的 ref 常挂实施单而标题写 PR 引用，只认
    ref 会漏掉正是实证形态；裸 PR #N 不认（跨仓歧义）。
    例外（堆叠下游与跨仓提及实证，出处见 rules.registry）：
    标题首个仓引用（不限同仓）是行主体、其后引用只是
    关系说明。行 ref 指向他 PR（同仓堆叠下游，或跨仓
    待审行）且标题首引即该他 PR 时，后续提及本 PR 号
    不派生同 PR 行——否则下游等上游合入、上游等下游
    终局成循环门，跨仓同理误拦他仓 PR 合入。ref 单看
    分不清关联单与他 PR（同号段），故以标题首引定
    主体：首引即本 PR 时照旧派生（ref 挂关联单形态），
    ref 挂他仓单亦照旧。"""
    pr = pr or {}
    repo = str(pr.get("repo") or "").rsplit("/", 1)[-1]
    num = pr.get("number")
    if not repo or not num:
        return []
    norm = teamlib.normalize_ref(teamlib.make_ref(repo, num))
    token_map = teamlib.schema.repo_token_map()
    mention_re = re.compile(
        r"(?<![\w.-])("
        + "|".join(re.escape(t) for t in
                   sorted(token_map, key=len, reverse=True))
        + r")#(\d+)(?!\d)", re.I) if token_map else None
    out = []
    for r in board or []:
        if teamlib.normalize_ref(r.get("ref") or "") == norm:
            out.append(r)
            continue
        # 标题首个仓引用定行主体：首引他仓/他号时本 PR
        # 只是后续关系提及，不派生（堆叠下游与跨仓
        # 提及形态）。
        m = mention_re.search(r.get("title") or "") \
            if mention_re else None
        if m and (f"{token_map[m.group(1).lower()]}"
                  f"#{int(m.group(2))}") == norm:
            out.append(r)
    return out


def trace_approvers_consistent(chain, trace, require_prefix=True):
    """merge-trace approvers 与现查 verdict 链是否相符
    （三枚同头 approve、trace 只记前两名曾被对账误判违规
    落 decide）。trace 由 team merge 按合入时
    快照链写（merge_trace_line 记全快照 approvers），快照
    滞后于超额 approve 时 trace 天然是链的子集——超额
    approve 是加审不是跳审，不判违规。相符条件：trace
    approvers 全在链内（子集，含链外名字＝痕迹伪造/串件，
    不符）；require_prefix 时另须覆盖链前 need 名（大件
    首审+第二审、一般件首审）且合入者在 trace 内——只记
    子集但缺必需审者（如大件 trace 只有首审）仍不符。
    豁免合入链可不齐，调用方传 require_prefix=False 只核
    子集。"""
    if not trace:
        return False
    chain_approvers = list(chain.get("approvers") or [])
    trace_approvers = list(trace.get("approvers") or [])
    if not set(trace_approvers) <= set(chain_approvers):
        return False
    if not require_prefix:
        return True
    need = chain.get("need") or (2 if chain.get("big") else 1)
    if len(chain_approvers) < need:
        return False
    return (set(chain_approvers[:need]) <= set(trace_approvers)
            and trace.get("merger") in trace_approvers)


def maintainer_classification(pr, board):
    """维护人型分类单点（合入正门与 derive 派生面共用）：
    foundation 改动面或同 PR 首标记维护人行（done 行仍
    派生分类、archived 解除）即维护人型。maintainers＝
    维护人行 owner 集合（登记面现读结果由正门调用方
    覆盖，派生面无登记面事实时以此兜底）；
    live_maintainer_rows＝未终局维护人行（义务已由该行
    承接，派生面不得再向 approver 派不可执行合入义务）。
    board=None（板面未知）时行集为空、只认改动面。"""
    rows = [] if board is None else pr_board_rows(pr, board)
    maintainer_rows = [
        r for r in rows
        if r.get("state") != "archived"
        and teamlib.leading_mark_core(r.get("title") or "")
        in _MAINTAINER_ROW_CORES]
    fdirs = foundation_dirs((pr or {}).get("changed_files", []))
    return {
        "maintainer_type": bool(fdirs) or bool(maintainer_rows),
        "maintainer_rows": maintainer_rows,
        "live_maintainer_rows": [
            r for r in maintainer_rows
            if r.get("state") not in ("done", "archived")],
        "maintainers": sorted(
            {r.get("owner") for r in maintainer_rows
             if re.fullmatch(r"bai\d+", r.get("owner") or "")},
            key=_member_sort_key),
        "foundation_dirs": fdirs,
    }


def merge_ready_routing(pr, board, ref, approvers,
                        verdict_value, verdict_by, author,
                        second_excluded=()):
    """终审成立时合入义务路由：维护人型 PR 合入正门只认
    登记维护人，派生面同走 maintainer_classification
    单点判型，不向非维护人 approver 派正门必拒的合入
    义务。返回 None＝普通型（调用方按 approver 派
    merge-ready 不变）；dict 带 note＝既有未结维护人行
    承接、抑制派生（维护人义务不丢失）；其余 dict 为
    _ob 义务参数（改派维护人／维护人认不出进池待登记
    维护人、approver 不可认领／仅维护人 approve 缺非
    合入者 approver 改派第二审）。"""
    cls = maintainer_classification(pr, board)
    if not cls["maintainer_type"]:
        return None
    if cls["live_maintainer_rows"]:
        live = cls["live_maintainer_rows"][0]
        return {"note": (
            f"{ref} 维护人型 PR：合入义务由未结维护人行 "
            f"{live.get('id')}"
            f"（owner={live.get('owner') or 'pool'}）承接，"
            f"不向 approver {'、'.join(approvers)} 派合入"
            "义务（team merge 维护人门必拒非维护人）")}
    verdict = f"verdict {verdict_value} by {verdict_by}"
    if not cls["maintainers"]:
        return {
            "pool": True, "subtype": "merge-ready",
            "excluded": [x for x in [author,
                                     (pr or {}).get(
                                         "head_pusher") or ""]
                         + list(approvers) if x],
            "evidence": (
                f"维护人型 PR {verdict}，派生面无维护人行"
                "可认维护人：合入义务待登记维护人执行"
                "（非维护人 approver 合入正门必拒，不进 "
                "approver 收件箱、不可认领；已 approve "
                "的登记维护人可直接 team merge）"),
            "command": (
                "登记维护人认领后核登记面，先落 /verdict "
                "approve@当前头（如未落），再跑 team "
                f"merge {ref} 合入目标分支")}
    merger = next((m for m in cls["maintainers"]
                   if m in approvers), cls["maintainers"][0])
    if merger in approvers and not [
            a for a in approvers if a != merger]:
        return {
            "pool": True, "subtype": "second-review",
            "excluded": list(second_excluded),
            "evidence": (
                f"维护人型 PR 仅维护人 {merger} approve："
                "维护人自审不替代提案审查，待非合入者 "
                "approver"),
            "command": (
                f"team claim {ref} 认领复核后审当前头并 "
                "/verdict 落痕，通过后由维护人 team "
                "merge 合入")}
    return {
        "assignee": merger, "subtype": "merge-ready",
        "evidence": (
            f"维护人型 PR {verdict}，合入义务归维护人 "
            f"{merger}（非维护人 approver 合入正门必拒，"
            "不派 approver）"),
        "command": (
            f"维护人跑 team merge {ref} 合入目标分支"
            "（正门机械核 verdict 链并删源分支读回）"
            if merger in approvers else
            "维护人先落 /verdict approve@当前头，再跑 "
            f"team merge {ref} 合入目标分支（正门机械核 "
            "verdict 链并删源分支读回）")}


def second_review_rows(rows, pr):
    """同 PR 未终局第二审/复核行：同 PR 判据与合入正门
    共用 pr_board_rows（ref 归一相等，或标题首个仓引用
    即该 PR；首引他仓/他号时后续提及不派生）——
    手工复核行 ref 常挂关联单、标题写 PR 号，
    只认 ref 会漏认覆盖行、派生多余二审义务。"""
    return [r for r in pr_board_rows(pr, rows or [])
            if r.get("state") not in ("done", "archived")
            and teamlib.is_second_review_row(r)]

def merge_board_gate(pr, board, merger=None, registrations=None,
                     approvers=None):
    """板行/登记面派生合入拦截。registrations
    ＝{foundation 目录: 登记维护人代号或 None（取不到）}，
    调用方现读登记面喂入；approvers＝verdict_chain 当前头
    适格 approver 列表。返回 dict：ok/missing（逐项缺环）/
    pending_second（未终局复核行 id）/maintainer_type/
    maintainers/foundation_dirs/derived_big（板行派生大件：
    有待复核或维护人型即 True，痕迹 big 不再自报 no）。"""
    pr = pr or {}
    board_unknown = board is None
    rows = [] if board_unknown else pr_board_rows(pr, board)
    live = [r for r in rows
            if r.get("state") not in ("done", "archived")]
    pending_second = [r for r in live
                      if teamlib.is_second_review_row(r)]
    # 维护人行只认首标记（6604 收窄）：标题提及他行字样
    # 不触发。done 行仍派生分类（与复核行 derived_big 不
    # 回落同理，done 不得洗掉维护人型），其 owner 进下方
    # 维护人集合兜底，done 后登记判定不死锁；archived
    # 行随归档清板解除派生。分类走 maintainer_
    # classification 单点（derive 派生面共用）。
    _cls = maintainer_classification(pr, board)
    fdirs = _cls["foundation_dirs"]
    maintainer_type = _cls["maintainer_type"]
    missing = []
    if board_unknown:
        missing.append(
            "板面未知（活板读不到或有坏行文件被排除）："
            "待复核/维护人行不可见，派生门 fail-closed，"
            "板面可读后重跑（不以空板放行）")
    for r in pending_second:
        missing.append(
            f"同 PR 待复核板行 {r.get('id')} 未终局"
            f"（owner={r.get('owner') or 'pool'} "
            f"state={r.get('state') or '?'}）：双审由板行派生，"
            "复核行办结前不得以一般件一审合入")
    maintainers = []
    if maintainer_type:
        reg = [v for v in (registrations or {}).values() if v]
        if reg:
            maintainers = sorted(set(reg),
                                 key=_member_sort_key)
        else:
            maintainers = _cls["maintainers"]
        if fdirs is None:
            missing.append(
                "改动文件清单未取全，foundation 维护人型与否"
                "判不准：拒绝合入，清单取全后重跑")
        if registrations is not None and fdirs and any(
                not (registrations or {}).get(d) for d in fdirs):
            missing.append(
                "foundation 登记面（README 维护人登记行）"
                "未取到，登记维护人判不准：拒绝合入，"
                "登记面可读后重跑（不以板行旧 owner 猜）")
        if not maintainers:
            missing.append(
                "维护人型合入（foundation 提案面/维护人合入行）"
                "但登记维护人判不准（登记面未取到且无维护人行"
                " owner）：拒绝合入，核登记面后重跑")
        elif merger and merger not in maintainers:
            missing.append(
                f"维护人型合入须登记维护人"
                f" {'、'.join(maintainers)} 执行，合入者 "
                f"{merger} 不是登记维护人（登记面/板行派生，"
                "不认自报）")
        if merger and approvers is not None:
            if merger not in approvers:
                missing.append(
                    f"维护人 {merger} 当前头 approve 不在 "
                    "verdict 链：维护人先落 /verdict approve@"
                    "当前头再 team merge（可带 --sync-file "
                    "同步登记文件）")
            if not [a for a in approvers if a != merger]:
                missing.append(
                    "维护人型合入缺非合入者 approver：提案须"
                    "先经他人审查 approve，维护人自审不替代")
    return {"ok": not missing, "missing": missing,
            "pending_second": [r.get("id")
                               for r in pending_second],
            "maintainer_type": maintainer_type,
            "maintainers": maintainers,
            "foundation_dirs": fdirs or [],
            # 复核行含 done 即派生大件：办结后不回落
            # big=no，双审绑新头（bai15 首审必改 3）。
            "derived_big": bool(
                board_unknown or maintainer_type or any(
                    teamlib.is_second_review_row(r)
                    for r in rows))}



# 直落豁免机读标记：用户亲令下由 bai0 直接合入、未走
# team merge 正门时，正门痕迹行无从产生，对账只看 verdict
# 链会把已授权的直落误派成违规决断。标记是独立机读行，
# 可写在 PR 正文（作者须为 bai0，声明与作者同源）或
# merge commit message（合入者控制合入文本，作者不限）：
#   merge-exempt: exempt=user-direct basis=<依据指针> merger=bai0
# 可选 head=<合入头 sha 前缀> 绑头，写了就须与合入头相符。
# 类型与依据指针判据复用 derive 单点，不另写一份；标记
# 缺字段、类型未知、指针不合式、merger 非 bai0、绑头不符、
# 多处标记互相冲突，一律不豁免且专判缺环，无标记的跳审
# 照旧由对账派生决断。非 bai0 的用户直达豁免仍走
# team merge 正门痕迹，本标记只覆盖 bai0 直落这一类。
_MARKER_LINE_RE = re.compile(r"^\s*merge-exempt:\s*(.*?)\s*$", re.M)
_MARKER_KEYS = ("exempt", "basis", "merger", "head")


def merge_exempt_marker_line(basis, merger="bai0", head=None,
                             exempt="user-direct"):
    """直落豁免机读行（生产者与对账共用同一形态）。"""
    line = (f"merge-exempt: exempt={exempt} basis={basis} "
            f"merger={merger}")
    if head:
        line += f" head={head}"
    return line


_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_PLACEHOLDER_RE = re.compile(r"<[^>]+>|\[[^\]]*=[^\]]*\]")


def _strip_fenced_blocks(text):
    """去掉围栏代码块：块内是形态示例，不是声明本体。"""
    kept, fence = [], None
    for line in (text or "").splitlines():
        m = _FENCE_RE.match(line)
        if fence is None and m:
            fence = m.group(1)[0]
            continue
        if fence is not None:
            if m and m.group(1)[0] == fence:
                fence = None
            continue
        kept.append(line)
    return "\n".join(kept)


def _parse_exempt_markers(text, source):
    markers = []
    for m in _MARKER_LINE_RE.finditer(
            _strip_fenced_blocks(text)):
        if _PLACEHOLDER_RE.search(m.group(1)):
            continue  # 占位符模板行是示例，不是声明
        marker = {"source": source, "exempt": None, "basis": None,
                  "merger": None, "head": None, "malformed": ""}
        for token in m.group(1).split():
            key, sep, value = token.partition("=")
            if not sep or key not in _MARKER_KEYS or not value:
                marker["malformed"] = token
                break
            if marker[key] is not None:
                marker["malformed"] = token
                break
            marker[key] = value
        markers.append(marker)
    return markers


def direct_merge_exempt(pr_body, merge_message, author, head):
    """直落豁免标记判读单点：返回 (valid, 缺环说明, 标记)。

    无标记时 valid=False 且说明为空（常规对账路径不变）；
    有标记但不合式时说明专判缺环，供对账证据引用，不与
    无标记混同。"""
    import derive as _derive
    markers = (_parse_exempt_markers(merge_message, "merge-commit")
               + _parse_exempt_markers(pr_body, "pr-body"))
    if not markers:
        return False, "", None
    marker = markers[0]
    shapes = {(m["exempt"], m["basis"], m["merger"], m["head"],
               m["malformed"]) for m in markers}
    if len(shapes) > 1:
        return False, ("直落豁免标记多处冲突（PR 正文与 merge "
                       "commit 标记不一致），不豁免"), marker
    if marker["malformed"]:
        return False, (f"直落豁免标记不合式（字段 "
                       f"{marker['malformed']}），不豁免"), marker
    if marker["exempt"] not in _derive.MERGE_EXEMPT_TYPES:
        return False, (f"直落豁免标记类型 {marker['exempt']} "
                       "未知，不豁免"), marker
    if not _derive.exempt_basis_ok(marker["basis"]):
        return False, ("直落豁免标记缺依据指针（basis 缺位或"
                       "不合式），不豁免"), marker
    if marker["merger"] != "bai0":
        return False, (f"直落豁免标记 merger={marker['merger']} "
                       "非 bai0，不豁免（非 bai0 用户直达走 "
                       "team merge 正门痕迹）"), marker
    if marker["head"] and not (head or "").startswith(
            marker["head"]):
        return False, (f"直落豁免标记头 {marker['head'][:8]} "
                       f"与合入头 {(head or '')[:8]} 不符，"
                       "不豁免"), marker
    if all(m["source"] == "pr-body" for m in markers) \
            and author != "bai0":
        return False, (f"PR 正文直落豁免标记作者 {author or '未知'} "
                       "非 bai0，不豁免（他作者 PR 由 bai0 "
                       "直落时标记写 merge commit）"), marker
    return True, "", marker
