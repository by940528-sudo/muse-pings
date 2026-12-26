#!/usr/bin/env python3
"""reststamp — REST 调用归因分类单点。

classify_call 判一次调用计不计数、归哪类；POOL_BY_LABEL
是凭据标签到账号池的登记表（member 与 clerk-pat 同绑
account 池，tssl-org 退出计数不登记）。
"""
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
    if isinstance(status,bool) or not isinstance(status,int) or not 100<=status<=599:
        return "quarantine", f"bad_status_{status!r}"
    if str(method or "").upper() not in _READ_METHODS+_WRITE_METHODS:
        return "quarantine", f"bad_method_{method!r}"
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
