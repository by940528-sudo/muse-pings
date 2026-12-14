#!/usr/bin/env python3
"""跨仓 CI lint（设计 §8 Phase 0 by940528-sudo/muse-ops#261/#269 未决2；
PR 头 Agent 机读行设计 §4.3/§9 Phase 2，by940528-sudo/muse-ops#298）。

正本：by940528-sudo/muse-ops .github/scripts/cross-repo-ci-lint.py；
其余仓同版 vendored 副本，改口径先改正本再同步各仓（版本号见 VERSION）。
覆盖 BRIEF 4/6/7/8/9/15 的机械部分：
 4 PR base 校验＋正文必填栏＋PR 头 Agent: baiN 机读行（作者识别以此为准，
   与首部执行人及所引板行 owner 一致；release dev->main 豁免，与正文必填栏同口径）；
 6 新单仓 lint；7 引用防误链；
 8 落后/冲突；9 中大件先例核对非空；15 archive 落点；
 workflow options 裸布尔词守卫（by940528-sudo/muse-ops#287 板行 1814 裁定 B、
  板行 1818 实施；仅 pull_request 事件扫本仓 .github/workflows/*.yml 的
  options 行内/块式选项，issues 事件跳过）；
 工单机读头合同 lint（by940528-sudo/muse-ops#301，tools/wo-contract-lint.py，
 仅 muse-ops 仓内有该工具时生效，vendored 副本无工具自动跳过）。
 team help 版号校验（by940528-sudo/muse-ops#437 板行 2660）：仅仓根有
 team 文件时生效（muse-pings），其余仓自动跳过；正本收编与六仓同步
 待 pool 同步行（lint v6 在途，先后顺序见该行）。
存量 PR 无 Agent 行不设豁免：下次 edited/synchronize/reopened 触发本校验
即红，作者在正文首部补 Agent: baiN 后转绿，未补不合入。
仓清单与 muse-pings teamlib.REPO_REGISTRY 对齐（六仓，含 muse-math）。
"""
import json, os, re, subprocess, sys

VERSION = "6"
OWNER = "by940528-sudo"
# 仓全名 -> (ref 短名, PR 目标分支)
REPOS = {
    "muse-ops": ("ops", "main"), "muse-pings": ("pings", "main"),
    "muse-exp": ("exp", "main"), "muse-math": ("math", "main"),
    "muse-trpg": ("trpg", "dev"), "muse-btc": ("btc", "dev"),
}
ALIASES = sorted({s for s, _ in REPOS.values()} | set(REPOS), key=len, reverse=True)

def check_base(repo, base, head):
    if repo not in REPOS:
        return [f"未知仓 {repo}：先在仓清单登记（teamlib.REPO_REGISTRY 与本脚本 REPOS）"]
    want = REPOS[repo][1]
    if head == "dev" and base == "main" and want == "dev":
        return []  # dev->main 发版 PR
    if base != want:
        return [f"PR base 应为 {want}（{repo} 目标分支），现为 {base}"]
    return []

def check_pr_body(body):
    body = body or ""
    return [f"PR 正文缺「{k}」栏" for k in ("代次", "审查者", "做了什么", "证据", "未决点")
            if k not in body]

HEAD_WINDOW = 5  # PR 首部窗口（行数），与文员机读行解析窗口对齐

def _head_lines(body):
    # 状态块引用行（> 开头）不参与机读判读，防块内板行/字段误认
    return [ln for ln in (body or "").splitlines()[:HEAD_WINDOW]
            if not ln.lstrip().startswith(">")]

def parse_agent(body):
    """返回 (agent, board_row)：agent 为首部恰一行的 Agent: baiN 值，
    board_row 为首部所引作者工作板行号（无则 None）。"""
    head = "\n".join(_head_lines(body))
    vals = re.findall(r"(?m)^Agent:[ \t]*(bai\d+)[ \t]*$", head)
    agent = vals[0] if len(vals) == 1 else None
    m = re.search(r"板行\s*[:：]?\s*(\d+)", head)
    return agent, (int(m.group(1)) if m else None)

