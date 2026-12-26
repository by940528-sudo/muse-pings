#!/usr/bin/env python3
"""reporeg — 仓注册表与 owner 维度单点。

团队仓与组织仓分开登记。现行消费者：gh.repo 整仓读的
owner 全称解析（repo_full_target）、langrules 组织仓判定
（is_org_repo）。仓 token 认短名/仓名/owner/仓名，带 owner
时 owner 须与注册 owner 相符。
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

# 仓名别名：改名前旧名仍认同一仓。
_REPO_ALIAS = {"trpg-muse": "trpg", "sw-2.5.1": "sw"}
_REPO_TOKEN = {**{n.lower(): sh for n, sh in REPO_SHORT.items()},
               **{short.lower(): short for short in REPO_FULL},
               **_REPO_ALIAS}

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



