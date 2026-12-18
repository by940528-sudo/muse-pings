#!/usr/bin/env python3
"""worldbuild — world-builder 影子运行胶水层（by940528-sudo/muse-ops#294，
设计 §3.3/§3.4/§9 Phase 1 任务 3）。

分工：worldio.py（子单 1B）取事实与快照哈希，derive.py（子单 1A）纯函数
判读义务，本模块只做三件胶水事，不另立判读口径：

1. 合同解析：开放工单正文顶部 ```yaml wo 机读头 -> derive contracts
   （needs/close_when/decider/due/origin；无机读头不产合同，义务靠板行面）。
2. 影子产出组装：world 快照 + derive 输出 -> world 孤儿分支文件集
   （world.json、inbox/<代号>.json、inbox/pool.json、inbox/relay.json、
   metrics/latency.json、ci/<检查名>.json 检查结果写回面，
   by940528-sudo/muse-ops#312：成员 git fetch world 分支即可读回
   每项命名检查在各开放 PR 当前头的结论，check_green 谓词同源）。影子期只产出供对比（子单 1E），不执行
   derive 的 actions、不落板行、不关单——现行文员路径照常。
3. 发布：文件集内容哈希去重后单提交推 world 分支（标记与主体同批，
   EXP-0013：哈希写进 world.json 与提交说明，重跑同内容零提交）；
   受管命名空间（world.json、inbox/*.json、metrics/latency.json、ci/*.json）
   全量替换——本轮文件集没有的受管文件从树中删除（成员义务清零后
   旧 inbox 不残留），非受管文件保留；哈希未变但有陈旧受管文件时
   仍发布清理，不被去重挡住。推送失败不强推、degraded 出声，
   下轮事件/轮询自然重试。

防抖 state（derive prev）随 world.json 的 shadow_state 字段同批落盘，
下轮读回作 prev——义务出现/消解防抖跨运行连续，不靠进程内存。

首拉种子：world 分支无 prev 时不全量首拉（历史 PR 补取约 3 请求/张，
会烧共享 REST 配额，子单 1B 未决点），以 seed_days 窗口水位起步，
窗口外未更新实体暂不在事实面、degraded 明说，供 1E diff 归因；
实体一有更新即被增量纳入，影子面随运行自愈。

事件腿延迟：每次运行把触发事件时刻（载荷可得时）与产出时刻记进
metrics/latency.json 的样本环（最近 500 条），P50/P95 由样本现算；
样本随文件集同批发布。延迟样本是易变字段，不进内容哈希判据的
事实面——哈希只算 world 快照 content_hash 与 inbox 义务面，
样本变化本身不触发提交（无新义务时不为记一笔延迟而提交）。

用法（Actions workflow 与本地实测同一入口）：
  python3 worldrun.py shadow [--root .] [--branch world]
      [--event-name pull_request] [--event-path $GITHUB_EVENT_PATH]
      [--seed-days 3] [--dry-run]
  打印一行 JSON 摘要：published/content_hash/obligations/rest/degraded。
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import inbox  # noqa: E402 纯判读核心（判据层）
import teamlib  # noqa: E402 fetch 显式 refspec 唯一实现

FRESH_SKIP_SEC = 240  # ops#498 新鲜守卫：年龄 <240 秒的补漏型触发跳过


# ---------------------------------------------------------------- 合同解析


# ---------------------------------------------------------------- 影子组装


def auto_close_mode(root="."):
    """自动关单开关现读（clerk/auto-close-mode，ops#303 回滚口径）：
    内容 A/B；缺失/不可解析按 B（宁可提议不误关）。"""
    try:
        with open(os.path.join(root, "clerk", "auto-close-mode"),
                  encoding="utf-8") as f:
            mode = f.read().strip().upper()
    except OSError:
        return "B"
    return mode if mode in ("A", "B") else "B"


# ---------------------------------------------------------------- 延迟样本


# ---------------------------------------------------------------- 发布

def _git(root, args, input_bytes=None, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(["git", "-C", root] + args, input=input_bytes,
                       capture_output=True, env=env)
    return p.returncode, p.stdout


def _is_managed(path):
    """受管命名空间：影子产出自有文件，全量替换（见文件头第 3 点）。"""
    return (path in ("world.json", "metrics/latency.json",
                     "metrics/stale-lease-shadow.json",
                     "metrics/rest-counts.json",
                     "proposals/proposals.json")
            or (path.startswith("inbox/") and path.endswith(".json")
                and "/" not in path[len("inbox/"):])
            or (path.startswith("ci/") and path.endswith(".json")
                and "/" not in path[len("ci/"):]))


def _stale_managed(root, parent, files):
    """父树里本轮文件集没有的受管文件（陈旧成员 inbox 等）。"""
    if not parent:
        return []
    rc, out = _git(root, ["ls-tree", "-r", "--name-only", "-z", parent])
    if rc != 0:
        return []
    return [p for p in out.decode("utf-8", "replace").split("\0")
            if p and _is_managed(p) and p not in files]


_DAILY_PAGE_RE = re.compile(r"^metrics/\d{4}-\d{2}-\d{2}\.md$")


def _unpublished_daily_pages(root, parent, files):
    """文件集里与父树内容不同的每日五个数页（新页保底发布，
    不被 shadow 哈希去重挡住；ops#493 板行 3296）。"""
    out = []
    for path, text in sorted(files.items()):
        if not _DAILY_PAGE_RE.match(path):
            continue
        rc, blob = _git(root, ["show", f"{parent}:{path}"])
        if rc != 0 or blob.decode("utf-8", "replace") != text:
            out.append(path)
    return out


