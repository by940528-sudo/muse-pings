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
  python3 worldbuild.py shadow [--root .] [--branch world]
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

import derive as derive_mod  # noqa: E402 纯函数核心（1A）
import teamlib  # noqa: E402 fetch 显式 refspec 唯一实现
import wakebrief  # noqa: E402 转达攒页/送达义务呈现（ops#308）

SHADOW_VERSION = 1
LATENCY_SAMPLE_CAP = 500
FRESH_SKIP_SEC = 240  # ops#498 新鲜守卫：年龄 <240 秒的补漏型触发跳过
_WO_FENCE = re.compile(r"```yaml wo\s*\n(.*?)```", re.S)


# ---------------------------------------------------------------- 合同解析

def _split_list(text):
    """[a(x, y), b] -> ['a(x, y)', 'b']（括号内逗号不切）。"""
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            if cur.strip():
                out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_contract(issue):
    """一张开放工单事实 -> derive contract 或 None（无机读头）。
    只认模板字段（needs/close_when/decider/due/origin）；注释行跳过，
    解析不了的行不猜——合同缺字段按 derive 的 unknown 口径走。"""
    m = _WO_FENCE.search(issue.get("body") or "")
    if not m:
        return None
    fields = {}
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, val = line.split(":", 1)
        fields[key.strip()] = val.strip()
    if "wo" not in fields and not any(
            k in fields for k in ("needs", "close_when", "decider")):
        return None
    decide = {}
    if fields.get("decide_question"):
        decide["question"] = fields["decide_question"]
    if fields.get("decide_due"):
        decide["due"] = fields["decide_due"]
    if fields.get("decide_default"):
        decide["default"] = fields["decide_default"]
    return {
        "repo": issue.get("repo"), "number": issue.get("number"),
        "needs": _split_list(fields["needs"]) if fields.get("needs") else [],
        "close_when": (_split_list(fields["close_when"])
                       if fields.get("close_when") else []),
        "touches": _split_list(fields["touches"])
        if fields.get("touches") else [],
        "decider": fields.get("decider") or "pool",
        "due": fields.get("due") or None,
        "origin": fields.get("origin") or "",
        "author": issue.get("author") or "",
        "involved": _split_list(fields["involved"])
        if fields.get("involved") else [],
        # decide 三件（3D）：机读头 decide_question/decide_due/
        # decide_default -> derive 合同 decide（问题/到期/默认）
        "decide": decide or None,
        # 合同版本＝机读头原文哈希（§2.1：变更即新版本，回执引用）
        "version": hashlib.sha256(m.group(1).encode()).hexdigest()[:12],
    }


def parse_contracts(issues):
    out = []
    for issue in issues or []:
        if issue.get("state") != "open":
            continue
        c = parse_contract(issue)
        if c:
            out.append(c)
    return out


# ---------------------------------------------------------------- 影子组装

def heartbeats_for_derive(stamps):
    """worldio 戳面 {代号: parse_stamp dict} -> derive 心跳面。
    戳缺失/坏戳不进面（derive 对缺席成员不判 degraded，防误判）。"""
    out = {}
    for member, stamp in (stamps or {}).items():
        # worldio 戳面形状为 at、parse_stamp 形状为 epoch，双形状都认
        # （ops#309：只读 epoch 时影子面心跳恒空、degraded 从未派生）
        if not stamp or not (stamp.get("epoch") or stamp.get("at")):
            continue
        # 门铃心跳能力位（设计 §4.1）：shell blocked／board_read
        # text-only 即能力降级，derive 据此派生 degraded 进池；
        # next_interval_min 只透传旧戳存量字段（新戳不再产生）；
        # derive 心跳过期按身份常量（bai0 2 小时、其余 1 小时）。
        reason = teamlib.capability_degraded(stamp)
        if stamp.get("degraded") and not reason:
            reason = stamp.get("reason") or "能力降级"
        out[member] = {"at": stamp.get("epoch") or stamp.get("at"),
                       "degraded": bool(reason), "reason": reason,
                       "used_pct": stamp.get("used_pct"),
                       "reset_at": stamp.get("reset_at"),
                       "next_interval_min":
                           stamp.get("next_interval_min")}
    return out


