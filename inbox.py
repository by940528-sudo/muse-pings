#!/usr/bin/env python3
"""inbox — 收件箱判读面与 world 纯判读核心（判据层，
by940528-sudo/muse-ops#614 板行 4351 命令层瘦身）。

team 与 doorbell 两个命令入口共用的判读只此一份，下层不依赖
命令层：world 快照新鲜直接用、过期/缺失/坏档本地现算兜底
（world_inbox_full）、本地现算核心（local_derive：worldio 取
事实＋build_world/derive 纯函数）、合同解析（parse_contract）。
发布与调度留在命令层（worldbuild 发布、doorbell 门铃、team
解析与调度），本模块不发布、不写板、不执行派生动作。
"""
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import derive as derive_mod  # noqa: E402 纯函数核心
import facts  # noqa: E402 ref 归一单点
import teamlib  # noqa: E402 判据单点（新鲜度/呈现/配额）

DERIVE_VERSION = 1
LATENCY_SAMPLE_CAP = 500
WORLD_BRANCH = "world"
# BRIEF 正本（muse-ops spec/BRIEF.md）发布时派生进 world 分支
# brief.json（ops#650 终稿第 5 条）：生成物非第二份手维护源头，
# 成员命令读 world 本地文件、零 REST。解析单点在本模块，
# 发布侧（worldbuild）与成员侧（team）共用同一形状。
BRIEF_REPO = "by940528-sudo/muse-ops"
BRIEF_PATH = "spec/BRIEF.md"
BRIEF_FILE = "brief.json"
DERIVE_CACHE_SEC = 10 * 60      # 本地现算结果跨进程复用窗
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


# ---------------------------------------------------------------- BRIEF 派生

def parse_brief(text):
    """BRIEF 正本文本 -> {brief_ver, statics, scenes, changes,
    change_vers}。缺 brief_ver 行抛 ValueError（正本坏了响亮失败，
    不派生半份简报）。"""
    ver, statics, scenes, changes, change_vers = None, [], [], [], []
    section = ""
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("brief_ver:"):
            ver = s.split(":", 1)[1].strip()
        if s.startswith("## "):
            section = s
            continue
        if "静态要点" in section and s:
            statics.append(s)
        elif "按场景提示" in section and s.startswith("- "):
            scenes.append(s[2:])
        elif "变更摘要" in section and s.startswith("- "):
            changes.append(s[2:])
            _m = re.match(r"v(\d+)[：:]", s[2:])
            if _m:
                change_vers.append(int(_m.group(1)))
    if ver is None:
        raise ValueError(
            f"BRIEF 正本（{BRIEF_REPO} {BRIEF_PATH}）缺 brief_ver 行")
    return {"brief_ver": ver, "statics": statics, "scenes": scenes,
            "changes": changes, "change_vers": change_vers}


def brief_file(text):
    """BRIEF 正本文本 -> world brief.json 文本。纯派生：同正本
    逐字节同产物（不带生成时刻），sha256 钉正本原文供比对。"""
    doc = {"schema": 1, "source": f"{BRIEF_REPO} {BRIEF_PATH}",
           "sha256": hashlib.sha256(
               (text or "").encode("utf-8")).hexdigest()}
    doc.update(parse_brief(text))
    return _json_text(doc)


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