def publish_files(root, files, digest, branch="world", push=True):
    """文件集单提交推孤儿分支：与分支上现有 shadow 哈希相同且无陈旧
    受管文件则零提交（幂等重跑，EXP-0013）；受管命名空间全量替换
    （删陈旧成员 inbox 等），保留分支上非受管文件；推送失败不强推。
    返回 {published, commit, degraded, reason}。"""
    degraded = []
    if push:
        _git(root, teamlib.fetch_args(branch))  # 显式 refspec，防单分支克隆冻结 origin/<branch>
    parent = ""
    for ref in (f"origin/{branch}", f"refs/heads/{branch}"):
        rc, out = _git(root, ["rev-parse", "--verify", "-q", ref])
        if rc == 0 and out.strip():
            parent = out.strip().decode()
            break
    if parent:
        rc, out = _git(root, ["show", f"{parent}:world.json"])
        if rc == 0:
            try:
                old = json.loads(out.decode()).get("shadow_hash")
            except (ValueError, UnicodeDecodeError):
                old = None
            if old == digest and not _stale_managed(root, parent, files) \
                    and not _unpublished_daily_pages(root, parent, files):
                return {"published": False, "commit": parent,
                        "degraded": degraded,
                        "reason": "影子内容哈希未变，去重跳过"}
    import tempfile
    fd, index = tempfile.mkstemp(prefix="worldbuild-index-")
    os.close(fd)
    os.unlink(index)
    env = {"GIT_INDEX_FILE": index}
    try:
        rc, _ = _git(root, ["read-tree", parent or "--empty"],
                     env_extra=env)
        if rc != 0:
            return {"published": False, "commit": "",
                    "degraded": degraded + [f"read-tree 失败 rc={rc}"],
                    "reason": "发布失败"}
        for path in _stale_managed(root, parent, files):
            rc, _ = _git(root, ["update-index", "--force-remove", "--",
                                path], env_extra=env)
            if rc != 0:
                return {"published": False, "commit": "",
                        "degraded": degraded
                        + [f"update-index 删除陈旧受管 {path} 失败 rc={rc}"],
                        "reason": "发布失败"}
        for path, text in sorted(files.items()):
            rc, out = _git(root, ["hash-object", "-w", "--stdin"],
                           input_bytes=text.encode())
            if rc != 0:
                return {"published": False, "commit": "",
                        "degraded": degraded
                        + [f"hash-object {path} 失败 rc={rc}"],
                        "reason": "发布失败"}
            blob = out.strip().decode()
            rc, _ = _git(root, ["update-index", "--add", "--cacheinfo",
                                f"100644,{blob},{path}"], env_extra=env)
            if rc != 0:
                return {"published": False, "commit": "",
                        "degraded": degraded
                        + [f"update-index {path} 失败 rc={rc}"],
                        "reason": "发布失败"}
        rc, out = _git(root, ["write-tree"], env_extra=env)
        if rc != 0:
            return {"published": False, "commit": "",
                    "degraded": degraded + [f"write-tree 失败 rc={rc}"],
                    "reason": "发布失败"}
        tree = out.strip().decode()
    finally:
        if os.path.exists(index):
            os.unlink(index)
    args = ["commit-tree", tree, "-m",
            f"world shadow {digest[:12]} (by940528-sudo/muse-ops#294)"]
    if parent:
        args += ["-p", parent]
    ident = {k: os.environ.get(k) or v for k, v in (
        ("GIT_AUTHOR_NAME", "worldbuild"),
        ("GIT_AUTHOR_EMAIL", "worldbuild@localhost"),
        ("GIT_COMMITTER_NAME", "worldbuild"),
        ("GIT_COMMITTER_EMAIL", "worldbuild@localhost"))}
    rc, out = _git(root, args, env_extra=ident)
    if rc != 0:
        return {"published": False, "commit": "",
                "degraded": degraded + [f"commit-tree 失败 rc={rc}"],
                "reason": "发布失败"}
    commit = out.strip().decode()
    rc, _ = _git(root, ["update-ref", f"refs/heads/{branch}", commit])
    if rc != 0:
        return {"published": False, "commit": commit,
                "degraded": degraded + [f"update-ref 失败 rc={rc}"],
                "reason": "发布失败"}
    if push:
        rc, _ = _git(root, ["push", "-q", "origin", branch])
        if rc != 0:
            return {"published": False, "commit": commit,
                    "degraded": degraded
                    + [f"push origin {branch} 失败 rc={rc}，"
                       f"本地提交 {commit[:12]} 未推送、不强推"],
                    "reason": "推送失败，下轮重试"}
    return {"published": True, "commit": commit, "degraded": degraded,
            "reason": "影子内容已变"}