def check_agent(body, board_owner=None):
    """PR 头 Agent 机读行校验（设计 §4.3）：首部恰一行 Agent: baiN，
    与首部执行人（若写）及所引板行 owner（board_owner 传入时）一致。
    board_owner 由 main 按 parse_agent 的板行号现读活板传入。"""
    head = "\n".join(_head_lines(body))
    vals = re.findall(r"(?m)^Agent:[ \t]*(bai\d+)[ \t]*$", head)
    if not vals:
        return ["PR 头缺 Agent 机读行：正文首部加一行「Agent: baiN」（baiN 换本人代号，"
                "模板 .github/pull_request_template.md）；存量 PR 下次编辑/推新头时补齐，未补不合入"]
    if len(vals) > 1:
        return [f"PR 头 Agent 机读行须恰一行，现 {len(vals)} 行：{vals}"]
    agent = vals[0]
    fails = []
    m = re.search(r"执行人\s*[:：]\s*(bai\d+)", head)
    if m and m.group(1) != agent:
        fails.append(f"PR 头 Agent: {agent} 与首部执行人 {m.group(1)} 不一致，作者识别以 Agent 行为准")
    if board_owner is not None and board_owner != agent:
        _, row = parse_agent(body)
        fails.append(f"PR 头 Agent: {agent} 与板行 {row} owner={board_owner} 不一致："
                     "板行须引作者本人工作行，Agent 须为该行 owner")
    return fails

def fetch_board_owner(row):
    """现读 muse-pings 活板行 owner；返回 (owner, error)，二者恰一非空。
    muse-pings 为公开仓，先带 GH_TOKEN 读（同仓额度高），401/403/404 时
    无凭据重试：非 muse-pings 仓的仓内 token 跨仓读板得 404（token 只对
    本仓有效），该 404 不证明行不存在；无凭据重试仍 404 才报行不存在。"""
    import urllib.error, urllib.request
    url = (f"https://api.github.com/repos/{OWNER}/muse-pings"
           f"/contents/board/{row}.tsv?ref=main")
    attempts = []
    if os.environ.get("GH_TOKEN"):
        attempts.append({"Authorization": f"Bearer {os.environ['GH_TOKEN']}"})
    attempts.append({})
    last = None
    for idx, extra in enumerate(attempts):
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github.raw", **extra})
        try:
            text = urllib.request.urlopen(req, timeout=15).read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 404 and idx == len(attempts) - 1:
                return None, f"板行 {row} 在 muse-pings 活板不存在：PR 首部板行号写错或行未落板"
            last = f"HTTP {e.code}"
            continue
        except Exception as e:  # 网络层失败不冒充板行不存在
            last = type(e).__name__
            continue
        lines = text.splitlines()
        if len(lines) >= 2:
            cols = lines[0].split("\t")
            vals = lines[1].split("\t")
            if "owner" in cols and len(vals) > cols.index("owner"):
                return vals[cols.index("owner")], None
        return None, f"板行 {row} 活板行解析失败：表头/行列不齐"
    return None, f"板行 {row} owner 现读失败（{last}）：活板读不到时不放行，稍后重跑 CI"


def check_agent_pr(body, release=False, board_owner=None, board_err=None):
    """PR 层 Agent 校验入口：release（dev->main 搬运）豁免，与 check_pr_body/
    check_precedent 同口径；非 release 才判 Agent 行并带板行现读错误。"""
    if release:
        return []
    fails = check_agent(body, board_owner)
    if board_err:
        fails.append(board_err)
    return fails

def check_refs(text):
    text = text or ""
    fails = []
    for m in re.finditer(r"(?<![\w/.-])(" + "|".join(map(re.escape, ALIASES)) + r")#(\d+)", text):
        fails.append(f"引用防误链：{m.group(0)} 应写 {OWNER}/{m.group(1) if m.group(1) in REPOS else [r for r,(s,_) in REPOS.items() if s==m.group(1)][0]}#{m.group(2)}")
    for m in re.finditer(r"板行\s*#(\d+)", text):
        fails.append(f"引用防误链：板行 #{m.group(1)} 应写「板行 {m.group(1)}」")
    return fails

def check_precedent(title, body, changed_lines, n_files, paths):
    body = body or ""
    big = (changed_lines > 200 or n_files > 5
           or any(p.startswith("spec/") for p in paths)
           or re.search(r"中件|大件", (title or "") + body))
    if not big:
        return []
    if re.search(r"EXP-\d+", body):
        return []
    m = re.search(r"(先例核对|exp\s*依据|先例)[^\n]*\n+([^\n#][^\n]*)", body, re.I)
    if m and m.group(2).strip() not in ("无", "待补", "—", "-"):
        return []
    return ["中大件 PR 先例核对为空：正文须有「先例核对/exp 依据」段写明查过什么、命中 EXP 编号或无命中"]

