#!/usr/bin/env python3
"""selfmerge — 解冲突自合判据单点。

旧头 approve 链齐、仅因目标前进致冲突时，解冲突者经
team merge --self-merge-conflict --old-head <旧头> 自合；
等价核机械通过才放行，核不准 fail-closed 回复审。正门
（写）与文员对账（读）同调本模块，不各写一份判据。
出处见 rules.registry 的 criterion:old_head_chain。
"""
import hashlib
import re
from collections import Counter
from urllib.parse import quote, unquote

import derive as _derive

SELF_MERGE_KIND = "conflict-resolution"

# 白名单偏差允许清单：只许文档、生成物、生成索引与版号类
# 非可执行文件。可执行文件、配置与规则文件偏差一律拒绝
# 回复审——声明白名单不得放行代码语义拼合。
_DOC_EXTS = frozenset({".md", ".markdown", ".rst", ".adoc"})
_VERSION_BASENAMES = frozenset({
    "VERSION", "CHANGELOG", "LICENSE", "NOTICE", "AUTHORS"})
_GENERATED_SEGMENTS = frozenset({"generated", "__generated__"})


def whitelistable(path):
    """路径是否可作白名单偏差文件（允许清单口径）。

    文档扩展名、生成物标记（_bundled/.generated./生成目录）、
    生成索引（INDEX 文档）、版号/登记类固定名可放行；隐藏
    文件、.github 下文件、无扩展名可执行文件、配置与规则
    文件（json/yaml/toml 等）一律不可。"""
    p = str(path or "")
    if not p or p.startswith("/") or ".." in p.split("/"):
        return False
    segs = p.split("/")
    base = segs[-1]
    if ".github" in segs or base.startswith("."):
        return False
    if "_bundled" in p or ".generated." in base:
        return True
    if _GENERATED_SEGMENTS & set(segs[:-1]):
        return True
    if base in _VERSION_BASENAMES:
        return True
    ext = "." + base.rsplit(".", 1)[-1].lower() \
        if "." in base else ""
    return ext in _DOC_EXTS


def old_head_chain(pr, old_head, old_pusher=""):
    """旧头 approve 链核：verdict 绑旧头、末次 changes 之后
    适格 approver（非作者/非旧头推头者）数须达 need（大件
    双人）。old_head 须为全 sha 或长于 verdict 绑头缩写，
    否则绑头匹配不成立（fail-closed）。返回
    dict(ok/approvers/need/big/missing)。"""
    pr = dict(pr or {})
    big, big_reason = _derive.big_change(pr)
    need = 2 if big else 1
    author = pr.get("author") or ""
    missing = []
    if big is None:
        missing.append(big_reason)
    if pr.get("machine_line_valid") is False:
        missing.append("PR 正文缺有效机读行，自合不放行")
    if pr.get("verdicts") is None:
        missing.append("verdict 事实未取到")
    verdicts = [v for v in pr.get("verdicts") or []
                if (v.get("head_sha") or "")
                and old_head.startswith(v["head_sha"])]
    verdicts.sort(
        key=lambda x: _derive.parse_time(x.get("at")) or 0)
    last_changes = None
    for i, v in enumerate(verdicts):
        if v.get("value") == "changes":
            last_changes = i
    approvers = []
    for v in verdicts[(last_changes + 1)
                      if last_changes is not None else 0:]:
        if v.get("value") not in ("approve", "approve-final"):
            continue
        by = v.get("by") or ""
        if by and by not in (author, old_pusher) \
                and by not in approvers:
            approvers.append(by)
    if verdicts and verdicts[-1].get("value") == "changes":
        missing.append("旧头最新 verdict=changes，无适格 approve 链")
    elif len(approvers) < need:
        missing.append(
            f"旧头适格 approve 不足（须 {need} 名，当前 "
            f"{'、'.join(approvers) or '无'}）：无旧头 approve "
            "链不许自合，回复审")
    return {"ok": not missing, "approvers": approvers,
            "need": need, "big": big, "big_reason": big_reason,
            "missing": missing}


def _patch_lines(patch):
    """unified diff -> (增行 Counter, 删行 Counter)，去行号
    与上下文、去尾空白（patch-id 口径归一）。"""
    added, removed = Counter(), Counter()
    for line in (patch or "").splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added[line[1:].rstrip()] += 1
        elif line.startswith("-"):
            removed[line[1:].rstrip()] += 1
    return added, removed


def diff_equiv(old_files, new_files, whitelist=()):
    """新旧 diff 等价核：逐文件增删行归一化等价；偏差只许
    落在声明的白名单文件且该文件在允许清单内（文档/生成
    物/生成索引/版号类），可执行与配置/规则文件偏差即使
    声明也拒绝。files 为 compare API 形状
    [{filename, patch}]；patch 缺位（二进制/截断）记偏差
    fail-closed。返回 dict(ok/deviations/whitelisted)。"""
    def norm(files):
        out = {}
        for f in files or []:
            name = f.get("filename") or ""
            out[name] = (_patch_lines(f.get("patch"))
                         if f.get("patch") is not None else None)
        return out
    old, new = norm(old_files), norm(new_files)
    whitelist = set(whitelist or ())
    deviations, whitelisted = [], []
    for name in sorted(set(old) | set(new)):
        if old.get(name) == new.get(name) \
                and old.get(name) is not None:
            continue
        if name in whitelist and whitelistable(name):
            whitelisted.append(name)
        else:
            deviations.append(name)
    return {"ok": not deviations, "deviations": deviations,
            "whitelisted": whitelisted}


