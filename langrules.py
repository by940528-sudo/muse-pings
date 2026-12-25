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
REPO_LANG/repo_lang，消费点签名不变。本表即语言设置唯一
正本：呈现附块与写出拦截都读 repo_lang 的值（ja 才生效），
改一处两层随动，不在消费点另判仓名单定语言。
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


# ---------- 组织仓作业规矩块＋写出语言判据 ----------
# 规矩本体不新立：仓内文字一律日语。本节是两个落点共用的
# 单点：语言设置消费（org_repo_lang 读 REPO_LANG 正本）、
# 呈现判定与规矩块文本、连接器写出前扫正文的判据。组织仓
# 名单只定作业面范围（reporeg 注册表），附不附/拦不拦由
# 设置值定：ja 才附块/拦截，改设置即随动。项目条目里的
# 个人仓同为 ja，但不在组织仓作业面内，不经本节扩大附块
# 与拦截（个人仓呈现/写出维持原口径）。

ORG_RULE_BLOCK = (
    "-- 组织仓作业规矩（ops#863，工具自动附带） --",
    "组织仓（TSSL-ISI/sword-world-2-5-1）内文字一律日语：标题、"
    "评论正文、PR 正文、审查散文段落全含在内，不只是机读行。",
    "常用定型句（直接套用）：",
    "  結論：〜です。／根拠：〜（証拠：<リンク>）",
    "  未確認です。／確認できていません。",
    "  不足分を補います。／補足しました。",
    "  差し戻し理由：〜のため、修正をお願いします。",
    "  対応しました。再確認をお願いします。",
    "内部单里提及组织成员只写名字、不 @；组织仓 issue 与 "
    "@ 真人须用户逐次许可，未经许可不发；PR（开 PR、PR 内"
    "评论／verdict、合入）不须逐次许可。",
    "写出拦截：经组织仓连接器发中文散文会被本地拦下（零请求）；"
    "引用原文/代码等正当情形用显式豁免开关，豁免会在输出留痕。",
)


def org_rule_block_lines():
    """规矩块行列表（呈现层原样附在任务呈现文本末尾）。"""
    return list(ORG_RULE_BLOCK)


import reporeg as _reporeg  # 组织仓作业面名单（注册表单点）


def org_repo_lang(repo):
    """组织仓语言设置读回：唯一正本 REPO_LANG，经 repo_lang
    读取；非组织仓或未设置返回 None。呈现附块与写出拦截
    都以本函数值 == "ja" 为生效条件，改设置一处两层随动。"""
    if not _reporeg.is_org_repo(repo):
        return None
    return repo_lang(_reporeg.repo_full_target(repo) or repo)


def _org_patterns():
    """[(组织仓全称, ref 形态正则)]，名单走注册表派生。"""
    out = []
    for owner, name, short, _base, _auth in \
            _reporeg.ORG_REPO_REGISTRY:
        pats = [rf"{_re.escape(short)}#\d+",
                rf"{_re.escape(name)}#\d+",
                rf"{_re.escape(owner)}/{_re.escape(name)}#\d+",
                rf"(?:https?://)?github\.com/{_re.escape(owner)}/"
                rf"{_re.escape(name)}/(?:issues|pull)/\d+"]
        out.append((f"{owner}/{name}",
                    _re.compile("|".join(pats), _re.IGNORECASE)))
    return out


def _ja_org_match(text, full=False):
    """文本是否指向语言设置为 ja 的组织仓（full=整串匹配）。"""
    text = str(text or "")
    for full_name, pat in _org_patterns():
        if repo_lang(full_name) != "ja":
            continue
        if (pat.fullmatch(text.strip()) if full
                else pat.search(text)):
            return True
    return False


def ref_targets_org_repo(ref):
    """ref 是否指向 ja 设置的组织仓 issue/PR。"""
    return _ja_org_match(ref, full=True)


def text_targets_org_repo(text):
    """文本是否显式含 ja 设置组织仓的 ref 形态。只提组织仓
    字样不算指向（工具单讨论组织仓不误喂）。"""
    return _ja_org_match(text)


def row_targets_org_repo(row):
    """板行是否指向 ja 设置的组织仓：ref 优先，标题/meta
    显式 ref 形态兜底。设置改非 ja 后不再附块。"""
    if not row:
        return False
    return (ref_targets_org_repo(row.get("ref") or "")
            or text_targets_org_repo(row.get("title"))
            or text_targets_org_repo(row.get("meta")))