def check_archive(paths, readme_text):
    fails = []
    for p in paths:
        parts = p.split("/")
        for i, part in enumerate(parts[:-1]):
            if part in ("archive", "archives", "归档") and i != 0:
                fails.append(f"archive 落点：{p} 归档只进仓根 archive/")
        if parts[0] in ("archives", "归档"):
            fails.append(f"archive 落点：{p} 归档目录名须为仓根 archive/")
    if any(p.startswith("archive/") for p in paths) and "archive" not in (readme_text or ""):
        fails.append("archive 落点：新增 archive/ 须在本仓 README 注明")
    return fails

BOOL_WORDS = {"on", "off", "yes", "no", "true", "false"}

def check_workflow_options(root="."):
    """workflow choice options 裸布尔词守卫：YAML 1.1 把裸 off/on/yes/no/
    true/false 解析成布尔值，dispatch 传字符串档位会回 422（原缺陷见
    by940528-sudo/muse-ops#287）。扫 .github/workflows/*.yml（及 .yaml）
    的 options 行内/多行 [...] 与块式多行列表（含序列与 options: 同缩进
    的合法 YAML 写法，v5 补 by940528-sudo/muse-exp#33 审查打回的漏检），
    裸布尔词即红，须加引号。块式遇非列表的同级/上级键即停，不把兄弟键
    的列表误算进来。仅由 pull_request 事件调用；issues 事件不扫。"""
    import glob
    fails = []
    paths = sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.yml"))
                   + glob.glob(os.path.join(root, ".github", "workflows", "*.yaml")))
    for path in paths:
        rel = os.path.relpath(path, root)
        lines = open(path, encoding="utf-8").read().splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.match(r"(\s*)options:\s*\[(.*)$", line)
            if m:
                # flow 序列可跨行：收集到 ] 为止，逐段记行号
                rest = m.group(2)
                while True:
                    seg, sep, _ = rest.partition("]")
                    for tok in (t.strip() for t in seg.split(",")):
                        tok = tok.split("#", 1)[0].strip() if not tok[:1] in "\'" else tok
                        if tok.lower() in BOOL_WORDS:
                            fails.append(f"workflow options 裸布尔词：{rel}:{i+1} {tok!r} "
                                         "会被 YAML 解析成布尔值，须加引号（如 \"off\"）")
                    i += 1
                    if sep or i >= len(lines):
                        break
                    rest = lines[i]
                continue
            m = re.match(r"(\s*)options:\s*(?:#.*)?$", line)
            if m:
                indent = len(m.group(1))
                i += 1
                while i < len(lines):
                    ln = lines[i]
                    if not ln.strip() or ln.lstrip().startswith("#"):
                        i += 1
                        continue
                    cur = len(ln) - len(ln.lstrip())
                    item = re.match(r"\s*-\s+(\S.*?)(?:\s+#.*)?$", ln)
                    # YAML 块序列可与父键同缩进（cur == indent 的 - item
                    # 仍属 options）；非列表行 cur <= indent 是兄弟/上级
                    # 键，块结束，其后的列表不误算。cur < indent 的
                    # 列表项属上级序列，同样结束。
                    if cur < indent or not item:
                        break
                    tok = item.group(1).strip()
                    if tok.lower() in BOOL_WORDS:
                        fails.append(f"workflow options 裸布尔词：{rel}:{i+1} {tok!r} "
                                     "会被 YAML 解析成布尔值，须加引号（如 \"off\"）")
                    i += 1
                continue
            i += 1
    return fails


def check_new_issue(repo, action="opened"):
    if action == "opened" and repo != "muse-ops":
        return [f"新单统一开 {OWNER}/muse-ops（BRIEF 6），本单开在 {repo}；存量单原地办结不搬家"]
    return []

