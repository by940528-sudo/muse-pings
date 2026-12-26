#!/usr/bin/env python3
"""reporeg — 仓注册表与 owner 维度单点。

团队仓与组织仓分开登记。现行消费者：gh.repo 整仓读的
owner 全称解析（repo_full_target）、默认分支（repo_base）、
凭据规格（repo_auth），langrules 组织仓判定（is_org_repo）。
仓 token 认短名/仓名/owner/仓名，带 owner 时 owner 须与
注册 owner 相符；未注册裸名不认（调用方报错提示 owner/name，
不猜 owner）。旧仓名别名已删，改名前旧名不再认。
"""
ACCOUNT_LOGIN = "by940528-sudo"  # 全队共用的 GitHub 登录名（不是成员代号）

REPO_REGISTRY = ( ("muse-ops", "ops", "main"),
    ("muse-trpg", "trpg", "dev"),
    ("muse-btc", "btc", "dev"),
    ("muse-exp", "exp", "main"),
    ("muse-math", "math", "main"),
    ("muse-pings", "pings", "main"),
    ("sword-world-2-5", "sw", "sw25-convert-v1"),
)


# 组织仓注册表：(owner, 仓名, 短名, base, 凭据规格)。凭据规格
# 只是连接名、不是令牌本身；团队仓缺省走 TEAM_AUTH、不入此表。
ORG_REPO_REGISTRY = (("TSSL-ISI", "sword-world-2-5-1", "tssl",
                      "dev", "surrogate:custom.github-tssl"),)

_all=[x[0] for x in REPO_REGISTRY]+[x[1] for x in ORG_REPO_REGISTRY]
assert len(_all)==len(set(_all)), "仓名重复注册"
_shorts=[x[1] for x in REPO_REGISTRY]+[x[2] for x in ORG_REPO_REGISTRY]
assert len(_shorts)==len(set(_shorts)), "仓短名重复注册"
REPO_SHORT = {name: short for name, short, _base in REPO_REGISTRY}
REPO_SHORT.update({name: short for _o, name, short, _b, _a
                   in ORG_REPO_REGISTRY})
REPO_FULL = {short: name for name, short, _base in REPO_REGISTRY}
REPO_FULL.update({short: name for _o, name, short, _b, _a
                  in ORG_REPO_REGISTRY})
REPO_OWNER = {name: ACCOUNT_LOGIN
              for name, _short, _base in REPO_REGISTRY}
REPO_OWNER.update({name: owner for owner, name, _s, _b, _a
                   in ORG_REPO_REGISTRY})
REPO_AUTH = {name: auth for _o, name, _s, _b, auth
             in ORG_REPO_REGISTRY}
REPO_BASE = {name: base for name, _short, base in REPO_REGISTRY}
REPO_BASE.update({name: base for _o, name, _s, base, _a
                  in ORG_REPO_REGISTRY})

_REPO_TOKEN = {**{n.lower(): sh for n, sh in REPO_SHORT.items()},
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



def is_org_repo(token):
    """仓 token 是否组织仓（非团队账号名下注册仓）。"""
    name = _repo_name_of(token)
    return bool(name) and name in REPO_AUTH

def repo_full_target(token):
    """仓 token -> owner/仓名全称或 None（owner 维度单点，
    调用方不许再硬拼 ACCOUNT_LOGIN 前缀）。"""
    name = _repo_name_of(token)
    return f"{REPO_OWNER[name]}/{name}" if name else None


def repo_base(token):
    """仓 token -> 注册默认分支（base）或 None（未注册）。
    整仓读等缺省分支只取此处，不在调用方硬编码 main 猜。"""
    name = _repo_name_of(token)
    return REPO_BASE[name] if name else None


def repo_auth(token):
    """仓 token -> 凭据规格或 None。组织仓为注册表登记的
    surrogate 连接规格；团队仓与未注册仓为 None（走调用方
    缺省成员凭据）。"""
    name = _repo_name_of(token)
    return REPO_AUTH.get(name) if name else None