def build_world(snapshot, now, prev_state=None, latency_samples=None,
                 proposal_records=None, stale_auto=None, environ=None,
                 root=None, daily_pages=None, brief_file_text=None):
    """快照 -> (文件集 {path: text}, derive 输出, 内容哈希)。哈希只算
    事实面＋义务面＋brief 派生物，generated_at/rest/latency 不进哈希；
    brief_file_text 为 brief_file() 派生文本（或上一轮原文），None 不带。"""
    contracts = parse_contracts(snapshot["facts"].get("issues"))
    result = derive_mod.derive(
        snapshot["facts"], snapshot.get("board") or [], contracts,
        heartbeats_for_derive(snapshot.get("heartbeats")), now,
        prev=prev_state,
        proposal_records=proposal_records,
        # 归档子集注入待关判读（板行 4456）：存量快照无此
        # 键时退活板面，claim 面现查归档全集兜底。
        archived_rows=snapshot.get("board_archived") or [])
    # stale-lease 自动送池报表（ops#309）：与 clerk/team 同走
    # teamlib.stale_lease_auto_resolve（定版默认开）；stale_auto
    # 可注入 (bool,源) 或 bool（夹具/调用方已判读时）。
    if stale_auto is None:
        auto_enabled, auto_source = teamlib.stale_lease_auto_resolve(
            now, prefixes=("CLERK", "TEAM"),
            environ=environ, root=root)
    elif isinstance(stale_auto, tuple):
        auto_enabled, auto_source = bool(stale_auto[0]), str(stale_auto[1])
    else:
        auto_enabled, auto_source = bool(stale_auto), "injected"
    derive_doc = {
        "generated_at": now,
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
    world_doc["derive"] = {
        "version": DERIVE_VERSION,
        "mode": "derive",
        "contracts": len(contracts),
        "metrics": result["metrics"],
        "notes": result["notes"],
        "actions_proposed_not_executed": result["actions"],
        # 依赖图呈现（§9 行为回归）：needs 链＋blocked_by 边与
        # 满足态随 world 快照发布，不派生总单汇总义务
        "dependency_graph": result.get("dependency_graph") or {},
        # 待关判据（ops#574，板行 4456 补归档子集）：
        # close_rule verdicts 单点推导随 world
        # 快照发布，面板读本字段标「待关」，与文员直关同一
        # 份判据；归档面为 open 单子集（board_archived），
        # 文员面带归档全集。
        "pending_close": result.get("pending_close") or {},
        "proposals": result["proposals"],
        "stale_lease_auto_enabled": derive_doc["auto_enabled"],
        "stale_lease_auto_source": derive_doc["auto_source"],
    }
    world_doc["derive_state"] = result["state"]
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
    # relay.json 只带 relay 事实＋送达义务（判据 teamlib 单点）；
    # 攒页呈现文本由 wakebrief 在呈现时现算，构建不调呈现层（R2）。
    files["inbox/relay.json"] = _json_text({
        "generated_at": now, "relay": result["relay"],
        "delivery_obligations": teamlib.relay_obligations(
            result["relay"], _board, now)})
    ci = ci_files(snapshot["facts"], now)
    files.update(ci)
    # §3.3 proposals/：B 级提议与采纳/驳回统计（驳回率有数可查）
    files["proposals/proposals.json"] = _json_text({
        "generated_at": now,
        "proposals": result["proposals"],
        "stats": result["metrics"]["proposals"]})
    samples = list(latency_samples or [])[-LATENCY_SAMPLE_CAP:]
    files["metrics/latency.json"] = _json_text({
        "generated_at": now, "samples": samples,
        "summary": latency_summary(samples)})
    files["metrics/stale-lease.json"] = _json_text(derive_doc)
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
    # 每日五个数页（ops#493）：只带本轮新页，已有页非受管保留；
    # 不进 digest（否则次轮无新页哈希翻转多发一提交）。
    if daily_pages:
        files.update(daily_pages)
    if brief_file_text is not None:
        files[BRIEF_FILE] = brief_file_text  # ops#650 world 带 brief
    core = {
        "world": snapshot.get("content_hash"),
        "inbox": {m: [o["id"] for o in obs]
                  for m, obs in sorted(inbox.items())},
        "pool": [o["id"] for o in result["pool"]],
        "relay": result["relay"],
        "state": {k: [v.get("streak"), v.get("shown")]
                  for k, v in sorted(result["state"].items())},
        # ci 写回面进哈希（generated_at 不进）：结论变化即发布
        "ci": {path: hashlib.sha256(
            re.sub(r'"generated_at": \d+', '"generated_at": 0',
                   text).encode()).hexdigest()
               for path, text in sorted(ci.items())},
        # brief 进哈希：正本升版即使义务面未变也要发布（ops#650）
        "brief": (hashlib.sha256(brief_file_text.encode()).hexdigest()
                  if brief_file_text is not None else None),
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


# ---------------------------------------------------------------- 收件箱判读面

def _git(root, args, timeout=120):
    """git 只读调用（事实读取）；失败以 (rc, stdout_bytes) 呈现。"""
    try:
        p = subprocess.run(["git", "-C", root] + list(args),
                           capture_output=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except Exception:
        return 1, b""
    return p.returncode, p.stdout


def read_branch_file(root, branch, path):
    """读 origin/<branch>:<path> 文本；分支/文件不存在 -> None。"""
    rc, out = _git(root, ["show", f"origin/{branch}:{path}"])
    if rc != 0:
        return None
    return out.decode("utf-8", "replace")


def local_derive(root, member, prev_world, now, transport=None):
    """本地现算兜底（零 REST 读，ops#651）：事实面只用 prev world
    已发布 facts，板/戳面 git fetch 本地现读，derive 同一核心
    现算义务。prev world 缺失即抛（调用方 degraded 披露，不回退
    REST 现查；本地现算本体删除归 ops#652）。只呈现不发布。
    返回 (mine, pool, degraded, suspended)。"""
    import worldio
    if not prev_world or not (prev_world.get("facts")):
        raise ValueError("prev world facts 缺失，本地现算无事实面")
    prev_state = prev_world.get("derive_state")
    board, deg = worldio.read_board_git(root)
    open_refs = {facts.normalize_ref(
            f"{i.get('repo')}#{i.get('number')}")
        for i in prev_world["facts"].get("issues") or []
        if i.get("state") == "open"}
    board_archived, deg2 = worldio.read_archived_board_git(
        root, open_refs)
    heartbeats, deg3 = worldio.read_stamps_git(root)
    snapshot = {"version": prev_world.get("version"),
                "generated_at": now,
                "facts": prev_world["facts"],
                "board": board, "board_archived": board_archived,
                "heartbeats": heartbeats,
                "degraded": deg + deg2 + deg3 + [
                    "本地现算事实面为 prev world（零 REST 读，"
                    "ops#651），GitHub 面可能滞后"],
                "rest": prev_world.get("rest")}
    _files, result, _digest = build_world(
        snapshot, now, prev_state=prev_state)
    return (result["inbox"].get(member) or [], result["pool"],
            list(snapshot.get("degraded") or []),
            result.get("suspended") or [])


def _derive_cache_path(root, member):
    return os.path.join(root, f".derive-cache-{member}.json")


def _derive_cache_read(root, member, now, generated):
    """本地现算缓存读（板行 3270）：world 过期时 doorbell 与紧随的
    team next 原各跑一遍 worldio 全仓 REST 现算（同轮重复）；首跑
    结果落克隆旁未跟踪缓存，同 member、同一 world generated_at、
    10 分钟内（world 新鲜线 15 分钟之内）复用。坏档/过期/键不符
    返回 None 走现算，绝不冒充。"""
    try:
        with open(_derive_cache_path(root, member),
                  encoding="utf-8") as f:
            doc = json.load(f)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None  # 合法 JSON 但非 dict 的坏档同样走现算，不冒泡
    if (doc.get("member") != member
            or doc.get("generated_at") != generated
            or not isinstance(doc.get("at"), (int, float))
            or now - doc["at"] > DERIVE_CACHE_SEC
            or doc["at"] > now
            or not all(isinstance(doc.get(k), list)
                       for k in ("mine", "pool", "suspended", "degraded"))):
        return None
    return doc


def _derive_cache_write(root, member, now, generated, mine, pool,
                        suspended, deg):
    try:
        path = _derive_cache_path(root, member)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"member": member, "at": now,
                       "generated_at": generated, "mine": mine,
                       "pool": pool, "suspended": suspended,
                       "degraded": list(deg)}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass  # 缓存写失败只失复用机会，不拖垮判读


def world_inbox_full(root, member, now, fresh_sec=teamlib.WORLD_FRESH_SEC,
                     transport=None, derive_fn=None):
    """收件箱判读全量：world 快照新鲜直接用；过期/缺失/坏档本地
    现算兜底；现算失败回退陈旧 world 并 degraded 标注（不冒充
    新鲜）。返回 dict(mine, pool, suspended, source, degraded,
    generated_at)；suspended＝挂起义务（冲突审查等，只呈现状态
    不进可认领池，by940528-sudo/muse-ops#297）。"""
    degraded = []
    world_doc = None
    text = read_branch_file(root, WORLD_BRANCH, "world.json")
    if text:
        try:
            world_doc = json.loads(text)
        except ValueError:
            degraded.append("world.json 解析失败，按缺失处理")
    generated = (world_doc or {}).get("generated_at")
    fresh = (isinstance(generated, (int, float))
             and now - generated <= fresh_sec)

    def from_world():
        mine = []
        mine_text = read_branch_file(
            root, WORLD_BRANCH, f"inbox/{member}.json")
        if mine_text:
            mine = json.loads(mine_text).get("obligations") or []
        pool_text = read_branch_file(root, WORLD_BRANCH, "inbox/pool.json")
        if pool_text is None:
            raise ValueError("inbox/pool.json 缺失")
        pool_doc = json.loads(pool_text)
        return (mine, pool_doc.get("obligations") or [],
                pool_doc.get("suspended") or [])

    def pack(mine, pool, suspended, source, deg, as_of=None):
        # 新鲜度三元组与快照标识单点生成（ops#589）：world 用
        # generated_at，本地现算用现算时刻，world-stale/degraded
        # 恒标过期——门铃与 next 共用同一标识判同快照。
        if as_of is None:
            as_of = generated
        fr = teamlib.freshness(as_of, source, now, fresh_sec)
        if source in ("world-stale", "degraded"):
            fr["stale"] = True
        sid = teamlib.snapshot_id(
            source, as_of, (world_doc or {}).get("content_hash")
            if source.startswith("world") else "")
        return {"mine": mine, "pool": pool, "suspended": suspended,
                "source": source, "degraded": deg,
                "generated_at": generated, "as_of": fr["as_of"],
                "freshness": fr, "snapshot_id": sid}

    if fresh:
        try:
            mine, pool, suspended = from_world()
            return pack(mine, pool, suspended, "world", degraded)
        except (ValueError, AttributeError) as e:
            degraded.append(f"world 收件箱读取失败（{e}），转本地现算")
    else:
        degraded.append(
            "world 快照过期/缺失"
            f"（generated_at={generated}，新鲜线 {fresh_sec}s），"
            "本地现算兜底")
    # 板行 3270：生产现算（未注入 derive_fn）先查同轮缓存——
    # doorbell 刚现算过时 team next 直接复用，零 REST；注入假件的
    # 单测路径不读不写缓存，行为逐字不变。
    if derive_fn is None:
        cached = _derive_cache_read(root, member, now, generated)
        if cached is not None:
            return pack(cached.get("mine") or [],
                        cached.get("pool") or [],
                        cached.get("suspended") or [],
                        "local-derive",
                        degraded + list(cached.get("degraded") or []),
                        as_of=cached.get("at"))
    derive_fn = derive_fn or local_derive
    try:
        got = derive_fn(root, member, world_doc, now,
                        transport=transport)
        mine, pool, deg = got[0], got[1], got[2]
        suspended = got[3] if len(got) > 3 else []
        if derive_fn is local_derive:
            _derive_cache_write(root, member, now, generated, mine,
                                pool, suspended, deg)
        return pack(mine, pool, suspended, "local-derive",
                    degraded + list(deg), as_of=now)
    except Exception as e:
        degraded.append(f"本地现算失败：{e}")
    if world_doc is not None:
        try:
            mine, pool, suspended = from_world()
            degraded.append("回退陈旧 world 收件箱（标注陈旧，不冒充新鲜）")
            return pack(mine, pool, suspended, "world-stale", degraded)
        except (ValueError, AttributeError) as e:
            degraded.append(f"陈旧 world 收件箱亦不可读：{e}")
    return pack([], [], [], "degraded", degraded)