def check_wo_contract(title, body):
    """机读头合同 lint：复用 tools/wo-contract-lint.py 的 lint()，不另写判据。"""
    tool = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "..", "tools", "wo-contract-lint.py")
    if not os.path.exists(tool):
        return []
    import importlib.util
    spec = importlib.util.spec_from_file_location("wo_contract_lint", tool)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return [f"合同 lint：{e}" for e in mod.lint(title, body)["errors"]]

def team_ver_help_mismatches(src):
    """team help 说明版号与 TEAM_VER 变更日志一致性唯一判据
    （by940528-sudo/muse-ops#437 板行 2660，EXP-0012 手写副本分叉根治）。

    事实源＝TEAM_VER 行尾变更日志链（vN＝出处单号＋说明，逐版递减）。
    校验三层，覆盖同类分叉而非只钉当前一句：
    1. TEAM_VER 与日志最高条目一致、条目逐版连续递减无重复；
    2. help（模块 docstring）不出现高于 TEAM_VER 的未来版号；
    3. help 中日志覆盖范围内的「vN 起…」说明句必须在句内带 ops#
       出处锚点，且锚点须出现在变更日志 vN 条目中——版号写错
       （如 REST 打点句误写 v35、事实 v37）或出处写错都红。
       日志起点之前的历史版号（v6/v7 戳格式等）无日志条目可对，豁免。
    """
    fails = []
    m = re.search(r'^TEAM_VER\s*=\s*"v(\d+)"\s*#(.*)$', src, re.M)
    if not m:
        return ["team 未找到 TEAM_VER 定义行"]
    ver, log = int(m.group(1)), m.group(2)
    marks = list(re.finditer(r"v(\d+)＝", log))
    entries, order = {}, []
    for i, mk in enumerate(marks):
        n = int(mk.group(1))
        end = marks[i + 1].start() if i + 1 < len(marks) else len(log)
        if n in entries:
            fails.append(f"变更日志 v{n} 条目重复")
        entries[n], order = log[mk.end():end], order + [n]
    if not entries:
        return fails + ["TEAM_VER 行无变更日志条目（vN＝…）"]
    if max(entries) != ver:
        fails.append(f"TEAM_VER=v{ver} 与变更日志最高条目 "
                     f"v{max(entries)} 不一致")
    if order != list(range(max(entries), min(entries) - 1, -1)):
        fails.append(f"变更日志条目须自 v{max(entries)} 起逐版递减"
                     f"连续，现顺序 {order}")
    doc_m = re.search(r'"""(.*?)"""', src, re.S)
    doc = doc_m.group(1) if doc_m else ""
    for vm in re.finditer(r"\bv(\d+)\b", doc):
        if int(vm.group(1)) > ver:
            fails.append(f"help 说明出现未来版号 v{vm.group(1)}"
                         f"（TEAM_VER=v{ver}）")
    for cm in re.finditer(r"\bv(\d+)\s*起", doc):
        n = int(cm.group(1))
        if n < min(entries):
            continue
        window = re.split(r"[。：]", doc[cm.end():cm.end() + 160],
                          maxsplit=1)[0]
        refs = {int(x) for x in
                re.findall(r"(?:muse-ops|ops)\s*#(\d+)", window)}
        if n not in entries:
            fails.append(f"help 说明「v{n} 起…」在变更日志无对应条目")
            continue
        if not refs:
            fails.append(f"help 说明「v{n} 起…」缺 ops# 出处锚点，"
                         f"无法与变更日志 v{n} 条目机械对齐"
                         f"（句内写明出处单号）")
            continue
        entry_refs = {int(x) for x in
                      re.findall(r"(?:muse-ops|ops)\s*#(\d+)",
                                 entries[n])}
        if not refs & entry_refs:
            fails.append(
                f"help 说明「v{n} 起…（ops#{sorted(refs)[0]}）」与"
                f"变更日志 v{n} 条目出处 "
                f"{['ops#' + str(x) for x in sorted(entry_refs)] or '无'} "
                f"不一致：版号或出处有一处手写分叉")
    return list(dict.fromkeys(fails))

def check_team_ver_help(root="."):
    """仓根有 team 文件才校验（muse-pings）；其余仓 vendored 副本
    无此文件自动跳过，同 wo-contract 的在位才生效口径。"""
    path = os.path.join(root, "team")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        src = f.read()
    return [f"team help 版号校验：{e}"
            for e in team_ver_help_mismatches(src)]