# ---------------------------------------------------------------- 主流程

def fresh_skip_reason(event_name, payload, prev, now):
    """新鲜守卫（by940528-sudo/muse-ops#498）：补漏型触发
    （schedule 轮询、门铃 stale-refresh）在 prev world.json 年龄
    <240 秒时跳过本轮、零 REST——多成员门铃同窗触发与 schedule
    撞车只真正跑一轮，REST 上限由此封顶。真实实体事件（跨仓
    转发 pull_request/issues/issue_comment）与 workflow_dispatch
    不拦：实体刚变而快照恰新鲜时仍须重读。返回跳过理由或 None。"""
    if event_name == "repository_dispatch":
        cp = (payload or {}).get("client_payload") or {}
        if cp.get("event") != "stale-refresh":
            return None
    elif event_name != "schedule":
        return None
    gen = (prev or {}).get("generated_at")
    if isinstance(gen, (int, float)) and now - gen < FRESH_SKIP_SEC:
        return (f"world 新鲜（age={int(now - gen)}s < {FRESH_SKIP_SEC}s），"
                f"{event_name} 补漏触发跳过（ops#498 新鲜守卫）")
    return None


def seed_prev(now, seed_days, repos):
    """无 prev 时的窗口种子：只给水位，不给事实（见文件头）。"""
    since = datetime.fromtimestamp(
        now - seed_days * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"watermarks": {repo: since for repo in repos},
            "facts": {"prs": [], "issues": [], "branches": []}}