def obligation_targets_org_repo(ob):
    """派生义务是否指向 ja 设置的组织仓。"""
    if not ob:
        return False
    target = ob.get("target") or {}
    refs = (target.get("ref"), ob.get("ref"), ob.get("origin"))
    return (any(ref_targets_org_repo(r or "") for r in refs)
            or text_targets_org_repo(ob.get("evidence"))
            or text_targets_org_repo(target.get("ref")))


# ---------- 设计文档指针（认领/派单简报注入） ----------
# 组织仓仓内两份设计文档只给指针与相关节名，不整篇塞入简报：
# 事故经验册开工前读其检查清单节，并按改动面挑相关类别；
# 画面文字集中规矩在另一份。改动面判读按行/义务文本关键词
# 粗分（标题、meta、证据），命中类别去重后一行列全，
# 增量恒为三行；无命中时明示按目录自选，不假装已分类。
_PITFALL_CATEGORIES = (
    ("A 数据读取",
     ("数据读取", "読み取り", "読取", "クエリ", "截断",
      "切り捨て", "分页", "ページング", "1000行", "1000 行")),
    ("B 写入并发",
     ("并发", "並行", "競合", "同時書き", "同时写", "写入冲突",
      "書き込み競合", "upsert", "排他", "ロック")),
    ("C 存量兼容",
     ("事件", "イベント", "存量", "既存データ", "旧数据",
      "互換", "兼容", "後方互換")),
    ("D 权限秘密",
     ("权限", "権限", "秘密", "secret", "rls", "grant",
      "認証", "認可", "auth", "token", "トークン")),
    ("E 画面",
     ("画面", "界面", "ui", "表示", "レイアウト", "css",
      "コンポーネント", "フロント", "frontend", "文案",
      "ui-text")),
    ("F 环境部署＋G2 迁移编号",
     ("supabase", "迁移", "migration", "マイグレーション",
      "部署", "デプロイ", "deploy", "vercel", "環境変数",
      "环境变量")),
    ("G Git 分担",
     ("冲突", "コンフリクト", "conflict", "rebase",
      "解冲突", "マージ競合")),
    ("H 测试确认",
     ("测试", "テスト", "test", "lint", "format", "常红",
      "check:release")),
)


def pitfall_categories(text):
    """改动面文本 -> 相关类别名列表（登记序、去重）。

    关键词小写化后子串匹配，中日英三语标题形态都认；
    短词 ui 只认词界形态，避免误命中无关英文词。"""
    import re as _re_local
    low = str(text or "").lower()
    out = []
    for name, words in _PITFALL_CATEGORIES:
        for word in words:
            if word == "ui":
                hit = _re_local.search(r"(?<![a-z])ui(?![a-z])", low)
            else:
                hit = word in low
            if hit:
                out.append(name)
                break
    return out


def pitfalls_pointer_lines(categories=()):
    """设计文档指针三行：检查清单节、相关类别、画面文字。"""
    cats = "、".join(categories or ()) or \
        "未粗分命中，按 §3 目录按改动面自选"
    return [
        "-- SW2.5 设计文档指针（工具自动附带，只给指针） --",
        "开工前读组织仓 docs/design/11-pitfalls.md §1"
        "（开工前/中/后检查清单）；相关类别（§3）："
        + cats + "。",
        "画面文字改动另读 docs/design/12-ui-text.md"
        "（文字集中到 ui-text 按画面分文件、代码只引用名字，"
        "lint:text 基线只减不增）。",
    ]


def _row_surface_text(row):
    return " ".join(str(row.get(k) or "") for k in
                    ("title", "meta", "next", "branch"))


def _obligation_surface_text(ob):
    target = ob.get("target") or {}
    return " ".join(str(x or "") for x in (
        ob.get("evidence"), ob.get("origin"),
        target.get("ref"), target.get("title")))


def org_block_for_row(row):
    """行呈现末尾要附的规矩块行（不指向 ja 组织仓为空）。

    规矩块后附设计文档指针，类别按本行改动面粗分。"""
    if not row_targets_org_repo(row):
        return []
    return (org_rule_block_lines()
            + pitfalls_pointer_lines(
                pitfall_categories(_row_surface_text(row))))


