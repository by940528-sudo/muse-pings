#!/usr/bin/env python3
"""cross-repo-ci 轮询版（by940528-sudo/muse-ops#443，板行 2496）。

背景：私有仓 Actions 分钟池按 job 向上取整计费，per-event CI 在团队
事件量下月化远超额度（基线见 ops#443）。本脚本把 cross-repo-ci 的
lint 判定迁到 muse-pings（公开仓、标准 runner 免费）轮询执行：
判定函数逐字复用同目录 cross-repo-ci-lint.py（正本在 muse-ops，
vendored 同版），只把输入来源从事件载荷+本地 git 换成 REST API：
- PR 文件清单/增删行：pulls/{n}/files
- 落后判定：compare/{base}...{head} 的 status（ahead 才算含 base）
- 冲突判定：PR 的 mergeable 字段（null=计算中，本轮跳过、下轮再判）
- workflow options 守卫：contents API 取 head 的 .github/workflows/*
- 板行 owner：本地 checkout 的 board/<行>.tsv（pings 仓内活板正本）
结果以标记评论回帖 PR/Issue（同标记更新、不刷屏），标记内含指纹
（head/base SHA＋标题正文哈希＋板行 owner＋lint/合同工具版本），
指纹未变不重跑——轮询幂等。

私有仓 cross-repo-ci.yml 只留 workflow_dispatch 手动复检入口
（事件触发已停，见各仓 workflow 头注）。muse-pings 本仓 PR 仍走
事件版 cross-repo-ci（公开仓免费、即时），本脚本只扫五个私有仓。

凭据：CLERK_GH_TOKEN（注册表全仓 Issues/PR 读写，同 clerk 分工）。
本地调试：GH_API_TRANSPORT=surrogate 时进程内经平台替身凭据直连
（同 team_transport 口径，不依赖各成员机 gh.py 的接口形态——成员机
连接器文件接口因机而异曾两度让写路全灭，见 team 头注 #254 教训）；
旧值 ghpy 为兼容别名，同走 surrogate 并打印提示。--dry-run 只打印
将要回帖的内容、不写。

可靠性（板行 2574 一审打回三处修复，返工板行 2644）：
- 单项异常隔离：按 PR/Issue 逐项隔离、仓级再兜一层，失败项记录后
  继续扫其余，轮末汇总报错并以非零退出码收尾，不连带停扫。
- 列表与标记评论全分页：开放单与评论超 100 条不截断（分页上限
  100 页，超限显式报错不静默丢尾）。
- api_raw 只把 404 当「不存在」返回 None，其余错误显式抛出，
  不再吞异常冒充空文件假通过。
"""
import hashlib, importlib.util, json, os, sys, tempfile
import urllib.error, urllib.request

OWNER = "by940528-sudo"
PRIVATE_REPOS = ["muse-ops", "muse-trpg", "muse-btc", "muse-exp", "muse-math"]
MARKER = "<!-- cross-repo-ci-poll -->"
WO_MARKER = "<!-- wo-contract-lint -->"
DRY = "--dry-run" in sys.argv
MAX_PAGES = 100  # 分页安全上限（100 页×100 条）；超限显式报错，不静默截断

# ---- 传输层 -------------------------------------------------------------
class ApiError(RuntimeError):
    """GitHub API 调用失败（status=0 为网络层失败）。"""
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status

_surrogate_notice_done = False

def _transport():
    t = os.environ.get("GH_API_TRANSPORT", "token")
    if t == "ghpy":
        global _surrogate_notice_done
        if not _surrogate_notice_done:
            print("提示：GH_API_TRANSPORT=ghpy 为旧名，已改走 surrogate "
                  "进程内直连（不依赖成员机 gh.py 接口）", file=sys.stderr)
            _surrogate_notice_done = True
        return "surrogate"
    return t