def run_shadow(root=".", branch="world", event_name="", event_path="",
               seed_days=3, dry_run=False, api=None, now=None,
               daily_pages_fn=None):
    """一轮影子运行：读 prev（world 分支）-> worldio 组装快照 ->
    derive -> 文件集 -> 去重发布。返回摘要 dict。"""
    import worldio  # 1B 适配层；缺失即明确报错，不冒充影子在跑
    if now is None:
        now = int(time.time())
    # 显式 refspec，防单分支克隆冻结 origin/<branch>；返回码留给
    # 每日页守卫（fetch 失败不以 stale ref 判既有页，见
    # daily_pages_guarded），影子主产出照常。
    fetch_rc, _ = _git(root, teamlib.fetch_args(branch))
    prev_text = inbox.read_branch_file(root, branch, "world.json")
    prev = None
    prev_state = None
    samples = []
    degraded = []
    if prev_text:
        try:
            prev = json.loads(prev_text)
            prev_state = prev.get("shadow_state")
        except ValueError:
            degraded.append("world 分支 prev world.json 解析失败，"
                            "按种子重起（事实面重建）")
            prev = None
    lat_text = inbox.read_branch_file(root, branch, "metrics/latency.json")
    if lat_text:
        try:
            samples = json.loads(lat_text).get("samples") or []
        except ValueError:
            samples = []
    payload = None
    if event_path and os.path.exists(event_path):
        try:
            with open(event_path, encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, ValueError):
            payload = None
    skip = fresh_skip_reason(event_name, payload, prev, now)
    if skip and not dry_run:
        return {
            "published": False, "skipped": True, "reason": skip,
            "commit": "", "content_hash": (prev or {}).get(
                "content_hash"),
            "shadow_hash": (prev or {}).get("shadow_hash"),
            "obligations": None, "pool": None, "inbox_members": [],
            "daily_pages": [], "contracts": None,
            "rest": {"total": 0, "errors": 0, "by_repo": {},
                     "by_kind": {}, "by_status": {}},
            "latency": inbox.latency_summary(samples),
            "degraded": degraded,
        }
    if prev is None:
        prev = seed_prev(now, seed_days, worldio.repo_fulls())
        degraded.append(
            f"无 prev 快照：以 {seed_days} 天窗口水位种子首拉，"
            "窗口外未更新实体暂不在事实面（1E diff 归因项）")
    transport_mod = None
    if api is None:
        import team_transport
        transport_mod = team_transport
        api = team_transport.call_api
    snapshot = worldio.assemble_snapshot(api, repo_root=root, prev=prev,
                                         now=now)
    if transport_mod is not None:
        # 收口分桶计数（ops#437）：纯本地读进程内计数，零 REST。
        snapshot["rest_buckets"] = transport_mod.snapshot_counts()
    snapshot["degraded"] = degraded + list(snapshot.get("degraded") or [])
    event_at = inbox.event_time_from_payload(event_name, payload)
    if event_at is not None:
        samples.append({"event": event_name, "event_at": int(event_at),
                        "published_at": now,
                        "delay_s": max(0, int(now - event_at))})
    prev_shadow_since = ((prev or {}).get("shadow") or {}).get(
        "stale_lease_shadow_since")
    # 每日五个数（ops#493 板行 3296）：缺页才生成（每日一次
    # 重算、回补近 14 天缺页），失败 degraded 出声不冒充产出，
    # 不阻断影子主产出。
    daily_pages = {}
    try:
        # 每日五个数页由命令层注入生成函数（metrics_daily，R2：
        # 构建不依赖指标呈现）；未注入则不生成、不冒充产出。
        daily_pages, daily_degraded = (
            daily_pages_fn(root, branch, api, now, fetch_rc)
            if daily_pages_fn else ({}, None))
        if daily_degraded:
            degraded.append(daily_degraded)
            snapshot["degraded"] = degraded + list(
                snapshot.get("degraded") or [])
    except Exception as e:  # noqa: BLE001 降级明说
        degraded.append(f"每日五个数生成失败：{e}")
        snapshot["degraded"] = degraded + list(
            snapshot.get("degraded") or [])
    files, result, digest = inbox.build_shadow(
        snapshot, now, prev_state=prev_state, latency_samples=samples,
        mode=auto_close_mode(root), shadow_since=prev_shadow_since,
        root=root, daily_pages=daily_pages)
    # 哈希标记与主体同批：写进 world.json 后再发布（EXP-0013）
    world_doc = json.loads(files["world.json"])
    world_doc["shadow_hash"] = digest
    files["world.json"] = inbox._json_text(world_doc)
    if dry_run:
        pub = {"published": False, "commit": "", "degraded": [],
               "reason": "dry-run 不发布"}
    else:
        pub = publish_files(root, files, digest, branch=branch)
    return {
        "published": pub["published"], "reason": pub["reason"],
        "commit": pub.get("commit", ""),
        "content_hash": snapshot.get("content_hash"),
        "shadow_hash": digest,
        "obligations": result["metrics"]["obligations"],
        "pool": result["metrics"]["pool"],
        "inbox_members": sorted(result["inbox"],
                                key=teamlib.member_sort_key),
        "daily_pages": sorted(daily_pages),
        "contracts": len(inbox.parse_contracts(snapshot["facts"].get("issues"))),
        "rest": snapshot.get("rest"),
        "latency": inbox.latency_summary(samples),
        "degraded": snapshot["degraded"] + pub.get("degraded", []),
    }


def main(argv=None):
    """兼容入口：命令层正路在 worldrun（每日页注入）；本入口只
    转调，避免 workflow/旧调用点改名。构建本体不调呈现/指标层。"""
    import worldrun
    return worldrun.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
