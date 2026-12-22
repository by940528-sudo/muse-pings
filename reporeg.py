#!/usr/bin/env python3
"""reporeg — 仓注册表与 owner/auth 维度单点（事实层）。

团队仓与组织仓分开登记：组织仓只进 ref 解析与合入正门
（凭据按仓路由、base 只许注册 base，main 一 push 自动部署
生产为红线）；不进 REPO_NAMES，故不进 world 快照/xrepo
对账——文员凭据读不到组织仓，硬塞会每轮读不到并污染
对账（同 langrules 语言条目独立登记口径）。巡查逐 ref
状态面经 mergegate.ref_api 路由：成员机现读、无凭据面
消费成员机发布面 orgfacts（出处见 rules.registry）。
短名 tssl 避开仓名点号形态。schema 转出本模块名字，消费点
签名不变（同 langrules/reststamp 先例）。
"""
import re

ACCOUNT_LOGIN = "by940528-sudo"  # 全队共用的 GitHub 登录名（不是成员代号）

REPO_REGISTRY = ( ("muse-ops", "ops", "main"),
    ("muse-trpg", "trpg", "dev"),
    ("muse-btc", "btc", "dev"),
    ("muse-exp", "exp", "main"),
    ("muse-math", "math", "main"),
    ("muse-pings", "pings", "main"),
    ("sword-world-2-5", "sw", "sw25-convert-v1"),
)

REPO_NAMES = tuple(name for name, _short, _base in REPO_REGISTRY)

# 组织仓注册表：(owner, 仓名, 短名, base, 凭据规格)。凭据规格
# 只是连接名、不是令牌本身；团队仓缺省走 TEAM_AUTH、不入此表。
ORG_REPO_REGISTRY = (("TSSL-ISI", "sword-world-2-5-1", "tssl",
                      "dev", "surrogate:custom.github-tssl"),)

REPO_SHORT = {name: short for name, short, _base in REPO_REGISTRY}
REPO_SHORT.update({name: short for _o, name, short, _b, _a
                   in ORG_REPO_REGISTRY})
REPO_FULL = {short: name for name, short, _base in REPO_REGISTRY}
REPO_FULL.update({short: name for _o, name, short, _b, _a
                  in ORG_REPO_REGISTRY})
REPO_BASE = {name: base for name, _short, base in REPO_REGISTRY}
REPO_BASE.update({name: base for _o, name, _s, base, _a
                  in ORG_REPO_REGISTRY})
REPO_OWNER = {name: ACCOUNT_LOGIN
              for name, _short, _base in REPO_REGISTRY}
REPO_OWNER.update({name: owner for owner, name, _s, _b, _a
                   in ORG_REPO_REGISTRY})
REPO_AUTH = {name: auth for _o, name, _s, _b, auth
             in ORG_REPO_REGISTRY}

# 旧仓名别名（同类）：TRPG-muse 与 muse-trpg、sw-2.5.1 与 sword-world-2-5 均仓改名同仓，存量新旧 ref 并存；不认别名时 make_ref/normalize_ref 异判、文员对账认不出同 PR 覆盖行。别名只进 ref 判读（含 URL 仓段 _URL_REPO，短名不进表不猜），不进注册表。
_REPO_ALIAS = {"trpg-muse": "trpg", "sw-2.5.1": "sw"}
_URL_REPO = {**{n.lower(): sh for n, sh in REPO_SHORT.items()},
             **_REPO_ALIAS}
_REPO_TOKEN = {**{n.lower(): sh for n, sh in REPO_SHORT.items()},
               **{short.lower(): short for short in REPO_FULL},
               **_REPO_ALIAS}
_LEGACY_PREFIX = {**{k.lower(): v for k, v in REPO_SHORT.items()},
                  **{short.lower(): short for short in REPO_FULL}}

def _repo_name_of(token):
    """仓 token（短名/仓名/owner/仓名）-> 注册仓名或 None；
    带 owner 时 owner 须与注册 owner 相符（大小写不敏感），
    同名异 owner 不认。"""
    text = str(token or "").strip()
    if "/" in text:
        owner, _, name = text.rpartition("/")
        short = _REPO_TOKEN.get(name.lower())
        full = REPO_FULL.get(short) if short else None
        if full and REPO_OWNER[full].lower() == owner.lower():
            return full
        return None
    short = _REPO_TOKEN.get(text.lower())
    return REPO_FULL.get(short) if short else None

def repo_owner(token):
    """仓 token -> 注册 owner 或 None。"""
    name = _repo_name_of(token)
    return REPO_OWNER.get(name) if name else None

def repo_auth(token):
    """仓 token -> 非缺省凭据规格或 None（团队仓走缺省）。"""
    name = _repo_name_of(token)
    return REPO_AUTH.get(name) if name else None

def is_org_repo(token):
    """仓 token 是否组织仓（非团队账号名下注册仓）。"""
    name = _repo_name_of(token)
    return bool(name) and name in REPO_AUTH

def repo_full_target(token):
    """仓 token -> owner/仓名全称或 None（owner 维度单点，
    调用方不许再硬拼 ACCOUNT_LOGIN 前缀）。"""
    name = _repo_name_of(token)
    return f"{REPO_OWNER[name]}/{name}" if name else None

def repo_full_name(token):
    """仓全名/短名/旧别名/owner/仓名 -> 仓名；注册表外或
    owner 不符返回 None。拼全称走 repo_full_target。"""
    return _repo_name_of(token)

def repo_token_map():
    """仓 token（全名/短名/旧别名，小写）-> 短名映射副本，供标题引用识别等判据拼正则（注册表派生，单点）。"""
    return dict(_REPO_TOKEN)

def repo_ref_alt():
    """仓全名正则交替串（长名优先），供引用识别正则拼装。"""
    return "|".join(re.escape(n) for n in
                    sorted(REPO_SHORT, key=len, reverse=True))
