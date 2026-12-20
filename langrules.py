#!/usr/bin/env python3
"""langrules — 仓内产出语言规矩条目与唯一读取点。

圈选三层取并集，语言挂在条目上：
- 所有者层（kind=owner）：按所有者 ID 整圈，该所有者名下全部仓
  （含今后新建）一律生效；login 别名作无 ID 入参的回退匹配，
  覆盖所有者改名（改名只变 login 不变 ID）。
- 项目层（kind=project）：本工具内的仓分组，repos 为成员仓登记。
- 单仓层（kind=repo）：repo 为单仓登记。
成员仓登记以仓库 ID 为主键（不随改名/转移变化），full_name/
name/owner_aliases 只作显示与回退匹配。不在列表内＝不设规矩。

外组织仓不进仓注册表：注册表派生面全仓假定 owner 为团队账号，
硬塞外组织仓会拼错全名并污染 ref/对账面；语言条目独立登记，
组织仓暂不进快照/巡查面（团队令牌读不到，属已知缺口）。快照
构建遇不可读仓走既有单仓降级留痕，不拖垮全量。

读取只走 repo_lang 单点，不直查本列表分叉；schema 转出
REPO_LANG/repo_lang，消费点签名不变。
"""

# 落位：所有者条目整圈组织仓所在组织（组织仓另在项目条目登记，
# 使无所有者信息的裸仓 ID/裸仓名入参仍命中）；项目条目含组织仓
# 与个人仓两仓。原旧名仓的语言条目已删除。
REPO_LANG = (
    {"kind": "owner", "lang": "ja",
     "owner": {"id": 371498927, "login": "TSSL-ISI",
               "login_aliases": ("TSSL-ISI", "TSSR-ISI")}},
    {"kind": "project", "project": "SW2.5", "lang": "ja",
     "repos": (
         {"id": 1504564110,
          "full_name": "TSSL-ISI/sword-world-2-5-1",
          "name": "sword-world-2-5-1",
          "owner_aliases": ("TSSL-ISI", "TSSR-ISI")},
         {"id": 1504342118,
          "full_name": "by940528-sudo/sword-world-2-5",
          "name": "sword-world-2-5",
          "owner_aliases": ("by940528-sudo",)},
     )},
)


def _as_id(raw):
    """ID 入参归一：int 或纯数字串 -> int，其余 None（bool 不认）。"""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    text = str(raw or "").strip()
    return int(text) if text.isdigit() else None


def _entry_repos(entry):
    """条目 -> 成员仓登记元组（项目 repos / 单仓 repo / 所有者无）。"""
    if entry.get("kind") == "project":
        return tuple(entry.get("repos") or ())
    repo = entry.get("repo")
    return (repo,) if repo else ()


def _parse(repo):
    """入参 -> (repo_id, owner_id, owner_login, full_name, name)。

    入参形态：仓库 ID（int/纯数字串）、owner/仓名全名、裸仓名；
    或带 id/full_name/name/owner 键的 mapping（仓对象形态，
    owner 为带 id/login 的 mapping 或 login 串，亦认 owner_id）。
    """
    repo_id = owner_id = None
    owner_login = full_name = name = ""
    if isinstance(repo, bool):
        return repo_id, owner_id, owner_login, full_name, name
    if isinstance(repo, int):
        repo_id = repo
    elif isinstance(repo, dict):
        repo_id = _as_id(repo.get("id"))
        owner_id = _as_id(repo.get("owner_id"))
        owner = repo.get("owner")
        if isinstance(owner, dict):
            if owner_id is None:
                owner_id = _as_id(owner.get("id"))
            owner_login = str(owner.get("login") or "").strip().lower()
        elif owner:
            owner_login = str(owner).strip().lower()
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
    if full_name:
        owner_part, _, bare = full_name.rpartition("/")
        owner_login = owner_login or owner_part
        name = name or bare
    elif owner_login and name:
        full_name = f"{owner_login}/{name}"
    return repo_id, owner_id, owner_login, full_name, name


def repo_lang(repo):
    """仓 -> 语言规矩代码或 None；REPO_LANG 唯一读取点。

    三层并集：仓 ID（单仓/项目成员）或所有者 ID（整圈）任一命中
    即生效。带任一 ID（仓 ID 或所有者 ID）时只认 ID 层——两者
    均未命中即 None，不回退名字/login（防同名异仓、及所有者改名
    后旧 login 被他人注册时误圈）；所有者 ID 命中则即使仓 ID
    未登记也生效（整圈含未登记新仓），仓 ID 命中则即使所有者
    ID 不符也生效（转移后 ID 主键）。无任何 ID 时才回退名字层：
    所有者 login 别名命中整圈、全名 owner 命中登记别名、无所有者
    信息时裸仓名按登记 name 命中；带未登记所有者信息的同名仓
    不靠裸仓名误认。
    """
    repo_id, owner_id, owner_login, full_name, name = _parse(repo)
    # ID 层（并集）：仓 ID / 所有者 ID
    if repo_id is not None or owner_id is not None:
        for entry in REPO_LANG:
            if entry.get("kind") == "owner":
                if owner_id is not None and \
                        (entry.get("owner") or {}).get("id") == owner_id:
                    return entry.get("lang")
            elif repo_id is not None:
                for rec in _entry_repos(entry):
                    if rec.get("id") == repo_id:
                        return entry.get("lang")
        return None
    # 名字层：所有者 login 别名整圈（改名兼容）
    if owner_login:
        for entry in REPO_LANG:
            if entry.get("kind") != "owner":
                continue
            rec = entry.get("owner") or {}
            aliases = {str(a).lower()
                       for a in rec.get("login_aliases") or ()}
            if not aliases and rec.get("login"):
                aliases = {str(rec["login"]).lower()}
            if owner_login in aliases:
                return entry.get("lang")
    # 名字层：成员仓全名（owner 须命中登记别名）
    if full_name:
        owner_part, _, bare = full_name.rpartition("/")
        for entry in REPO_LANG:
            for rec in _entry_repos(entry):
                owners = {str(o).lower()
                           for o in rec.get("owner_aliases") or ()}
                if not owners and "/" in str(rec.get("full_name") or ""):
                    owners = {str(rec["full_name"]).split("/", 1)[0].lower()}
                if bare == str(rec.get("name") or "").lower() \
                        and owner_part in owners:
                    return entry.get("lang")
        return None
    # 名字层：裸仓名（仅无所有者信息时，防同名异仓误认）
    if name and not owner_login and owner_id is None:
        for entry in REPO_LANG:
            for rec in _entry_repos(entry):
                if name == str(rec.get("name") or "").lower():
                    return entry.get("lang")
    return None