def ready_missing(ready):
    """自合就绪硬门：结构化取 pr_ready_verdict 的
    blockers/unknowns，只剔除当前头 verdict 链项（自合以
    旧头链替代），其余逐项保留——checks 红灯/pending/读
    不到、draft、mergeable_state=blocked/unstable 等非
    verdict 卡点照拦，不以 summary 子串判读。"""
    ready = ready or {}
    if ready.get("kind") in ("merged", "closed"):
        return [ready.get("summary") or "PR 非 open，不许自合"]
    out = []
    for item in list(ready.get("blockers") or []) \
            + list(ready.get("unknowns") or []):
        text = str(item)
        if text.startswith("verdict 链：") \
                or text.startswith("verdict 链未核实"):
            continue
        if text not in out:
            out.append(text)
    return out


def encode_whitelist(paths):
    """白名单清单进 merge-trace 的编码：逐项百分号编码后
    逗号连接，空清单写 '-' 占位（字段不缺位）。"""
    paths = [str(p) for p in paths or [] if str(p)]
    if not paths:
        return "-"
    return ",".join(quote(p, safe="/._-") for p in paths)


def decode_whitelist(text):
    """encode_whitelist 的逆：'-' 为空清单，缺位为 None
    （与空清单区分，对账据此判痕迹缺环）。"""
    if text is None:
        return None
    if text == "-":
        return []
    return [unquote(p) for p in text.split(",") if p]


def self_merge_trace_valid(trace):
    """自合痕迹完整性：类型已知、old_head 为全 sha、
    equiv=pass、白名单清单字段在位、旧头推头者字段在位
    （'-' 表示推头者身份未识别，与缺位区分）。无
    self_merge 字段 valid=False 说明空（常规合入）。"""
    if not trace or not trace.get("self_merge"):
        return False, ""
    if trace["self_merge"] != SELF_MERGE_KIND:
        return False, ("merge-trace self_merge 类型 "
                       f"{trace['self_merge']} 未知")
    if not re.fullmatch(r"[0-9a-f]{40}",
                        trace.get("old_head") or ""):
        return False, "merge-trace 自合 old_head 非全 sha"
    if trace.get("equiv") != "pass":
        return False, ("merge-trace 自合 equiv 非 pass"
                       "（等价核未通过不得自合）")
    if trace.get("whitelist") is None:
        return False, "merge-trace 自合缺 whitelist 清单字段"
    if trace.get("old_pusher") is None:
        return False, "merge-trace 自合缺 old_pusher 字段"
    return True, ""


def self_merge_sampled(repo, number, whitelisted=()):
    """抽查判据：sha256(<仓>#<PR号>) mod 3 == 0，或带白名单
    偏差全数抽查。"""
    if whitelisted:
        return True
    h = hashlib.sha256(f"{repo}#{number}".encode()).hexdigest()
    return int(h, 16) % 3 == 0


_DECL_RE = re.compile(
    r"^self-merge-declaration:\s*old_head=([0-9a-f]{40})\s+"
    r"new_head=([0-9a-f]{40})\s+target_head=([0-9a-f]{40})\s+"
    r"whitelist=(\S+)\s*$", re.M)


def declaration_gap(bodies, old_head, new_head, whitelisted):
    """自合声明帖机械核：评论中须有声明机读行，旧头/新头
    与实况相符、白名单清单与等价核偏差清单一致，且同帖
    含冲突文件逐项处置与检查证据段。齐返回空串，缺环
    返回说明（正门拒绝、对账落 decide 同口径）。"""
    want = sorted(whitelisted or [])
    for body in bodies or []:
        m = _DECL_RE.search(body or "")
        if not m:
            continue
        if m.group(1) != old_head or m.group(2) != new_head:
            continue
        if sorted(decode_whitelist(m.group(4)) or []) != want:
            continue
        if "冲突文件" not in body or "检查证据" not in body:
            return ("自合声明帖缺冲突文件逐项处置或检查证据段"
                    "（声明须含旧头/新头/目标头/冲突文件清单"
                    "与逐项处置/白名单偏差清单/检查证据）")
        return ""
    return ("缺自合声明帖（须在 PR 评论发机读行 "
            "self-merge-declaration: old_head=<旧头全sha> "
            "new_head=<新头全sha> target_head=<目标头全sha> "
            "whitelist=<偏差清单逗号连接或 ->，并含冲突文件"
            "逐项处置与检查证据段）")
