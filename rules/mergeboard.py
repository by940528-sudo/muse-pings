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
# foundation/（维护人提案路径）或同 PR 有维护人合入行即
# 维护人型，合入者须为登记维护人、且维护人本人当前头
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
    """同 PR 板行：ref 归一相等，或标题含该 PR 的仓#号
    引用（短名/全名/别名，注册表派生）。复核/维护人行
    的 ref 常挂实施单而标题写 PR 引用，只认
    ref 会漏掉正是实证形态；裸 PR #N 不认（跨仓歧义）。"""
    pr = pr or {}
    repo = str(pr.get("repo") or "").rsplit("/", 1)[-1]
    num = pr.get("number")
    if not repo or not num:
        return []
    norm = teamlib.normalize_ref(teamlib.make_ref(repo, num))
    short = norm.split("#")[0]
    tokens = [t for t, s in teamlib.schema.repo_token_map().items()
              if s == short]
    title_re = re.compile(
        r"(?<![\w.-])(?:"
        + "|".join(re.escape(t) for t in
                   sorted(tokens, key=len, reverse=True))
        + r")#" + str(int(num)) + r"(?!\d)", re.I) if tokens else None
    out = []
    for r in board or []:
        if teamlib.normalize_ref(r.get("ref") or "") == norm:
            out.append(r)
        elif title_re and title_re.search(r.get("title") or ""):
            out.append(r)
    return out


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
    maintainer_rows = [
        r for r in live
        if teamlib.leading_mark_core(r.get("title") or "")
        in _MAINTAINER_ROW_CORES
        or "维护人合入" in (r.get("title") or "")]
    fdirs = foundation_dirs(pr.get("changed_files", []))
    maintainer_type = bool(fdirs) or bool(maintainer_rows) or any(
        "维护人合入" in (r.get("title") or "")
        or "维护人型" in (r.get("title") or "") for r in rows)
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
            maintainers = sorted(
                {r.get("owner") for r in maintainer_rows
                 if re.fullmatch(r"bai\d+",
                                 r.get("owner") or "")},
                key=_member_sort_key)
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

