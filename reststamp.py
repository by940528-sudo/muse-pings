#!/usr/bin/env python3
"""reststamp — 戳尾 gm 打点行形状单点（Git 监控切换裁定一）。

gm_segments 形如「core@<reset>:<凭据标签>|<类别>=<数>,...;...」，
只报自上次成功写戳以来的增量；gm_cum 为本机 members 累计
（只增不减，漏读中间戳差分校验）。旧 rest_* 行只由 schema
解析容忍忽略，生产者已删。

归因发射口径也只此一处：classify_call 判一次调用计不计数、
归哪类；POOL_BY_LABEL 是凭据标签到账号池的登记表（member 与
clerk-pat 同绑 account 池，tssl-org 退出计数不登记）。
"""


def format_gm_segments(segments):
    parts = []
    for seg in segments or []:
        reset = seg.get("reset")
        counts = seg.get("counts") or {}
        items = [f"{k}={int(counts[k])}" for k in sorted(counts)
                 if int(counts[k]) > 0]
        if reset is not None and items:
            parts.append(f"core@{int(reset)}:" + ",".join(items))
    return ";".join(parts)


def parse_gm_segments(text):
    """gm_segments 值 -> [{reset, counts}]；坏段跳过不崩。"""
    out = []
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part or "@" not in part or ":" not in part:
            continue
        head, _, rest = part.partition(":")
        _res, _, reset = head.rpartition("@")
        try:
            reset_i = int(reset)
        except ValueError:
            continue
        counts = {}
        for item in rest.split(","):
            k, _, v = item.strip().rpartition("=")
            if k and v.strip().isdigit() and int(v) > 0:
                counts[k] = counts.get(k, 0) + int(v)
        if counts:
            out.append({"reset": reset_i, "counts": counts})
    return out


def gm_stamp_lines(segments, gm_cum=None):
    cum = gm_cum if isinstance(gm_cum, int) else "unknown"
    lines = [f"gm_cum: {cum}"]
    text = format_gm_segments(segments)
    if text:
        lines.append(f"gm_segments: {text}")
    return lines


import urllib.parse

POOL_BY_LABEL = {"member": "account", "clerk-pat": "account"}
_READ_METHODS = ("GET", "HEAD")
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


def derive_category(method, path):
    """类别只由 (method, path) 定，规则按序首命中；永不返回
    unclassified（那是发射侧自身缺陷的保留类）。"""
    m = str(method or "").upper()
    p = urllib.parse.urlparse(str(path or "")).path.strip("/")
    segs = [x for x in p.split("/") if x]
    if m not in _READ_METHODS + _WRITE_METHODS or not segs:
        return "other"
    write = m in _WRITE_METHODS
    if segs[0] == "issues" or (
            len(segs) >= 4 and segs[0] == "repos"
            and segs[3] in ("issues", "pulls")):
        return "issues_pulls_write" if write else "issues_pulls_read"
    if segs[0] == "repos" or segs in (["user", "repos"],) or (
            len(segs) == 3 and segs[2] == "repos"
            and segs[0] in ("orgs", "users")):
        return "repo_write" if write else "repo_read"
    return "other_write" if write else "other_read"


def classify_call(method, path, status, resource=None):
    """判一次已完成调用值不值得计数戳：("count", 类别) /
    ("exclude", 理由) / ("quarantine", 理由)。只有 core 限额
    调用计数：/rate_limit、/search、/graphql、非 core 资源、
    304 不计数；无响应隔离（计没计未知，残差吸收，不猜）。"""
    if status is None or status == 0:
        return "quarantine", "no_response"
    p = urllib.parse.urlparse(str(path or "")).path.strip("/")
    segs = [x for x in p.split("/") if x]
    if segs[:1] == ["rate_limit"]:
        return "exclude", "rate_limit_read"
    if segs[:1] in (["search"], ["graphql"]):
        return "exclude", "separate_limit_bucket"
    if resource is not None and resource != "core":
        return "exclude", "non_core_resource"
    if status == 304:
        return "exclude", "not_modified_304"
    return "count", derive_category(method, path)