def org_block_for_brief(rows=(), obligations=()):
    """简报呈现末尾要附的规矩块行：任一任务指向 ja 组织仓
    附一块（多件只附一次），否则为空。设计文档指针类别取
    全部指向组织仓任务的改动面并集，非组织仓任务不参与。"""
    hit_rows = [r for r in rows or () if row_targets_org_repo(r)]
    hit_obs = [o for o in obligations or ()
               if obligation_targets_org_repo(o)]
    if not (hit_rows or hit_obs):
        return []
    cats = []
    for text in ([_row_surface_text(r) for r in hit_rows]
                 + [_obligation_surface_text(o) for o in hit_obs]):
        for cat in pitfall_categories(text):
            if cat not in cats:
                cats.append(cat)
    order = [name for name, _w in _PITFALL_CATEGORIES]
    cats.sort(key=order.index)
    return org_rule_block_lines() + pitfalls_pointer_lines(cats)


import re as _re

_FENCE_RE = _re.compile(r"```.*?```|~~~.*?~~~", _re.S)
_INLINE_CODE_RE = _re.compile(r"`[^`\n]*`")
_URL_RE = _re.compile(r"https?://\S+")
_HTML_COMMENT_RE = _re.compile(r"<!--.*?-->", _re.S)
_MD_LINK_RE = _re.compile(r"\[([^\]]*)\]\([^)]*\)")
# 简体中文特有字（日语汉字表記不用）：中日混杂散文的强信号。
# 只收与日语新字体不重合者，避免日语正文误伤。
_SIMPLIFIED_MARKERS = frozenset(
    "这们个为时过还进远运达选边么国东车马龙书长门问间关开"
    "听说话语读谁谢识证评试诚该详认让议记讲许论设访译诗"
    "询误请课调谈谊谋谎谓谨谣谦谬谭谱谴现观规视览觉触"
    "计订讨训讯诈诉诊词贝负贡财责贤败账货质贩贪贫贬购"
    "贮贯贰贱贴贵贷贸费贺资贾贼贿赁赂赃赋赌赎赏赐赔赖"
    "赚赛赞赠赢边辽迁迈违连迟逊递逻逼逾遗遥邓邬邮邯邱"
    "邵邹邺邻郑郦郧")


def _prose_text(text):
    """正文 -> 散文部分：去围栏/行内代码、URL、HTML 注释、引用行、
    机读行（/verdict 等斜杠命令、[baiN] 署名行），链接只留文字。
    判据只看散文，引用原文/代码不误伤（豁免面之外的常规
    形态先在这里放行）。"""
    text = _FENCE_RE.sub(" ", str(text or ""))
    text = _HTML_COMMENT_RE.sub(" ", text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            continue  # 引用原文
        if _re.match(r"^/\w+", stripped):
            continue  # 机读命令/verdict 行
        if _re.match(r"^\[bai\d+\]", stripped):
            continue  # 署名行
        lines.append(line)
    text = "\n".join(lines)
    text = _INLINE_CODE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    return _URL_RE.sub(" ", text)


def lang_write_check(text):
    """组织仓写出语言判据（写出层）：返回 dict，
    blocked=True 表示散文中文占比明显过高、应本地拦下。
    判法非对称：日语散文必带假名；汉字多而
    假名占比低、或简体特有字成串，即判中文散文。全汉字短文
    不可判不拦（长度门槛）。"""
    prose = _prose_text(text)
    kana = sum(1 for ch in prose
               if "\u3040" <= ch <= "\u30ff" or ch == "\u30fc")
    han = sum(1 for ch in prose if "\u4e00" <= ch <= "\u9fff")
    simplified = sum(1 for ch in prose if ch in _SIMPLIFIED_MARKERS)
    total = han + kana
    ratio = (kana / total) if total else 1.0
    blocked = bool(
        (han >= 30 and ratio < 0.18)
        or (han >= 20 and simplified >= 4 and ratio < 0.35))
    return {"blocked": blocked, "han": han, "kana": kana,
            "kana_ratio": round(ratio, 3),
            "simplified": simplified}


def lang_block_message(check):
    """拦截提示（可读：哪条规矩＋改法＋豁免路径）。"""
    return (
        "组织仓语言门拦截（ops#863）：正文散文中文占比过高"
        f"（汉字 {check['han']}、假名 {check['kana']}、"
        f"假名占比 {check['kana_ratio']}），未发送、零请求。"
        "组织仓内文字一律日语（含评论正文，不只是标题与机读行），"
        "请改日语后重发（定型句见认领时呈现的组织仓作业规矩块）。"
        "引用原文/代码片段等正当情形用显式豁免："
        "comment 加 --allow-non-ja，或环境 TEAM_LANG_EXEMPT=1，"
        "豁免使用会在输出留痕。")