def comment_wo_lint(repo, number, fails):
    """lint 结果回帖：同一条标记评论更新、不刷屏；通过后改 ✅。"""
    import urllib.request
    marker = "<!-- wo-contract-lint -->"
    def api(method, path, data=None):
        req = urllib.request.Request(
            f"https://api.github.com/repos/{OWNER}/{repo}/{path}",
            data=json.dumps(data).encode() if data else None, method=method,
            headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read() or b"null")
    if fails:
        text = (marker + "\n**合同 lint 未通过**（机读头口径见设计 §2.1，"
                "模板 `.github/ISSUE_TEMPLATE/work-order.md`）：\n\n"
                + "\n".join(f"- {f}" for f in fails)
                + "\n\n改完正文后 lint 自动复检。")
    else:
        text = marker + "\n✅ 合同 lint 通过。"
    existing = [c["id"] for c in api("GET", f"issues/{number}/comments?per_page=100")
                if (c.get("body") or "").startswith(marker)]
    if existing:
        api("PATCH", f"issues/comments/{existing[0]}", {"body": text})
    elif fails:
        api("POST", f"issues/{number}/comments", {"body": text})

def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)

def check_behind_conflict(base_sha, head_sha, exempt_behind=False):
    fails = []
    if not exempt_behind and git("merge-base", "--is-ancestor", base_sha, head_sha).returncode != 0:
        fails.append("落后目标分支：提审前合入目标分支最新（BRIEF 8）")
    r = git("merge-tree", "--write-tree", base_sha, head_sha)
    if r.returncode != 0:
        fails.append("与目标分支有冲突：解完冲突再提审（BRIEF 8）")
    return fails

def main():
    repo = os.environ.get("GITHUB_REPOSITORY", "").split("/")[-1]
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    payload = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
    fails = []
    if event == "issues":
        issue = payload["issue"]
        fails += check_new_issue(repo, payload.get("action"))
        fails += check_refs((issue.get("title") or "") + "\n" + (issue.get("body") or ""))
        wo_fails = check_wo_contract(issue.get("title"), issue.get("body")) if repo == "muse-ops" else []
        fails += wo_fails
        if repo == "muse-ops":
            comment_wo_lint(repo, issue["number"], wo_fails)
        if fails and payload.get("action") == "opened" and repo != "muse-ops":
            import urllib.request
            req = urllib.request.Request(
                f"https://api.github.com/repos/{OWNER}/{repo}/issues/{issue['number']}/comments",
                data=json.dumps({"body": "[cross-repo-ci] 新单统一开 "
                    f"{OWNER}/muse-ops（BRIEF 6）；本单请在 muse-ops 重开并关此单，存量单原地办结不搬家。"}).encode(),
                headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                         "Accept": "application/vnd.github+json"})
            urllib.request.urlopen(req)
    elif event == "pull_request":
        pr = payload["pull_request"]
        base, head = pr["base"]["ref"], pr["head"]["ref"]
        release = head == "dev" and base == "main"
        fails += check_base(repo, base, head)
        fails += check_refs((pr.get("title") or "") + "\n" + (pr.get("body") or ""))
        if not release:
            fails += check_pr_body(pr.get("body"))
            _, board_row = parse_agent(pr.get("body"))
            owner, err = fetch_board_owner(board_row) if board_row is not None else (None, None)
            fails += check_agent_pr(pr.get("body"), release, owner, err)
        paths = git("diff", "--name-only", pr["base"]["sha"], pr["head"]["sha"]).stdout.split()
        stat = git("diff", "--numstat", pr["base"]["sha"], pr["head"]["sha"]).stdout
        lines = sum(int(a) + int(d) for a, d, *_ in
                    (l.split("\t") for l in stat.splitlines())
                    if a.isdigit() and d.isdigit())
        if not release:
            fails += check_precedent(pr.get("title"), pr.get("body"), lines, len(paths), paths)
        readme = open("README.md").read() if os.path.exists("README.md") else ""
        fails += check_archive(paths, readme)
        fails += check_workflow_options()
        fails += check_team_ver_help()
        fails += check_behind_conflict(pr["base"]["sha"], pr["head"]["sha"], release)
    for f in fails:
        print(f"FAIL {f}")
    print(f"cross-repo-ci-lint v{VERSION}: {len(fails)} failures")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())

