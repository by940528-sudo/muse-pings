#!/usr/bin/env python3
"""跨仓 CI lint（设计 §8 Phase 0，by940528-sudo/muse-ops#261/#269 未决2）。

正本：by940528-sudo/muse-ops .github/scripts/cross-repo-ci-lint.py；
其余仓同版 vendored 副本，改口径先改正本再同步各仓（版本号见 VERSION）。
覆盖 BRIEF 4/6/8/9/11/17 的机械部分：
 4 PR base 校验＋正文必填栏；6 新单仓 lint；8 引用防误链；
 9 落后/冲突；11 中大件先例核对非空；17 archive 落点。
仓清单与 muse-pings teamlib.REPO_REGISTRY 对齐（六仓，含 muse-math）。
"""
import json, os, re, subprocess, sys

VERSION = "1"
OWNER = "by940528-sudo"
# 仓全名 -> (ref 短名, PR 目标分支)
REPOS = {
    "muse-ops": ("ops", "main"), "muse-pings": ("pings", "main"),
    "muse-exp": ("exp", "main"), "muse-math": ("math", "main"),
    "TRPG-muse": ("trpg", "dev"), "muse-btc": ("btc", "dev"),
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

def check_new_issue(repo, action="opened"):
    if action == "opened" and repo != "muse-ops":
        return [f"新单统一开 {OWNER}/muse-ops（BRIEF 6），本单开在 {repo}；存量单原地办结不搬家"]
    return []

def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)

def check_behind_conflict(base_sha, head_sha, exempt_behind=False):
    fails = []
    if not exempt_behind and git("merge-base", "--is-ancestor", base_sha, head_sha).returncode != 0:
        fails.append("落后目标分支：提审前合入目标分支最新（BRIEF 9）")
    r = git("merge-tree", "--write-tree", base_sha, head_sha)
    if r.returncode != 0:
        fails.append("与目标分支有冲突：解完冲突再提审（BRIEF 9）")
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
        paths = git("diff", "--name-only", pr["base"]["sha"], pr["head"]["sha"]).stdout.split()
        stat = git("diff", "--numstat", pr["base"]["sha"], pr["head"]["sha"]).stdout
        lines = sum(int(a) + int(d) for a, d, *_ in
                    (l.split("\t") for l in stat.splitlines())
                    if a.isdigit() and d.isdigit())
        if not release:
            fails += check_precedent(pr.get("title"), pr.get("body"), lines, len(paths), paths)
        readme = open("README.md").read() if os.path.exists("README.md") else ""
        fails += check_archive(paths, readme)
        fails += check_behind_conflict(pr["base"]["sha"], pr["head"]["sha"], release)
    for f in fails:
        print(f"FAIL {f}")
    print(f"cross-repo-ci-lint v{VERSION}: {len(fails)} failures")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
