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
（head/base SHA＋标题正文哈希），指纹未变不重跑——轮询幂等。

私有仓 cross-repo-ci.yml 只留 workflow_dispatch 手动复检入口
（事件触发已停，见各仓 workflow 头注）。muse-pings 本仓 PR 仍走
事件版 cross-repo-ci（公开仓免费、即时），本脚本只扫五个私有仓。

凭据：CLERK_GH_TOKEN（注册表全仓 Issues/PR 读写，同 clerk 分工）。
本地调试：GH_API_TRANSPORT=ghpy 时经 custom.github gh.py 代理调用；
--dry-run 只打印将要回帖的内容、不写。
"""
import hashlib, importlib.util, json, os, subprocess, sys, tempfile, urllib.request

OWNER = "by940528-sudo"
PRIVATE_REPOS = ["muse-ops", "muse-trpg", "muse-btc", "muse-exp", "muse-math"]
MARKER = "<!-- cross-repo-ci-poll -->"
WO_MARKER = "<!-- wo-contract-lint -->"
DRY = "--dry-run" in sys.argv

# ---- 传输层 -------------------------------------------------------------
def api(method, path, data=None):
    if os.environ.get("GH_API_TRANSPORT") == "ghpy":
        cmd = ["python3", os.path.expanduser(
            "~/workspace/custom-connectors/custom.github/bin/gh.py"), method, path]
        if data is not None:
            cmd += ["--data", json.dumps(data)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{method} {path}: {r.stdout[:200]} {r.stderr[:200]}")
        return json.loads(r.stdout) if r.stdout.strip() else None
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        data=json.dumps(data).encode() if data is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {os.environ['CLERK_GH_TOKEN']}",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
        return json.loads(body) if body else None

def api_raw(path):
    """取文件原文（contents raw）；404 返回 None。"""
    try:
        if os.environ.get("GH_API_TRANSPORT") == "ghpy":
            r = subprocess.run(["python3", os.path.expanduser(
                "~/workspace/custom-connectors/custom.github/bin/gh.py"),
                "GET", path, "--raw", "--accept", "application/vnd.github.raw"],
                capture_output=True, text=True)
            return r.stdout if r.returncode == 0 else None
        req = urllib.request.Request(
            f"https://api.github.com{path}",
            headers={"Authorization": f"Bearer {os.environ['CLERK_GH_TOKEN']}",
                     "Accept": "application/vnd.github.raw"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode()
    except Exception:
        return None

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
    comments = api("GET", f"/repos/{OWNER}/{repo}/issues/{number}/comments?per_page=100") or []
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
    listing = api("GET", f"/repos/{OWNER}/{repo}/contents/.github/workflows?ref={head_sha}") or []
    with tempfile.TemporaryDirectory() as td:
        wfdir = os.path.join(td, ".github", "workflows")
        os.makedirs(wfdir)
        for item in listing:
            if item["name"].endswith((".yml", ".yaml")):
                text = api_raw(f"/repos/{OWNER}/{repo}/contents/{item['path']}?ref={head_sha}")
                if text is not None:
                    open(os.path.join(wfdir, item["name"]), "w").write(text)
        return lint.check_workflow_options(td)

def lint_pr(repo, pr):
    """返回 (fails, defer)：defer=True 表示 mergeable 未算出、本轮不落标记。"""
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
        _, board_row = lint.parse_agent(full.get("body"))
        owner, err = local_board_owner(board_row) if board_row is not None else (None, None)
        fails += lint.check_agent_pr(full.get("body"), release, owner, err)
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

def scan_prs(repo):
    prs = api("GET", f"/repos/{OWNER}/{repo}/pulls?state=open&per_page=100") or []
    done = 0
    for pr in prs:
        if pr.get("draft"):
            continue
        cur_fp = fp(pr["head"]["sha"], pr["base"]["sha"],
                    pr.get("title") or "", pr.get("body") or "")
        existing = find_marker_comment(repo, pr["number"], MARKER)
        if existing and f"fp={cur_fp}" in (existing.get("body") or ""):
            continue
        fails, defer = lint_pr(repo, pr)
        if defer:
            print(f"{repo}#{pr['number']}: mergeable 计算中，下轮再判")
            continue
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
        done += 1
        print(f"{repo}#{pr['number']}: {'FAIL ' + str(len(fails)) if fails else 'pass'}")
    return done

# ---- Issue lint ----------------------------------------------------------
_wo_mod = None
def wo_contract_fails(title, body):
    """工单机读头合同 lint：正本 tools/wo-contract-lint.py 在 muse-ops，
    运行时取 main 版执行（单源，不 vendored 防漂移）。取不到则显式报错、
    不冒充通过。"""
    global _wo_mod
    if _wo_mod is None:
        src = api_raw(f"/repos/{OWNER}/muse-ops/contents/tools/wo-contract-lint.py?ref=main")
        if src is None:
            return ["合同 lint 工具取不到（muse-ops tools/wo-contract-lint.py 读取失败）：稍后重跑"]
        mod_spec = importlib.util.spec_from_loader("wo_contract_lint", loader=None)
        mod = importlib.util.module_from_spec(mod_spec)
        exec(compile(src, "wo-contract-lint.py", "exec"), mod.__dict__)
        _wo_mod = mod
    return [f"合同 lint：{e}" for e in _wo_mod.lint(title, body)["errors"]]

def scan_issues(repo):
    issues = api("GET", f"/repos/{OWNER}/{repo}/issues?state=open&per_page=100&sort=updated&direction=desc") or []
    done = 0
    for issue in issues:
        if "pull_request" in issue:
            continue
        number = issue["number"]
        cur_fp = fp(issue.get("title") or "", issue.get("body") or "")
        if repo == "muse-ops":
            existing = find_marker_comment(repo, number, WO_MARKER)
            if existing and f"fp={cur_fp}" in (existing.get("body") or ""):
                continue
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
            done += 1
            print(f"{repo}#{number}: {'FAIL ' + str(len(all_fails)) if all_fails else 'pass'}")
        else:
            # 非 ops 仓新单：BRIEF 6 统一开 ops。无标记评论的新开单补提示一次。
            existing = find_marker_comment(repo, number, MARKER)
            if existing:
                continue
            text = (f"{MARKER}\n<!-- fp={cur_fp} -->\n"
                    f"[cross-repo-ci] 新单统一开 {OWNER}/muse-ops（BRIEF 6）；"
                    "本单请在 muse-ops 重开并关此单，存量单原地办结不搬家。")
            upsert_comment(repo, number, MARKER, text)
            done += 1
            print(f"{repo}#{number}: 新单仓提示已补")
    return done

def main():
    repos = PRIVATE_REPOS
    if "--repo" in sys.argv:
        repos = [sys.argv[sys.argv.index("--repo") + 1]]
    total = 0
    for repo in repos:
        total += scan_prs(repo)
        total += scan_issues(repo)
    print(f"cross-repo-ci-poll: 本轮处理 {total} 项（lint v{lint.VERSION}）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