def _request(method, path, data=None, accept="application/vnd.github+json"):
    """唯一请求实现，返回响应 bytes；HTTP/网络失败抛 ApiError，不吞错。"""
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(
        f"https://api.github.com{path}", data=body, method=method,
        headers={"Accept": accept})
    if body is not None:
        req.add_header("Content-Type", "application/json")
    transport = _transport()
    read_body = None
    if transport == "surrogate":
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        try:
            from dynamic_credentials import add_surrogate_to_request
            try:
                from dynamic_credentials import read_response_body as read_body
            except ImportError:
                read_body = None
        except ImportError as e:
            raise ApiError(0, f"surrogate 传输不可用（平台凭据模块导入失败：{e}）；"
                              "生产环境请用 CLERK_GH_TOKEN 默认传输")
        add_surrogate_to_request(req, "custom.github",
                                 allowed_hosts=["api.github.com"])
    elif transport == "token":
        req.add_header("Authorization", f"Bearer {os.environ['CLERK_GH_TOKEN']}")
    else:
        raise ApiError(0, f"未知 GH_API_TRANSPORT={transport!r}（只许 token/surrogate）")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return read_body(resp) if read_body else resp.read()
    except urllib.error.HTTPError as e:
        snippet = e.read().decode("utf-8", "replace")[:200]
        raise ApiError(e.code, f"{method} {path}: {snippet}")
    except urllib.error.URLError as e:
        raise ApiError(0, f"{method} {path}: network error: {e}")

def api(method, path, data=None):
    raw = _request(method, path, data)
    return json.loads(raw) if raw else None

def api_raw(path):
    """取文件原文（contents raw）；404 返回 None（文件不存在是合法状态），
    其余错误抛 ApiError 显式暴露，不按空文件冒充通过。"""
    try:
        return _request("GET", path,
                        accept="application/vnd.github.raw").decode()
    except ApiError as e:
        if e.status == 404:
            return None
        raise

def api_paged(path):
    """列表全分页：逐页取满 per_page=100 直至短页；超 MAX_PAGES 显式报错。"""
    sep = "&" if "?" in path else "?"
    out, page = [], 1
    while True:
        if page > MAX_PAGES:
            raise ApiError(0, f"分页超上限 {MAX_PAGES} 页：{path}（拒绝静默截断）")
        batch = api("GET", f"{path}{sep}per_page=100&page={page}") or []
        out += batch
        if len(batch) < 100:
            return out
        page += 1

# ---- 复用 lint 判定 ------------------------------------------------------
_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "cross_repo_ci_lint", os.path.join(_here, "cross-repo-ci-lint.py"))
lint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint)

def local_board_owner(row):
    """读本地活板行 owner；返回 (owner, error)，恰一非空（同 lint 口径）。"""
    root = os.environ.get("BOARD_ROOT", ".")
    p = os.path.join(root, "board", f"{row}.tsv")
    if not os.path.exists(p):
        return None, f"板行 {row} 在 muse-pings 活板不存在：PR 首部板行号写错或行未落板"
    lines = open(p, encoding="utf-8").read().splitlines()
    if len(lines) >= 2:
        cols, vals = lines[0].split("\t"), lines[1].split("\t")
        if "owner" in cols and len(vals) > cols.index("owner"):
            return vals[cols.index("owner")], None
    return None, f"板行 {row} 活板行解析失败：表头/行列不齐"

def fp(*parts):
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:16]

def find_marker_comment(repo, number, marker):
    # 全分页查标记：长单评论超 100 条时标记落在首页之外，只查首页会
    # 每轮新发一条永不收敛（一审打回第 3 处）。
    comments = api_paged(f"/repos/{OWNER}/{repo}/issues/{number}/comments")
    for c in comments:
        if (c.get("body") or "").startswith(marker):
            return c
    return None