def _ci_slug(name):
    """检查名 -> ci/ 文件名 slug（保留可读性，非法字符折叠为 -；
    原名在文件内 check 字段，slug 撞名由调用方加哈希后缀）。"""
    slug = re.sub(r"[^0-9A-Za-z._-]+", "-", str(name or "")).strip("-.")
    return slug or "unnamed"


def ci_files(facts, now):
    """检查事实 -> {ci/<检查名>.json: 文本} 写回文件集（设计
    §4.3.4 world/ci/<检查名>.json 在 world 分支的落点）。
    每文件：{check, generated_at, entries:[{repo, pr, id, head_sha,
    status, conclusion, at, source}]}，只收开放 PR 读数；head_sha
    原样保留读数自带的头——无头条目不替填 PR 当前头（填了等于给
    无头结论盖当前头戳，读回方无从分辨），旧头条目保留旧头，读回
    方按头绑定判 unknown；检查事实取不到的 PR 不造条目。同 PR
    同名多跑全部保留（板行 2128：折叠只留最新一条会丢有效结论
    ——success 先、cancelled 后只剩 cancelled，写回读回判红而
    derive 直读判绿），id 一并保留供读回方判多跑先后，有效结论
    由读回方 _effective_check 同口径判读；仅精确重复条目去重
    （重跑同内容零变化）。同 slug 不同原名加短哈希后缀防互覆。"""
    by_check = {}
    for pr in (facts or {}).get("prs") or []:
        if pr.get("state") != "open":
            continue
        for c in pr.get("checks") or []:
            if not isinstance(c, dict) or not c.get("name"):
                continue
            rid = c.get("id")
            by_check.setdefault(str(c["name"]), []).append({
                "repo": pr.get("repo"), "pr": pr.get("number"),
                "id": rid if isinstance(rid, int)
                and not isinstance(rid, bool) else None,
                "head_sha": c.get("head_sha") or "",
                "status": c.get("status") or "",
                "conclusion": c.get("conclusion") or "",
                "at": c.get("at") or "", "source": c.get("source") or "",
            })
    files, used = {}, {}
    for name in sorted(by_check):
        slug = _ci_slug(name)
        if slug in used and used[slug] != name:
            slug = slug + "-" + hashlib.sha256(
                name.encode()).hexdigest()[:8]
        used[slug] = name
        # 同 PR 同名多跑全部保留（见 docstring 板行 2128）；仅
        # 精确重复去重，排序定序保证同内容重跑零变化。
        seen, uniq = set(), []
        for e in by_check[name]:
            k = json.dumps(e, ensure_ascii=False, sort_keys=True,
                           default=str)
            if k not in seen:
                seen.add(k)
                uniq.append(e)
        entries = sorted(
            uniq,
            key=lambda e: (str(e["repo"]), e["pr"] or 0,
                           e["id"] or 0, str(e["at"]),
                           e["head_sha"], e["status"],
                           e["conclusion"]))
        files[f"ci/{slug}.json"] = _json_text({
            "check": name, "generated_at": now, "entries": entries})
    return files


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


