#!/usr/bin/env python3
"""inbox — 收件箱判读面与 world 纯判读核心（判据层，
by940528-sudo/muse-ops#614 板行 4351 命令层瘦身）。

team 与 doorbell 两个命令入口共用的判读只此一份，下层不依赖
命令层：world 快照新鲜直接用、过期/缺失/坏档响亮报红且不产出
义务清单冒充新鲜（world_inbox_full，不本地现算兜底）、合同
解析（parse_contract）。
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
        # derive 心跳过期按身份常量（bai0 2 小时、其余 1 小时）。
        reason = teamlib.capability_degraded(stamp)
        if stamp.get("degraded") and not reason:
            reason = stamp.get("reason") or "能力降级"
        out[member] = {"at": stamp.get("epoch") or stamp.get("at"),
                       "degraded": bool(reason), "reason": reason,
                       "used_pct": stamp.get("used_pct"),
                       "reset_at": stamp.get("reset_at")}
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


def _rest_counts_doc(snapshot, now):
    """worldbuild REST 打点发射文档（ops#437/679/807）：分桶
    计数照发；readings 只认 worldbuild 以 clerk-pat 凭据直读
    /rate_limit 后经 single_doc_readings 校验的 doc_readings
    单条，last_* 同源。快照包络 rb["readings"] 混有同池不同
    端点族子桶与 graphql，禁止入档（ops#807 假曲线根因）；
    无 doc_readings 时 readings 为空、last_* 为 None，不回退
    包络或无池别裸标量。"""
    rb = snapshot.get("rest_buckets") or {}
    readings = [dict(r) for r in (rb.get("doc_readings") or [])][:1]
    only = readings[0] if readings else {}
    return {"generated_at": now, "source": "worldbuild",
            "rest": snapshot.get("rest"),
            "buckets": rb.get("buckets"), "total": rb.get("total"),
            "pool": "clerk-pat",
            "last_used": only.get("used"),
            "last_remaining": only.get("remaining"),
            "last_reset": only.get("reset"),
            "interval_start": rb.get("interval_start"),
            "interval_end": rb.get("interval_end"),
            "readings": readings,
            "readings_probe": rb.get("readings_probe") or "missing"}


def build_world(snapshot, now, prev_state=None, latency_samples=None,
                 proposal_records=None, daily_pages=None,
                 brief_file_text=None):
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
    # stale-lease 报表（ops#309）：只呈现 derive stale-lease 义务面
    # （判读 rules.lease.lease_verdict 单函数）；执行只在 Actions
    # reconciler 回收动作（ops#655），自动送池定版默认开、无开关面。
    derive_doc = {
        "generated_at": now,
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
    # relay.json 只带 relay 事实＋送达义务（判据本模块单点）；
    # 攒页呈现文本由 render 在呈现时现算，构建不调呈现层（R2）。
    files["inbox/relay.json"] = _json_text({
        "generated_at": now, "relay": result["relay"],
        "delivery_obligations": relay_obligations(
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
    files["metrics/rest-counts.json"] = _json_text(
        _rest_counts_doc(snapshot, now))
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


def world_inbox_full(root, member, now, fresh_sec=teamlib.WORLD_FRESH_SEC):
    """收件箱判读全量：world 快照新鲜直接用；过期/缺失/坏档响亮
    报红——degraded 明示、义务清单一律空产出，绝不本地现算兜底、
    不拿陈旧义务冒充新鲜（终稿第 6 条）。代价明知：Actions 故障
    时成员取不到义务，报红与告警链路为唯一对冲，不新增本地兜底。
    返回 dict(mine, pool, suspended, source, degraded,
    generated_at)；source=world（新鲜）/world-stale（有档但过期）
    /degraded（缺失/坏档/新鲜档收件箱不可读）；suspended＝挂起
    义务（冲突审查等，只呈现状态不进可认领池）。"""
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

    def pack(mine, pool, suspended, source, deg):
        # 新鲜度三元组与快照标识单点生成（ops#589）：world 用
        # generated_at，world-stale/degraded 恒标过期——门铃与
        # next 共用同一标识判同快照。
        fr = teamlib.freshness(generated, source, now, fresh_sec)
        if source in ("world-stale", "degraded"):
            fr["stale"] = True
        sid = teamlib.snapshot_id(
            source, generated,
            (world_doc or {}).get("content_hash")
            if source.startswith("world") else "")
        return {"mine": mine, "pool": pool, "suspended": suspended,
                "source": source, "degraded": deg,
                "generated_at": generated, "as_of": fr["as_of"],
                "freshness": fr, "snapshot_id": sid}

    if fresh:
        try:
            mine = []
            mine_text = read_branch_file(
                root, WORLD_BRANCH, f"inbox/{member}.json")
            if mine_text:
                mine = json.loads(mine_text).get("obligations") or []
            pool_text = read_branch_file(
                root, WORLD_BRANCH, "inbox/pool.json")
            if pool_text is None:
                raise ValueError("inbox/pool.json 缺失")
            pool_doc = json.loads(pool_text)
            return pack(mine, pool_doc.get("obligations") or [],
                        pool_doc.get("suspended") or [],
                        "world", degraded)
        except (ValueError, AttributeError) as e:
            degraded.append(
                f"world 收件箱读取失败（{e}）：响亮报红，"
                "不产出义务清单冒充新鲜")
            return pack([], [], [], "degraded", degraded)
    degraded.append(
        "world 快照过期/缺失"
        f"（generated_at={generated}，新鲜线 {fresh_sec}s）："
        "响亮报红，不本地现算、不产出义务清单冒充新鲜；"
        "Actions 故障时成员取不到义务，靠报红与告警链路")
    return pack([], [], [],
                "world-stale" if world_doc is not None else "degraded",
                degraded)


# ---------- 转达判据（收件箱判读面单点） ----------
# decider=bai0|user 事项引擎攒页、送达义务进 pool 供认领、认领者
# 经 bai0 送达；认领后超时窗内未送达自动回 pool、
# 原认领者排除。呈现（攒页文本）在 render，只呈现不判读；
# worldbuild 组装 relay.json 只带 relay 事实＋本判据产出的
# delivery_obligations，不再调呈现层生成 page。
RELAY_COMMAND_HINT = "认领后核对清单、经 bai0 送达、回音分发回各单"


def _relay_ts(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0

def relay_status(item, board, now, timeout=teamlib.RELAY_TIMEOUT_SEC):
    """转达件送达状态（纯判读）：claimable / claimed / returned_to_pool。

    认领痕迹＝板行 meta relay=1 且 ref 对齐转达件（ref 全称或短名
    均认，normalize_ref 归一比对）；认领时刻取 meta
    relay_claimed_at，缺失取行 updated。
    同 ref 多行判读（防静默吞件）：未 done 行优先于 done 旧行——
    旧件已送达后同 ref 又有新认领行时按新行判，done 只在无未
    done 行时才算 delivered；同类多行取认领/更新时刻最新者。
    取舍：新 done 与旧未 done 行并存时按未 done 判（宁可回池
    重送、不静默吞件），旧行应由认领者 done 收口。
    认领时刻与 updated 均缺失/为 0 的未 done 行无从证明未超时，
    按超时回池判（排除原认领者），不许无时刻痕迹永占不回池。
    """
    ref = teamlib.normalize_ref(item.get("ref") or "")
    matches = []
    for row in board or ():
        meta = teamlib.parse_meta(row.get("meta") or "")
        if meta.get("relay") != "1":
            continue
        if teamlib.normalize_ref(row.get("ref") or "") != ref:
            continue
        claimed = _relay_ts(meta.get("relay_claimed_at")) or _relay_ts(row.get("updated"))
        matches.append((claimed, _relay_ts(row.get("updated")),
                        row.get("id") or 0, row))
    if not matches:
        return {"status": "claimable", "claimant": None, "row": None}
    active = [m for m in matches if m[3].get("state") != "done"]
    claimed, _updated, _id, row = max(active or matches,
                                      key=lambda m: m[:3])
    if not active:
        return {"status": "delivered", "claimant": row.get("owner"),
                "row": row.get("id")}
    if not claimed or now - claimed > timeout:
        return {"status": "returned_to_pool",
                "claimant": row.get("owner"), "row": row.get("id"),
                "claimed_at": claimed, "timeout_sec": timeout}
    return {"status": "claimed", "claimant": row.get("owner"),
            "row": row.get("id"), "claimed_at": claimed}

def relay_obligations(relay, board, now, timeout=teamlib.RELAY_TIMEOUT_SEC):
    """转达清单 -> 池内送达义务（已送达/已认领未超时者不进池）。"""
    out = []
    for item in relay or ():
        st = relay_status(item, board, now, timeout)
        if st["status"] not in ("claimable", "returned_to_pool"):
            continue
        excluded = [st["claimant"]] if st["status"] == "returned_to_pool" \
            and st.get("claimant") else []
        evidence = item.get("question") or "decider 专属事项待转达"
        if st["status"] == "returned_to_pool":
            evidence += (f"（转达超时回池：原认领者 {st['claimant']} "
                         f"逾 {timeout // 60} 分钟未送达，换人认领）")
        out.append({
            "kind": "relay", "pool": True, "assignee": None,
            "target": {"type": "issue", "ref": item.get("ref") or ""},
            "evidence": evidence, "command": RELAY_COMMAND_HINT,
            "origin": item.get("origin") or "", "excluded": excluded,
            "decider": item.get("decider") or "",
            "relay_status": st["status"],
        })
    return out