def upsert_comment(repo, number, marker, text, only_if_fails=False):
    existing = find_marker_comment(repo, number, marker)
    if DRY:
        print(f"[dry-run] {repo}#{number} {'PATCH' if existing else 'POST'}:\n{text}\n---")
        return
    if existing:
        api("PATCH", f"/repos/{OWNER}/{repo}/issues/comments/{existing['id']}", {"body": text})
    elif not only_if_fails:
        api("POST", f"/repos/{OWNER}/{repo}/issues/{number}/comments", {"body": text})

# ---- PR lint -------------------------------------------------------------
def pr_files(repo, number):
    paths, lines, page = [], 0, 1
    while page <= 3:  # files API 上限 300 个文件
        batch = api("GET", f"/repos/{OWNER}/{repo}/pulls/{number}/files?per_page=100&page={page}") or []
        for f in batch:
            paths.append(f["filename"])
            lines += (f.get("additions") or 0) + (f.get("deletions") or 0)
        if len(batch) < 100:
            break
        page += 1
    return paths, lines

def workflow_options_at(repo, head_sha):
    try:
        listing = api("GET", f"/repos/{OWNER}/{repo}/contents/.github/workflows?ref={head_sha}") or []
    except ApiError as e:
        if e.status == 404:
            return []  # 无 workflows 目录：无 options 可守，合法空
        raise
    with tempfile.TemporaryDirectory() as td:
        wfdir = os.path.join(td, ".github", "workflows")
        os.makedirs(wfdir)
        for item in listing:
            if item["name"].endswith((".yml", ".yaml")):
                # 已列出的文件取不到不许按空跳过（守卫会假通过）：显式失败
                text = api_raw(f"/repos/{OWNER}/{repo}/contents/{item['path']}?ref={head_sha}")
                if text is None:
                    return [f"workflow 文件 {item['name']} 已列出但读取 404：稍后重跑"]
                open(os.path.join(wfdir, item["name"]), "w").write(text)
        return lint.check_workflow_options(td)

def lint_pr(repo, pr, owner=None, owner_err=None):
    """返回 (fails, defer)：defer=True 表示 mergeable 未算出、本轮不落标记。
    owner/owner_err 由 scan_prs 先行读出（指纹含 owner，读一次两用）。"""
    number = pr["number"]
    full = api("GET", f"/repos/{OWNER}/{repo}/pulls/{number}")
    if full.get("mergeable") is None:
        return None, True
    base, head = full["base"]["ref"], full["head"]["ref"]
    release = head == "dev" and base == "main"
    fails = []
    fails += lint.check_base(repo, base, head)
    fails += lint.check_refs((full.get("title") or "") + "\n" + (full.get("body") or ""))
    if not release:
        fails += lint.check_pr_body(full.get("body"))
        fails += lint.check_agent_pr(full.get("body"), release, owner, owner_err)
    paths, lines = pr_files(repo, number)
    if not release:
        fails += lint.check_precedent(full.get("title"), full.get("body"), lines, len(paths), paths)
    readme = api_raw(f"/repos/{OWNER}/{repo}/contents/README.md?ref={full['head']['sha']}") or ""
    fails += lint.check_archive(paths, readme)
    fails += workflow_options_at(repo, full["head"]["sha"])
    if not release:
        cmp_ = api("GET", f"/repos/{OWNER}/{repo}/compare/{full['base']['sha']}...{full['head']['sha']}")
        if cmp_.get("status") != "ahead":
            fails.append("落后目标分支：提审前合入目标分支最新（BRIEF 9）")
    if full.get("mergeable") is False:
        fails.append("与目标分支有冲突：解完冲突再提审（BRIEF 9）")
    return fails, False