def build_shadow(snapshot, now, prev_state=None, latency_samples=None,
                 mode="A", proposal_records=None, shadow_since=None,
                 stale_auto=None, environ=None, root=None,
                 daily_pages=None):
    """快照 -> (文件集 {path: text}, derive 输出, 内容哈希)。
    哈希只算事实面（快照 content_hash）＋义务面（inbox/pool/relay），
    generated_at/rest/latency 样本不进哈希（同 worldio 口径）。"""
    contracts = parse_contracts(snapshot["facts"].get("issues"))
    result = derive_mod.derive(
        snapshot["facts"], snapshot.get("board") or [], contracts,
        heartbeats_for_derive(snapshot.get("heartbeats")), now,
        prev=prev_state, auto_close_mode=mode,
        proposal_records=proposal_records)
    # stale-lease 影子留档（ops#309 板行 2356）：shadow_since 缺省
    # 取快照自带或本轮 now 起算；would-return 动作与 degraded
    # 义务逐轮留档。auto_enabled 必须反映执行面真实开关——与
    # clerk/team 同走 teamlib.stale_lease_auto_resolve（env
    # override > 仓内文件 clerk/stale-lease-auto > 影子满一周），
    # 不再只按影子一周单算（自动已开报表仍报 false 的误读根源）；
    # auto_source 机读标明判据来源。stale_auto 可注入 (bool,源)
    # 或 bool（夹具/调用方已判读时）。
    if shadow_since is None:
        shadow_since = snapshot.get("stale_lease_shadow_since") or now
    if stale_auto is None:
        auto_enabled, auto_source = teamlib.stale_lease_auto_resolve(
            now, shadow_since=shadow_since, prefixes=("CLERK", "TEAM"),
            environ=environ, root=root)
    elif isinstance(stale_auto, tuple):
        auto_enabled, auto_source = bool(stale_auto[0]), str(stale_auto[1])
    else:
        auto_enabled, auto_source = bool(stale_auto), "injected"
    shadow_doc = {
        "generated_at": now,
        "shadow_since": shadow_since,
        "auto_enabled": auto_enabled,
        "auto_source": auto_source,
        # would-return 以义务面为准（动作面须防抖满 2 轮才出，
        # 影子留档第一轮就须记下将送回池的行）
        "stale_lease": [{"kind": "return-to-pool",
                         "row": o["target"]["ref"],
                         "from_owner": o.get("from_owner"),
                         "expected_gen": o.get("expected_gen"),
                         "evidence": o.get("evidence", "")}
                        for o in result["obligations"]
                        if o.get("kind") == "stale-lease"],
        "degraded": [o for o in result["obligations"]
                     if o.get("kind") == "degraded"],
    }
    world_doc = dict(snapshot)
    world_doc["shadow"] = {
        "version": SHADOW_VERSION,
        "mode": "shadow",
        "contracts": len(contracts),
        "metrics": result["metrics"],
        "notes": result["notes"],
        "actions_proposed_not_executed": result["actions"],
        # 依赖图呈现（§9 行为回归）：needs 链＋blocked_by 边与
        # 满足态随 world 快照发布，不派生总单汇总义务
        "dependency_graph": result.get("dependency_graph") or {},
        # 待关判据（ops#574）：derive.pending_close_verdicts
        # 单点推导随 world 快照发布，面板读本字段标「待关」，
        # 与文员直关同一份判据；活板面推导，归档全集以文员
        # 面为准（见 derive.derive 返回处注）。
        "pending_close": result.get("pending_close") or {},
        "auto_close_mode": mode,
        "proposals": result["proposals"],
        "stale_lease_shadow_since": shadow_since,
        "stale_lease_auto_enabled": shadow_doc["auto_enabled"],
        "stale_lease_auto_source": shadow_doc["auto_source"],
    }
    world_doc["shadow_state"] = result["state"]
    files = {"world.json": _json_text(world_doc)}
    inbox = result["inbox"]
    for member in sorted(inbox):
        files[f"inbox/{member}.json"] = _json_text({
            "member": member, "generated_at": now,
            "obligations": inbox[member]})
    files["inbox/pool.json"] = _json_text({
        "generated_at": now, "obligations": result["pool"],
        # 挂起义务单列（冲突 PR 审查挂起等）：不进可认领池呈现，
        # 呈现层据此显示冲突状态（by940528-sudo/muse-ops#297 冲突呈现核对）。
        "suspended": result.get("suspended") or []})
    _board = snapshot.get("board") or []
    files["inbox/relay.json"] = _json_text({
        "generated_at": now, "relay": result["relay"],
        "page": wakebrief.render_relay_page(result["relay"], _board, now),
        "delivery_obligations": wakebrief.relay_obligations(
            result["relay"], _board, now)})
    ci = ci_files(snapshot["facts"], now)
    files.update(ci)
    # §3.3 proposals/：B 级提议与采纳/驳回统计（驳回率有数可查）
    files["proposals/proposals.json"] = _json_text({
        "generated_at": now, "auto_close_mode": mode,
        "proposals": result["proposals"],
        "stats": result["metrics"]["proposals"]})
    samples = list(latency_samples or [])[-LATENCY_SAMPLE_CAP:]
    files["metrics/latency.json"] = _json_text({
        "generated_at": now, "samples": samples,
        "summary": latency_summary(samples)})
    files["metrics/stale-lease-shadow.json"] = _json_text(shadow_doc)
    # REST 打点计数随既有提交捎带（ops#437 行 A）：worldio RestMeter
    # 汇总＋transport 收口分桶（方法+模板+仓+凭据身份）与最近
    # used/remaining，同批进 world 分支提交，不进内容哈希（同
    # latency 口径：只有计数变化不单独发布）。消费者为采集器
    # team-quota-sync（行 B）。
    files["metrics/rest-counts.json"] = _json_text({
        "generated_at": now, "source": "worldbuild",
        "rest": snapshot.get("rest"),
        "buckets": (snapshot.get("rest_buckets") or {}).get("buckets"),
        "total": (snapshot.get("rest_buckets") or {}).get("total"),
        "last_used": (snapshot.get("rest_buckets") or {}).get("last_used"),
        "last_remaining": (snapshot.get("rest_buckets") or {}).get(
            "last_remaining"),
        "interval_start": (snapshot.get("rest_buckets") or {}).get(
            "interval_start"),
        "interval_end": (snapshot.get("rest_buckets") or {}).get(
            "interval_end")})
    # 每日五个数页（ops#493 板行 3296，设计 §3.3）：只带本轮
    # 新生成页进文件集，已有页非受管、发布时保留不删；新页
    # 发布由 publish_files 的未发布页检查保底，不进 digest
    # （进 digest 会在次轮无新页时哈希翻转多发一提交）。
    if daily_pages:
        files.update(daily_pages)
    core = {
        "world": snapshot.get("content_hash"),
        "inbox": {m: [o["id"] for o in obs]
                  for m, obs in sorted(inbox.items())},
        "pool": [o["id"] for o in result["pool"]],
        "relay": result["relay"],
        "state": {k: [v.get("streak"), v.get("shown")]
                  for k, v in sorted(result["state"].items())},
        # ci 写回面内容进哈希（generated_at 易变不进）：检查结论
        # 变化即使义务面未变也要发布，读回方才看得到新结论。
        "ci": {path: hashlib.sha256(
            re.sub(r'"generated_at": \d+', '"generated_at": 0',
                   text).encode()).hexdigest()
               for path, text in sorted(ci.items())},
    }
    digest = hashlib.sha256(
        json.dumps(core, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    return files, result, digest


def _json_text(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      indent=1) + "\n"


# ---------------------------------------------------------------- 延迟样本

def percentile(values, q):
    """最近秩分位（q=50/95）；空样本 None，不冒充有数。"""
    if not values:
        return None
    vals = sorted(values)
    rank = max(1, -(-q * len(vals) // 100))
    return vals[min(rank, len(vals)) - 1]


def latency_summary(samples):
    """样本 [{event, delay_s}] -> 按事件型与合并的 P50/P95（秒）。"""
    by_event = {}
    for s in samples or []:
        if s.get("delay_s") is None:
            continue
        by_event.setdefault(s.get("event") or "unknown", []).append(
            s["delay_s"])
    out = {}
    all_vals = []
    for event, vals in sorted(by_event.items()):
        out[event] = {"n": len(vals), "p50_s": percentile(vals, 50),
                      "p95_s": percentile(vals, 95)}
        all_vals += vals
    if all_vals:
        out["all"] = {"n": len(all_vals),
                      "p50_s": percentile(all_vals, 50),
                      "p95_s": percentile(all_vals, 95)}
    return out


def event_time_from_payload(event_name, payload):
    """事件载荷 -> 事件发生时刻 epoch 或 None（取不到不猜）。
    pull_request/issues/issue_comment 取实体 updated_at/created_at；
    repository_dispatch 取 client_payload.sent_at（转发端自带）；
    schedule/workflow_dispatch 无事件时刻，样本只记运行不记延迟。"""
    if not payload:
        return None
    candidates = []
    if event_name == "repository_dispatch":
        candidates = [(payload.get("client_payload") or {}).get("sent_at")]
    elif event_name == "issue_comment":
        candidates = [(payload.get("comment") or {}).get("created_at")]
    elif event_name == "pull_request":
        pr = payload.get("pull_request") or {}
        candidates = [pr.get("updated_at"), pr.get("created_at")]
    elif event_name == "issues":
        issue = payload.get("issue") or {}
        candidates = [issue.get("updated_at"), issue.get("created_at")]
    for cand in candidates:
        t = derive_mod.parse_time(cand)
        if t is not None:
            return t
    return None


# ---------------------------------------------------------------- 发布

def _git(root, args, input_bytes=None, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(["git", "-C", root] + args, input=input_bytes,
                       capture_output=True, env=env)
    return p.returncode, p.stdout


def read_branch_file(root, branch, path):
    """读 origin/<branch>:<path> 文本；分支/文件不存在 -> None。"""
    rc, out = _git(root, ["show", f"origin/{branch}:{path}"])
    if rc != 0:
        return None
    return out.decode("utf-8", "replace")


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


def existing_daily_pages(root, branch="world"):
    """world 分支已有每日五个数页日期集合。读失败抛错：返回空集
    会与真首跑不可区分、按首跑重生成昨日页静默覆盖既有页，
    违反「已有页面不重写」（pings#160 复核 bai11 评论
    7716990971）；调用方 except 转 degraded、不生成。"""
    rc, out = _git(root, ["ls-tree", "-r", "--name-only",
                          f"origin/{branch}", "--", "metrics"])
    if rc != 0:
        raise RuntimeError(
            f"ls-tree origin/{branch} metrics 失败 rc={rc}，"
            "既有每日页不可判，不生成")
    dates = set()
    for path in out.decode("utf-8", "replace").splitlines():
        if _DAILY_PAGE_RE.match(path.strip()):
            dates.add(path.strip()[len("metrics/"):-len(".md")])
    return dates


def daily_pages_guarded(root, branch, api, now, fetch_rc):
    """每日页生成守卫：world fetch 失败时不以 stale origin/<branch>
    判既有页（远端已有昨日页会被重生成并保底发布覆盖），跳过
    生成并返回 degraded 说明；影子主产出不受影响。返回
    (pages, degraded_msg_or_None)。"""
    if fetch_rc != 0:
        return {}, (f"world 分支 fetch 失败 rc={fetch_rc}，跳过每日"
                    "五个数生成（不以 stale ref 判既有页）")
    import metrics_daily
    return metrics_daily.missing_pages(
        root, api, now, existing_daily_pages(root, branch)), None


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
               seed_days=3, dry_run=False, api=None, now=None):
    """一轮影子运行：读 prev（world 分支）-> worldio 组装快照 ->
    derive -> 文件集 -> 去重发布。返回摘要 dict。"""
    import worldio  # 1B 适配层；缺失即明确报错，不冒充影子在跑
    if now is None:
        now = int(time.time())
    # 显式 refspec，防单分支克隆冻结 origin/<branch>；返回码留给
    # 每日页守卫（fetch 失败不以 stale ref 判既有页，见
    # daily_pages_guarded），影子主产出照常。
    fetch_rc, _ = _git(root, teamlib.fetch_args(branch))
    prev_text = read_branch_file(root, branch, "world.json")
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
    lat_text = read_branch_file(root, branch, "metrics/latency.json")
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
            "latency": latency_summary(samples),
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
    event_at = event_time_from_payload(event_name, payload)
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
        daily_pages, daily_degraded = daily_pages_guarded(
            root, branch, api, now, fetch_rc)
        if daily_degraded:
            degraded.append(daily_degraded)
            snapshot["degraded"] = degraded + list(
                snapshot.get("degraded") or [])
    except Exception as e:  # noqa: BLE001 降级明说
        degraded.append(f"每日五个数生成失败：{e}")
        snapshot["degraded"] = degraded + list(
            snapshot.get("degraded") or [])
    files, result, digest = build_shadow(
        snapshot, now, prev_state=prev_state, latency_samples=samples,
        mode=auto_close_mode(root), shadow_since=prev_shadow_since,
        root=root, daily_pages=daily_pages)
    # 哈希标记与主体同批：写进 world.json 后再发布（EXP-0013）
    world_doc = json.loads(files["world.json"])
    world_doc["shadow_hash"] = digest
    files["world.json"] = _json_text(world_doc)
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
        "contracts": len(parse_contracts(snapshot["facts"].get("issues"))),
        "rest": snapshot.get("rest"),
        "latency": latency_summary(samples),
        "degraded": snapshot["degraded"] + pub.get("degraded", []),
    }


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="world-builder 影子运行")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sh = sub.add_parser("shadow", help="一轮影子产出并发布 world 分支")
    sh.add_argument("--root", default=".")
    sh.add_argument("--branch", default="world")
    sh.add_argument("--event-name", default="")
    sh.add_argument("--event-path", default="")
    sh.add_argument("--seed-days", type=int, default=3)
    sh.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "shadow":
        summary = run_shadow(
            root=args.root, branch=args.branch,
            event_name=args.event_name, event_path=args.event_path,
            seed_days=args.seed_days, dry_run=args.dry_run)
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

