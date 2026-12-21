#!/usr/bin/env python3
"""worldbuild — world-builder 影子运行胶水层（by940528-sudo/muse-ops#294，
设计 §3.3/§3.4/§9 Phase 1 任务 3）。

分工：worldio.py（子单 1B）取事实与快照哈希，derive.py（子单 1A）纯函数
判读义务，本模块只做三件胶水事，不另立判读口径：

1. 合同解析：开放工单正文顶部 ```yaml wo 机读头 -> derive contracts
   （needs/close_when/decider/due/origin；无机读头不产合同，义务靠板行面）。
2. 影子产出组装：world 快照 + derive 输出 -> world 孤儿分支文件集
   （world.json、brief.json（BRIEF 正本发布时派生，ops#650）、
   inbox/<代号>.json、inbox/pool.json、inbox/relay.json、
   metrics/latency.json、ci/<检查名>.json 检查结果写回面，
   by940528-sudo/muse-ops#312：成员 git fetch world 分支即可读回
   每项命名检查在各开放 PR 当前头的结论，check_green 谓词同源）。影子期只产出供对比（子单 1E），不执行
   derive 的 actions、不落板行、不关单——现行文员路径照常。
3. 发布：文件集内容哈希去重后单提交推 world 分支（标记与主体同批，
   EXP-0013：哈希写进 world.json 与提交说明，重跑同内容零提交）；
   受管命名空间（world.json、brief.json、inbox/*.json（patrol 产物
   除外，单写者 patrol.py）、metrics/latency.json、ci/*.json）
   全量替换——本轮文件集没有的受管文件从树中删除（成员义务清零后
   旧 inbox 不残留），非受管文件保留；哈希未变但有陈旧受管文件时
   仍发布清理，不被去重挡住。推送失败不强推、degraded 出声，
   下轮事件/轮询自然重试。

防抖 state（derive prev）随 world.json 的 derive_state 字段同批落盘，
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
  python3 worldrun.py publish [--root .] [--branch world]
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
import store  # noqa: E402 写板单点（ops#647）
import teamlib  # noqa: E402 fetch 显式 refspec 唯一实现

FRESH_SKIP_SEC = 240  # ops#498 新鲜守卫：年龄 <240 秒的补漏型触发跳过


# ---------------------------------------------------------------- 合同解析


# ---------------------------------------------------------------- 影子组装



# - 延迟样本


# ---------------------------------------------------------------- 发布

def _git(root, args, input_bytes=None, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(["git", "-C", root] + args, input=input_bytes,
                       capture_output=True, env=env)
    return p.returncode, p.stdout


def _is_managed(path):
    """受管命名空间：derive 产出自有文件，全量替换（见文件头
    第 3 点）。inbox/patrol.{json,md} 是巡查产物（ops#650 第 20
    条改发布 world），单写者为 patrol.py，不在本发布面受管删除
    之列。"""
    return (path in ("world.json", inbox.BRIEF_FILE,
                     "metrics/latency.json",
                     "metrics/stale-lease.json",
                     "metrics/rest-counts.json",
                     "proposals/proposals.json")
            or (path.startswith("inbox/") and path.endswith(".json")
                and "/" not in path[len("inbox/"):]
                and path != "inbox/patrol.json")
            or (path.startswith("ci/") and path.endswith(".json")
                and "/" not in path[len("ci/"):]))


_DAILY_PAGE_RE = re.compile(r"^metrics/\d{4}-\d{2}-\d{2}\.md$")


def publish_files(root, files, digest, branch="world", push=True):
    """文件集经 store.publish 单提交推孤儿分支（GitBackend 本地
    git，ops#647）：与分支上现有 derive 哈希相同且无陈旧受管
    文件则零提交（幂等重跑，EXP-0013）；受管命名空间全量替换
    （删陈旧成员 inbox 等），保留分支上非受管文件；推送失败
    不强推、degraded 出声。返回 {published, commit, degraded,
    reason}。"""
    backend = store.GitBackend(root, push=push, ident="worldbuild")
    degraded = []

    def plan():
        parent = backend.head(branch)
        stale = [p for p in backend.list_paths(branch)
                 if _is_managed(p) and p not in files] if parent else []
        if parent:
            _st, text, _sha = backend.get_contents(
                store.REPO, "world.json", branch=branch)
            old = None
            if text:
                try:
                    old = json.loads(text).get("derive_hash")
                except (ValueError, UnicodeDecodeError):
                    old = None
            unpublished = []
            for path, content in sorted(files.items()):
                if not _DAILY_PAGE_RE.match(path):
                    continue
                _st, cur, _sha = backend.get_contents(
                    store.REPO, path, branch=branch)
                if cur != content:
                    unpublished.append(path)
            if old == digest and not stale and not unpublished:
                raise _DedupSkip(parent)
        entries = [(p, None) for p in stale]
        entries += [(p, files[p]) for p in sorted(files)]
        return entries, None, parent

    try:
        store.Store(backend).publish(
            plan,
            f"world derive {digest[:12]} (by940528-sudo/muse-ops#294)",
            branch=branch, retries=2, on_retry=lambda *a: None)
    except _DedupSkip as e:
        return {"published": False, "commit": e.parent,
                "degraded": degraded, "reason": "影子内容哈希未变，去重跳过"}
    except store.WriteError as e:
        return {"published": False, "commit": backend.last_commit,
                "degraded": degraded + [f"发布失败：{e.detail}"],
                "reason": "推送失败，下轮重试" if push else "发布失败"}
    return {"published": True, "commit": backend.last_commit,
            "degraded": degraded, "reason": "影子内容已变"}


class _DedupSkip(Exception):
    def __init__(self, parent):
        self.parent = parent


def fetch_brief_file(api, root, branch):
    """发布时取 BRIEF 正本派生 brief.json（ops#650 第 5 条）：
    Actions 侧每轮 1 次 REST，成员侧零 REST。正本读不到/坏档
    不静默删 brief——保留 world 上一轮派生物并 degraded 出声
    （成员读到的 brief_ver 即实际版号，不冒充新鲜）；上一轮也
    没有则本轮不带 brief、degraded 明说。返回 (文本|None,
    degraded|None)。"""
    import base64
    err = None
    try:
        status, data = api(
            "GET", inbox.BRIEF_REPO,
            f"contents/{inbox.BRIEF_PATH}?ref=main")
        if status != 200 or not isinstance(data, dict) \
                or "content" not in data:
            err = f"status={status}"
        else:
            text = base64.b64decode(data["content"]).decode("utf-8")
            return inbox.brief_file(text), None
    except Exception as e:  # noqa: BLE001 降级明说
        err = f"{type(e).__name__}: {e}"
    prev = inbox.read_branch_file(root, branch, inbox.BRIEF_FILE)
    if prev:
        return prev, (f"BRIEF 正本读取失败（{err}），world 保留上一轮"
                      " brief 派生物（brief_ver 以文件内为准）")
    return None, (f"BRIEF 正本读取失败（{err}）且 world 无上一轮"
                  " brief，本轮发布不带 brief.json")


def _brief_for_publish(api, root, branch, degraded, snapshot):
    """取 brief 派生物；degraded 记入快照面（同每日页口径）。"""
    text, deg = fetch_brief_file(api, root, branch)
    if deg:
        degraded.append(deg)
        snapshot["degraded"] = degraded + list(
            snapshot.get("degraded") or [])
    return text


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


def run_publish(root=".", branch="world", event_name="", event_path="",
               seed_days=3, dry_run=False, api=None, now=None,
               daily_pages_fn=None):
    """一轮影子运行：读 prev（world 分支）-> worldio 组装快照 ->
    derive -> 文件集 -> 去重发布。返回摘要 dict。"""
    import gh, worldio  # 1B 适配层；缺失即明确报错，不冒充影子在跑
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
            prev_state = prev.get("derive_state")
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
            "derive_hash": (prev or {}).get("derive_hash"),
            "obligations": None, "pool": None, "inbox_members": [],
            "daily_pages": [], "contracts": None,
            "rest": {"total": 0, "errors": 0, "by_repo": {},
                     "by_kind": {}, "by_status": {}},
            "latency": inbox.latency_summary(samples),
            "degraded": degraded,
        }
    if prev is None:
        prev = seed_prev(now, seed_days, gh.repo_fulls())
        degraded.append(
            f"无 prev 快照：以 {seed_days} 天窗口水位种子首拉，"
            "窗口外未更新实体暂不在事实面（1E diff 归因项）")
    transport_mod = None
    if api is None:
        from gh import transport as transport_mod
        api = transport_mod.call_api
    snapshot = worldio.assemble_snapshot(api, repo_root=root, prev=prev,
                                         now=now)
    if transport_mod is not None:
        # 文档读数单桶契约（ops#807）：先以 clerk-pat 凭据直读
        # /rate_limit 作唯一 readings（不计 core 额度），再收口
        # 分桶计数（ops#437，探针自身调用进分桶）。快照包络
        # readings 混子桶/graphql，只留进程内，不入文档。
        probe = None
        if os.environ.get("CLERK_GH_TOKEN"):
            probe = transport_mod.probe_core_reading(
                "clerk-pat", "worldbuild",
                auth="env:CLERK_GH_TOKEN", auth_label="clerk-pat")
        doc_readings, probe_status = \
            transport_mod.single_doc_readings(
                probe, "clerk-pat", "worldbuild")
        snapshot["rest_buckets"] = transport_mod.snapshot_counts()
        # 包络与无池别裸标量不随快照入档（world.json 同样是
        # 档案面），只留已校验单读数与分桶计数。
        snapshot["rest_buckets"].pop("readings", None)
        only = doc_readings[0] if doc_readings else {}
        snapshot["rest_buckets"]["last_used"] = only.get("used")
        snapshot["rest_buckets"]["last_remaining"] = \
            only.get("remaining")
        snapshot["rest_buckets"]["last_reset"] = only.get("reset")
        snapshot["rest_buckets"]["doc_readings"] = doc_readings
        snapshot["rest_buckets"]["readings_probe"] = probe_status
    snapshot["degraded"] = degraded + list(snapshot.get("degraded") or [])
    event_at = inbox.event_time_from_payload(event_name, payload)
    if event_at is not None:
        samples.append({"event": event_name, "event_at": int(event_at),
                        "published_at": now,
                        "delay_s": max(0, int(now - event_at))})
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
    brief_text = _brief_for_publish(api, root, branch, degraded, snapshot)
    files, result, digest = inbox.build_world(
        snapshot, now, prev_state=prev_state, latency_samples=samples,
        daily_pages=daily_pages, brief_file_text=brief_text)
    # 哈希标记与主体同批：写进 world.json 后再发布（EXP-0013）
    world_doc = json.loads(files["world.json"])
    world_doc["derive_hash"] = digest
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
        "derive_hash": digest,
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