def scan_one_pr(repo, pr):
    """处理单个 PR，返回是否实际回帖。异常由调用方隔离记录。"""
    _, board_row = lint.parse_agent(pr.get("body"))
    owner, owner_err = (local_board_owner(board_row)
                        if board_row is not None else (None, None))
    owner_key = owner or (f"err:{owner_err}" if owner_err else "none")
    # 指纹含板行 owner 与 lint 版本：改派或判定口径升级后旧结论自动复检，
    # 不靠作者改一字正文绕过（一审同批建议）。
    cur_fp = fp(pr["head"]["sha"], pr["base"]["sha"],
                pr.get("title") or "", pr.get("body") or "",
                owner_key, lint.VERSION)
    existing = find_marker_comment(repo, pr["number"], MARKER)
    if existing and f"fp={cur_fp}" in (existing.get("body") or ""):
        return False
    fails, defer = lint_pr(repo, pr, owner, owner_err)
    if defer:
        print(f"{repo}#{pr['number']}: mergeable 计算中，下轮再判")
        return False
    if fails:
        text = (f"{MARKER}\n<!-- fp={cur_fp} -->\n"
                f"**cross-repo-ci（轮询版）未通过**（lint v{lint.VERSION}，"
                f"判定口径同事件版；ops#443 分钟瘦身后由 muse-pings 轮询执行）：\n\n"
                + "\n".join(f"- {f}" for f in fails)
                + "\n\n改完后下一轮轮询自动复检（约 15 分钟名义节奏）。")
    else:
        text = (f"{MARKER}\n<!-- fp={cur_fp} -->\n"
                f"✅ cross-repo-ci（轮询版）通过（lint v{lint.VERSION}）。")
    upsert_comment(repo, pr["number"], MARKER, text)
    print(f"{repo}#{pr['number']}: {'FAIL ' + str(len(fails)) if fails else 'pass'}")
    return True

def scan_prs(repo):
    prs = api_paged(f"/repos/{OWNER}/{repo}/pulls?state=open")
    done, errors = 0, []
    for pr in prs:
        if pr.get("draft"):
            continue
        try:
            if scan_one_pr(repo, pr):
                done += 1
        except Exception as e:  # 单项隔离：记录后继续扫其余，不中止整轮
            errors.append(f"{repo}#{pr.get('number')}: {type(e).__name__}: {e}")
            print(f"{repo}#{pr.get('number')}: 本项失败已隔离：{e}", file=sys.stderr)
    return done, errors

# ---- Issue lint ----------------------------------------------------------
_wo_src = None
_wo_src_err = None
_wo_mod = None

def wo_tool_src():
    """取合同 lint 工具源码（缓存）；返回 (src, error)，恰一非空。
    正本 tools/wo-contract-lint.py 在 muse-ops，运行时取 main 版执行
    （单源，不 vendored 防漂移）。"""
    global _wo_src, _wo_src_err
    if _wo_src is None and _wo_src_err is None:
        try:
            _wo_src = api_raw(f"/repos/{OWNER}/muse-ops/contents/tools/wo-contract-lint.py?ref=main")
            if _wo_src is None:
                _wo_src_err = "muse-ops tools/wo-contract-lint.py 读取 404"
        except Exception as e:
            _wo_src_err = f"muse-ops tools/wo-contract-lint.py 读取失败：{e}"
    return _wo_src, _wo_src_err

def wo_tool_fp():
    """合同工具版本指纹：工具升级后旧结论自动复检（一审同批建议）。
    取不到时以错误串入指纹，工具恢复后指纹变化触发复检。"""
    src, err = wo_tool_src()
    return fp(src) if src is not None else f"unavailable:{err}"

def wo_contract_fails(title, body):
    """工单机读头合同 lint。工具取不到或执行异常均显式报错、不冒充通过。"""
    global _wo_mod
    src, err = wo_tool_src()
    if src is None:
        return [f"合同 lint 工具取不到（{err}）：稍后重跑"]
    try:
        if _wo_mod is None:
            mod_spec = importlib.util.spec_from_loader("wo_contract_lint", loader=None)
            mod = importlib.util.module_from_spec(mod_spec)
            exec(compile(src, "wo-contract-lint.py", "exec"), mod.__dict__)
            _wo_mod = mod
        return [f"合同 lint：{e}" for e in _wo_mod.lint(title, body)["errors"]]
    except Exception as e:
        return [f"合同 lint 工具执行异常（{type(e).__name__}: {e}）：稍后重跑"]

def scan_one_issue(repo, issue):
    """处理单个 Issue，返回是否实际回帖。异常由调用方隔离记录。"""
    number = issue["number"]
    if repo == "muse-ops":
        # 指纹含 lint 与合同工具版本：口径升级后旧结论自动复检
        cur_fp = fp(issue.get("title") or "", issue.get("body") or "",
                    lint.VERSION, wo_tool_fp())
        existing = find_marker_comment(repo, number, WO_MARKER)
        if existing and f"fp={cur_fp}" in (existing.get("body") or ""):
            return False
        fails = lint.check_refs((issue.get("title") or "") + "\n" + (issue.get("body") or ""))
        wo_fails = wo_contract_fails(issue.get("title"), issue.get("body"))
        all_fails = fails + wo_fails
        if all_fails:
            text = (f"{WO_MARKER}\n<!-- fp={cur_fp} -->\n"
                    "**合同 lint 未通过**（机读头口径见设计 §2.1，"
                    "模板 `.github/ISSUE_TEMPLATE/work-order.md`）：\n\n"
                    + "\n".join(f"- {f}" for f in all_fails)
                    + "\n\n改完正文后 lint 自动复检（轮询版，约 15 分钟名义节奏）。")
        else:
            text = f"{WO_MARKER}\n<!-- fp={cur_fp} -->\n✅ 合同 lint 通过。"
        upsert_comment(repo, number, WO_MARKER, text, only_if_fails=not all_fails)
        print(f"{repo}#{number}: {'FAIL ' + str(len(all_fails)) if all_fails else 'pass'}")
        return True
    # 非 ops 仓新单：BRIEF 6 统一开 ops。无标记评论的新开单补提示一次。
    cur_fp = fp(issue.get("title") or "", issue.get("body") or "")
    existing = find_marker_comment(repo, number, MARKER)
    if existing:
        return False
    text = (f"{MARKER}\n<!-- fp={cur_fp} -->\n"
            f"[cross-repo-ci] 新单统一开 {OWNER}/muse-ops（BRIEF 6）；"
            "本单请在 muse-ops 重开并关此单，存量单原地办结不搬家。")
    upsert_comment(repo, number, MARKER, text)
    print(f"{repo}#{number}: 新单仓提示已补")
    return True

def scan_issues(repo):
    issues = api_paged(f"/repos/{OWNER}/{repo}/issues?state=open&sort=updated&direction=desc")
    done, errors = 0, []
    for issue in issues:
        if "pull_request" in issue:
            continue
        try:
            if scan_one_issue(repo, issue):
                done += 1
        except Exception as e:  # 单项隔离：记录后继续扫其余，不中止整轮
            errors.append(f"{repo}#{issue.get('number')}: {type(e).__name__}: {e}")
            print(f"{repo}#{issue.get('number')}: 本项失败已隔离：{e}", file=sys.stderr)
    return done, errors

def main():
    repos = PRIVATE_REPOS
    if "--repo" in sys.argv:
        repos = [sys.argv[sys.argv.index("--repo") + 1]]
    total, errors = 0, []
    for repo in repos:
        # 仓级兜底隔离：某仓列表读取失败不连带停扫其余仓
        for scan in (scan_prs, scan_issues):
            try:
                done, errs = scan(repo)
                total += done
                errors += errs
            except Exception as e:
                errors.append(f"{repo} {scan.__name__}: {type(e).__name__}: {e}")
                print(f"{repo} {scan.__name__}: 整仓扫描失败已隔离：{e}", file=sys.stderr)
    print(f"cross-repo-ci-poll: 本轮处理 {total} 项（lint v{lint.VERSION}）")
    if errors:
        print(f"cross-repo-ci-poll: {len(errors)} 项失败（已隔离，其余照常承接）：",
              file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
